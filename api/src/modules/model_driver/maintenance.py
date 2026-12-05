"""工作区 GC：清理已经迁 DB 的终态运行目录。

## 为什么需要

`materialize()` 把 S3 素材下载一份到 `inputs/*`，工作区此前**没有清理机制**
（`cli.py` 只有 `runs-status`），磁盘只增不减（2026-11-23 核实）。

## 安全判据（四条全满足才删）

1. **终态**：run.json 的状态在终态集合里，正在跑的任务绝不碰
2. **已迁 DB**：`submission_receipts` 有这条 run 的回执 —— 没有就说明还没迁，
   删了工作区等于把唯一的提交凭证删掉（二次计费）
3. **超过保留期**：默认 30 天（与 `library_trash_retention_days` 同口径）
4. **无锁**：有锁文件的目录一律跳过（执行器可能还活着，只是暂时没写状态）

`run_id` 从 run.json / 回执读，**不用目录名** —— 工作区按日期分片
（`2026/11/06/<id>`），目录名不等于 run_id。
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from pathlib import Path

from core.logging import get_logger
from core.ports.billing import Billing, BillingSample, PendingSettlement, SettledCandidate, billing
from core.scheduler import periodic
from generation.recovery import max_submit_budget_sec, recover_kind
from infra.ai import get_model_router
from infra.ai.base import MutableBillingDeclared, SettledBillingCapable
from infra.archive.base import lock_file_is_held
from infra.archive.runs import existing_runs, runs_root
from modules.model_driver.libtv.state import RUN_LOCK
from modules.model_driver.models import KIND_MODEL_DRIVER, TERMINAL_STATUSES

logger = get_logger(__name__)

#: 工作区保留期（秒）。30 天 = 一个完整发布周期，与 library 回收站同口径。
WORKSPACE_RETENTION_SEC = 30 * 24 * 3600

#: 执行器真正在跑的标志（由 Node 桥接层创建/删除，见 libtv/process.py::executor_busy）。
#: `RUN_LOCK` 是监督进程独占的 OS 租约；`worker.lock` 是 Node 还活着的标志。
WORKER_LOCK = "records/worker.lock"

#: GC 每 6 小时跑一轮。不可逆操作用 leader_only，多实例只有一个实例动手。
GC_EVERY_SEC = 6 * 3600

#: 驱动刷新周期（秒）。
#:
#: 端点是**即时手段**，周期刷新是**收敛机制**：刷新是进程级的，多实例部署时
#: 端点只影响被打到的那个实例，其余实例要靠各自的周期刷新跟上。所以这里
#: `leader_only=False` —— 每个实例都跑。
#:
#: 间隔取 5 分钟：新增驱动文件通常伴随一次部署，不需要秒级。
REFRESH_EVERY_SEC = 300

#: 花费对账周期（秒）。30 分钟一轮：供应商账单定稿以小时计，更密没有收益，
#: 只会把「还没定稿」的重复请求打上去。
RECONCILE_EVERY_SEC = 1800.0

#: 对账窗口（小时）。**同时是重试上限**：超过这个窗口的候选不会被查询，
#: 于是「超过 24 小时不再重试」由窗口本身保证，不需要额外的重试计数。
RECONCILE_LOOKBACK_HOURS = 24

#: 对账候选：还没结算的（补拉）与已结算待复查的（驱动账务可变）字段完全一样。
ReconcileCandidate = PendingSettlement | SettledCandidate


def workspace_is_locked(folder: Path) -> bool:
    """按**真实锁位置**判断这个工作区还有没有执行器在跑。

    原来查 `folder.parent / ".locks" / f"{folder.name}.lock"` —— 那是日期分片
    目录，执行器根本不在那儿建锁。结果：真有任务在跑时 GC 照样把工作区删掉，
    而它永远不会因为一把不存在的锁而跳过。

    真实位置有两层：

    - `run/records/executor.lock`：监督进程的 OS 租约（见 `RUN_LOCK`）；
    - `run/records/worker.lock`：Node 桥接层的活动标志（见 `executor_busy`）；
    - `runs_root()/.locks/*.lock`：账号级串行锁。它不按 run 命名，但只要有
      一把，就说明**某个**执行器正在动工作区 —— GC 不可逆，宁可整体跳过。

    锁文件会残留（进程被 kill），所以这里只做「有没有」的文件判断，不猜它
    还活着没有；保守跳过一轮远好过删掉活任务的工作区。
    """
    # worker.lock 是 Node 桥接层自己写的普通文件（没有 OS 锁语义），只能看存在；
    # executor.lock 与账号级锁是真 OS 锁：**试抢一次**，残留文件不再挡住 GC。
    if (folder / WORKER_LOCK).exists():
        return True
    if lock_file_is_held(folder / RUN_LOCK):
        return True
    return any(
        lock_file_is_held(lock) for lock in (runs_root() / ".locks").glob("*.lock")
    )


# --------------------------------------------------------------------------- #
# 未完成任务的周期巡检
# --------------------------------------------------------------------------- #
#
# 为什么必须有它：启动恢复（generation.recovery）只在**进程启动**时跑一次。
# 用户不会为了一个卡住的任务去重启服务，而这条链路很长（上传 → 提交 → 轮询 →
# 结算），任何一环的 job 进死信，记录就停在 running：前端一直转圈，
# 而**没有任何东西会再推进它**。task 与 image 各有 reconcile，这里曾经没有。
#
# 巡检只处理「很久没有写入」的记录（判据由 recover_kind 传给 list_unfinished），
# 正在正常推进的任务不会被重新排队。

#: 巡检间隔（秒）。5 分钟：这条链路的单跳比视频更长，扫得太勤没有收益。
RECONCILE_EVERY_SEC = 300.0

#: 单轮捞多少条。给上限是为了不让一轮把所有残留都排进队列。
RECONCILE_BATCH = 50

#: 巡检阈值的下限（秒）。真正的阈值还要按驱动提交预算往上抬（见 _stale_after_sec）。
#: **必须是 int**：阈值本身是整秒（`max(下限, 驱动预算)` 的结果要能直接当
#: 计数与返回值用；写成 900.0 会让 `max()` 推断成 float，mypy 随即在
#: `_warned_floor` 与返回值两处报「float 给 int」。
_MIN_STALE_AFTER_SEC = 900

#: 上一次「阈值按驱动预算抬高」告警的生效值：同一进程内同一数值只吼一次。
_warned_floor: int | None = None


def _stale_after_sec() -> int:
    """巡检阈值不得低于已注册驱动的最长提交预算。

    libtv 的提交窗口可达 1650 秒：一条正在上传 / 提交的任务会被巡检判死，
    上游随后返回结果，用户重试就是第二笔账单。宁可多等一会儿。
    """
    required = max_submit_budget_sec(KIND_MODEL_DRIVER)
    minimum = max(_MIN_STALE_AFTER_SEC, int(required or 0))
    if minimum > _MIN_STALE_AFTER_SEC:
        global _warned_floor
        if _warned_floor != minimum:
            logger.warning(
                "model_driver 巡检阈值按驱动提交预算抬到 %d 秒（下限 %d 秒）",
                minimum,
                _MIN_STALE_AFTER_SEC,
            )
            _warned_floor = minimum
    return minimum


@periodic("model_driver.reconcile", every=RECONCILE_EVERY_SEC, immediate=False)
async def reconcile_stale_driver_jobs() -> None:
    """把长时间没有推进的驱动任务接回轮询 / 重新入队。

    `recover_kind` 对已有 `external_id` 的记录只 `resume()`（续轮询），
    绝不 `dispatch()`（重新提交）—— 后者就是第二笔账单。
    """
    try:
        counts = await recover_kind(
            KIND_MODEL_DRIVER,
            stale_after_sec=_stale_after_sec(),
            limit=RECONCILE_BATCH,
        )
    except Exception:  # noqa: BLE001 - 单轮失败不该让调度器记一次「handler 崩了」
        logger.exception("驱动任务巡检失败（下一轮继续）")
        return

    count = sum(counts.values())
    if count:
        logger.info("巡检接回 %d 个未完成的驱动任务：%s", count, counts)


@periodic("model_driver.workspace.gc", every=GC_EVERY_SEC, immediate=False, leader_only=True)
async def gc_old_workspaces() -> None:
    """删掉「已迁 DB + 终态 + 超过保留期」的工作区目录。"""
    from sqlalchemy import select

    from db.session import get_session_factory
    from modules.model_driver.models import SubmissionReceipt

    cutoff = time.time() - WORKSPACE_RETENTION_SEC
    factory = get_session_factory()
    removed = 0
    skipped_locked = 0
    skipped_no_receipt = 0
    skipped_active = 0

    async with factory() as session:
        for folder in existing_runs():
            if workspace_is_locked(folder):
                skipped_locked += 1
                continue
            run_json = folder / "run.json"
            try:
                state = json.loads(run_json.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(state, dict):
                continue
            status = str(state.get("status") or "")
            # `uploaded` 是桥接层上传完的终态（之后不再更新 run.json），
            # 与非终态区分开；真正的「还在跑」由上面的锁判定兜住。
            if status not in TERMINAL_STATUSES and status != "uploaded":
                skipped_active += 1
                continue

            # 时间戳：优先 run.json 里的时间字段，没有就用文件 mtime 兜底
            changed = state.get("updated_at") or state.get("finished_at")
            try:
                if isinstance(changed, (int, float)):
                    age_basis = float(changed)
                else:
                    age_basis = run_json.stat().st_mtime
            except (OSError, TypeError, ValueError):
                continue
            if age_basis > cutoff:
                continue

            # run_id 从档案读，不用目录名（工作区按日期分片）
            run_id = str(state.get("run_id") or state.get("id") or "")
            if not run_id:
                skipped_no_receipt += 1
                continue
            result = await session.execute(
                select(SubmissionReceipt.id)
                .where(SubmissionReceipt.run_id == run_id)
                .limit(1)
            )
            if result.scalar_one_or_none() is None:
                # 没有 DB 回执：可能还没迁，工作区是唯一凭证，绝不删
                skipped_no_receipt += 1
                continue
            try:
                await asyncio.to_thread(shutil.rmtree, folder)
            except OSError:
                logger.exception("工作区 GC 删除失败，跳过：%s", folder)
                continue
            removed += 1

    if removed or skipped_no_receipt:
        logger.info(
            "工作区 GC：删除 %d，跳过（无 DB 回执）%d，跳过（锁）%d，跳过（非终态）%d",
            removed,
            skipped_no_receipt,
            skipped_locked,
            skipped_active,
        )
    if skipped_no_receipt:
        logger.warning(
            "工作区 GC：%d 个已终态工作区没有 DB 回执（旧驱动流程），按保守策略保留；"
            "补齐台账后下一轮会自动回收",
            skipped_no_receipt,
        )


@periodic(
    "model_driver.drivers.refresh",
    every=REFRESH_EVERY_SEC,
    immediate=False,
    leader_only=False,
)
async def refresh_drivers_periodically() -> None:
    """周期性地把**新增**的驱动文件热接上。

    与端点是同一套逻辑（`registry.refresh()`），只是触发方式不同：
    端点给「我现在就要」用，周期给「多实例最终一致」用。

    失败只记日志、不抛：刷新失败不影响**已在跑的**驱动 —— 已经生效的东西
    不会因为一次刷新失败而回退。
    """
    from starlette.concurrency import run_in_threadpool

    from modules.model_driver.registry import refresh

    try:
        result = await run_in_threadpool(refresh)
    except Exception as exc:  # noqa: BLE001 - 周期刷新不该拖垮调度器
        logger.error("周期刷新模型驱动失败 %s", exc)
        return
    if result.added:
        logger.info("周期刷新已热接上新增驱动 %s", list(result.added))
    for problem in result.errors:
        logger.error("周期刷新模型驱动发现问题 %s", problem)


# --------------------------------------------------------------------------- #
# 花费对账
#
# 计费事件只追加，驱动在终端报出的消耗可能**晚于**终态、甚至被供应商事后修正
# （LibTV 的积分就是这种）。两个来源都是「已经发生、但我们还没记下」的钱，
# 对账补的是账务事实，不改写历史事件 —— 差额由 store 从「同键异值」合成
# correction，这里只负责再取一次结算值并落成一条 settled。
#
# 刻意不写 `task_state`：对账不重新判断任务成没成功，把 `"succeeded"` 填进去
# 等于凭空造一个「成功样本」进模板预估（模板预估只统计成功任务），
# 那会让一次失败任务的花费污染下一次报价。
# --------------------------------------------------------------------------- #


def provider_for_model(model: str | None) -> object | None:
    """按事件里的模型解析驱动；解析不出来就放弃这一条（不猜供应商）。

    `allow_fallback=False` 是硬要求：兜底只在「只有一个供应商」时生效，那是给
    本地 echo 联调用的。落过库的记录一旦模型下线或改名，兜底会把对账打到
    **另一家**供应商的接口上，拿回一份与本任务无关的账单。
    """
    if not model:
        return None
    try:
        return get_model_router().provider_for(model, allow_fallback=False)
    except Exception:  # noqa: BLE001 - 解析不了就是这一条不查，不是整轮失败
        return None


def provider_for_model_by_name(name: str) -> object | None:
    """按驱动名取一个实例（判断 `billing_mutable` 用）。

    路由只有「模型 → 供应商」这一个方向，没有反查。该供应商名下任何一个模型
    都能解析回同一个实例，所以取第一个就够；一个模型都没登记的供应商自然
    不会成为复查候选。
    """
    router = get_model_router()
    for model in router.models():
        if model.provider == name:
            try:
                return router.provider_for(model.id, allow_fallback=False)
            except Exception:  # noqa: BLE001
                return None
    return None


def mutable_provider_names() -> tuple[str, ...]:
    """声明账务会被事后修正的驱动名（`SettledBillingCapable` 只说明能拉，不说明会变）。"""
    return tuple(
        name
        for name in get_model_router().provider_names()
        if isinstance(provider := provider_for_model_by_name(name), MutableBillingDeclared)
        and provider.billing_mutable
    )


async def _record_reconciled(
    port: Billing, item: ReconcileCandidate, sample: BillingSample
) -> None:
    """把对账取回的结算值补成一条事件（`task_state=None`，见本节开头）。"""
    await port.record_sample(
        source=item.source,
        task_id=item.task_id,
        owner_id=item.owner_id,
        provider=item.provider,
        model=item.model,
        template_key=item.template_key,
        template_version=item.template_version,
        template_name=item.template_name,
        billing_mode=item.billing_mode,
        task_state=None,
        sample=sample,
    )


async def run_billing_reconcile() -> None:
    """把「有预估没结算」补齐，并复查账务可变的驱动。"""
    port = billing()
    if port is None:
        return

    candidates: list[ReconcileCandidate] = list(
        await port.pending_settlements(lookback_hours=RECONCILE_LOOKBACK_HOURS)
    )
    mutable = mutable_provider_names()
    if mutable:
        candidates.extend(
            await port.recent_settled(
                providers=mutable, lookback_hours=RECONCILE_LOOKBACK_HOURS
            )
        )

    for item in candidates:
        provider = provider_for_model(item.model)
        if not isinstance(provider, SettledBillingCapable):
            # 驱动不支持「终态后再取一次」：没有可以补的值，跳过（不猜）
            continue
        try:
            sample = await provider.fetch_settled_billing(
                task_id=item.task_id, external_ref=item.external_ref or ""
            )
        except Exception:  # noqa: BLE001 - 一个驱动炸掉不能拖垮整轮对账
            logger.warning("对账拉取失败 task=%s", item.task_id, exc_info=True)
            continue
        if sample is None:
            # 供应商还没定稿：下一轮窗口内再看，超过窗口自然不再重试
            continue
        try:
            await _record_reconciled(port, item, sample)
        except Exception:  # noqa: BLE001 - 一条写失败不能拖垮整轮对账
            logger.warning("对账写入失败 task=%s", item.task_id, exc_info=True)


@periodic(
    "model_driver.billing.reconcile",
    every=RECONCILE_EVERY_SEC,
    immediate=False,
    # 多实例同时补拉会重复打供应商；抢到一台就够。
    leader_only=True,
)
async def billing_reconcile() -> None:
    await run_billing_reconcile()
