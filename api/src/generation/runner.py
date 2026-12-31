"""生成编排执行器：把「提交 / 轮询 / 重试 / 超时 / 事件」标准化。

一次生成任务的完整生命周期：

    dispatch(kind, id)
        └─ enqueue(JOB_SUBMIT)
              ├─ 幂等：已有 external_id 则跳过提交
              ├─ provider.submit() → mark_submitted()
              └─ enqueue(JOB_POLL, delay=2s)
                    ├─ provider.poll() → mark_progress()
                    ├─ 未完成 → enqueue(JOB_POLL, delay=2s)   ← 关键：不在 handler 里 sleep
                    ├─ 成功 → mark_succeeded() + generation.succeeded 事件
                    └─ 失败 → mark_failed() + generation.failed 事件

为什么必须是「延迟重投」而不是「handler 内 sleep」：
worker 的并发槽位是稀缺资源。单个视频生成要 3 分钟，如果 handler 里 sleep，
2 个并发就只能同时跑 2 个任务；延迟重投下，槽位只被「真正在调 API 的那几十毫秒」
占用，同样的并发可以支撑成百上千个在途任务。

业务模块完全不需要接触本文件：实现 `GenerationPipeline` 并注册即可。
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.config import settings
from core.events import get_event_bus
from core.exceptions import AppError, RateLimited
from core.logging import get_logger
from core.metrics import METRICS
from core.ports.accounts import account_is_active
from core.ports.billing import BillingSample, billing
from core.ports.host import PortUnavailable
from core.ports.library_ingest import get_library_ingest, has_library_ingest
from core.ports.library_lookup import get_library_lookup, has_library_lookup
from db.clock import read_now
from db.outbox import record as record_event
from db.session import get_session_factory
from generation.events import (
    EVT_GENERATION_CANCELLED,
    EVT_GENERATION_FAILED,
    EVT_GENERATION_FINALIZE,
    EVT_GENERATION_PROGRESS,
    EVT_GENERATION_SUBMITTED,
    EVT_GENERATION_SUCCEEDED,
)
from generation.pipeline import (
    ArchiveRequestable,
    AssetLinkable,
    CoverAttachable,
    DeadlineExtendable,
    GenerationPipeline,
    Persistable,
    fail_on_model_gone,
    get_pipeline,
    poll_interval_of,
    strict_model,
)
from generation.spec import GenerationRecord
from generation.store import CancelSettleable, GenerationStore
from infra import get_model_router
from infra.ai.base import (
    GenerationProgress,
    GenerationState,
    ModelProvider,
    PollCapable,
    PollPacing,
    SettledBillingCapable,
    SubmitBudget,
)
from infra.ai.router import ModelUnavailable
from infra.artifacts import artifact_urls
from infra.delivery import possibly_delivered as _possibly_delivered
from infra.queue.base import Job, JobQueue

logger = get_logger(__name__)

#: 已提示过「记录缺时间字段」的 id；上限防长期进程内存膨胀。
_BUDGET_MISSING_WARNED: set[str] = set()

#: 已提示过「字段超长被截断」的 (列名, 任务号)；上限同上。
#:
#: 轮询每一跳都会重新落一次事件，一个**永久**超长的标签否则会每跳每字段吼一次：
#: 日志量按任务量放大，真正的新问题反而被埋掉。所以按 (字段, 任务) 去重 ——
#: 不按字段全局去重，是为了换一条记录时仍能留下可寻的线索。
_CLIP_WARNED: set[tuple[str, str]] = set()

JOB_SUBMIT = "generation.submit"
JOB_POLL = "generation.poll"

_MAX_ERROR_LEN = 500
_MAX_BACKOFF_SEC = 30.0
#: 计费事件表快照列的宽度（`db.billing_events.GenerationChargeEvent`）。
#:
#: 业务表的同名列并不比这里宽：`template_key` 两张业务表都是 80，而事件表只有 64。
#: 原样透传时，一个 65 字符的 key 会让 PostgreSQL 把**整条事件**拒收 —— 而调用方
#: 只会看到「计费写入失败」一行日志，那笔已经发生的花费就这么静默消失了。
#: 所以落事件前按事件列宽截断（模板快照只用于看板归组，截断不改变归属判断）。
_EVENT_TEMPLATE_KEY_MAX = 64
_EVENT_TEMPLATE_VERSION_MAX = 32
_EVENT_TEMPLATE_NAME_MAX = 200
#: 事件表里另外三个「取自记录/驱动、长度不受我们控制」的列，同样会撑破列宽。
#:
#: `billing_mode` 来自前端参数、`model` 来自模型目录、`provider` 来自驱动名：
#: 任何一个超长，PostgreSQL 都会把**整条事件**拒收 —— 症状只是「计费写入失败」
#: 一行日志，那笔花费静默消失。所以落事件前统一按列宽截断并留警告；
#: `task_id` / `owner_id` 不在其中（身份字段被裁会压键，超长必须报错）。
_EVENT_MODEL_MAX = 64
_EVENT_PROVIDER_MAX = 32
_EVENT_BILLING_MODE_MAX = 16
# 免费队列排队动辄十几分钟，排队期间放宽轮询间隔（不浪费上游配额与本地线程），
# 且不消耗 `generation_max_polls` 次数（仍受 3 小时墙钟硬上限兜底）。
_QUEUED_POLL_INTERVAL_SEC = 15.0
#: 单跳轮询「问一次供应商 + 落库」的预算。
#:
#: **不要**再从 job 的硬超时里折算（原来是 `timeout_sec × 0.8`）：job 的硬超时
#: 还要覆盖落盘与收尾，两者共用一个数就会互相压制 —— 固定 60 秒时
#: `GENERATION_PERSIST_TIMEOUT_SEC`（300 秒）一次都等不到，慢盘上翻一个大视频
#: 会把整跳砍掉，poll job 进死信、任务永久停在 running（2026-11-19 的 P1-2）。
_POLL_QUERY_BUDGET_SEC = 48.0
#: 落盘之后还要做的事：资产库入库（含 ffmpeg 抽帧）、写封面、发事件。
#: 留一段固定余量，免得「落盘刚好在预算内完成、收尾却被腰斩」——
#: 那种情况比慢一拍更糟：`mark_succeeded` 已提交，草稿箱却是空的。
_POLL_FINISH_MARGIN_SEC = 120.0
#: 落盘重试的退避基数（秒）。只对「没有直链兜底」的地址生效（相对路径），
#: 用来挡对象存储的瞬时抖动；公网直链一次不成就退回直链，不重试。
_PERSIST_RETRY_BACKOFF_SEC = 1.0


def _provider_for(pipeline: GenerationPipeline, model: str) -> ModelProvider:
    """取供应商的唯一入口：**不许流水线自己塞一个解析器绕过路由**。

    以前这里有 `getattr(pipeline, "resolve_provider", None)` 的后门：模板替换
    用它来「不许兜底」。后果是解析规则散在业务模块里，路由的校验（模型归属、
    别名、默认模型）被整段跳过，谁都可以写一个不查目录的解析器，而且调用方
    看不出自己绕过了什么。现在改成声明式开关 + 路由内部收紧。
    """
    return get_model_router().provider_for(model, allow_fallback=not strict_model(pipeline))

SUBMIT_UNKNOWN_MESSAGE = (
    "提交结果未知：请求已发出但未确认供应商是否受理，为避免重复计费未自动重试，"
    "请核对后手动重试"
)

#: 终态计数：资金链路的提交失败率 / 结果未知数只能靠日志统计时无法告警。
SETTLED = METRICS.counter(
    "generation_settled_total",
    "生成终态数量",
    ("kind", "outcome"),
)

OWNER_DISABLED_MESSAGE = "发起人账号已停用，任务未提交（避免继续产生费用）"


class OutputNotPersisted(RuntimeError):
    """产物没能落进自己的存储，而供应商给的地址又不可长期访问。

    单独一个异常类型：它必须能把「判失败」和「这一跳偶发失败、下跳重试」区分开。
    前者是终态（用户要凭任务号去核对），后者只是慢一拍。
    """


class SubmitRightHeld(RuntimeError):
    """提交权被别人持有：这一轮**不提交**，退避后重试。

    单独一个异常类型：它必须能被日志与用例分辨出来 —— 「别人正在提交」与
    「提交准备失败」的处理完全相反（前者不判失败、只退避重试，后者把记录判死）。
    """


def _is_public_url(url: str) -> bool:
    """地址是不是「长期可访问」的公网直链。

    只认 `http(s)`：本地执行器型供应商回的是相对路径
    （`/api/v1/templates/replacement-runs/<run>/output`），它既不能直接播放，
    也不能当对象 key 用 —— 拿它当兜底等于给用户一个 404 的「已完成」。
    """
    return url.startswith(("http://", "https://"))


def _throttle_delays() -> tuple[float, ...]:
    """解析 `GENERATION_THROTTLE_DELAYS`（秒，逗号分隔）。

    坏值跳过而不是让整条链路崩：这是运维可调的等待表，写错一个字母的后果应该是
    「少等一轮」，不是「所有任务提交都抛异常」。
    """
    delays: list[float] = []
    for part in str(settings.generation_throttle_delays).split(","):
        text = part.strip()
        if not text:
            continue
        try:
            value = float(text)
        except ValueError:
            logger.warning("GENERATION_THROTTLE_DELAYS 里有非数字，忽略：%r", text)
            continue
        if value > 0:
            delays.append(value)
    return tuple(delays)


def _clip_snapshot(
    value: str | None, limit: int, column: str, *, kind: str, task_id: str
) -> str | None:
    """把「可截断的列」裁到计费事件表的列宽，超长时留一条警告。

    适用于模板快照与 `model` / `provider` / `billing_mode` 这类展示、归组用的
    标签：截断只会让看板少识别一个变体，不落事件则会让一笔已发生的花费消失。

    **不要**拿它处理 `task_id` / `owner_id` / `external_ref`：身份字段被裁会把
    两条不同的事件压成一个键，那种超长必须报错（见 `infra.billing.store` 的
    `_guard_*`）。

    警告按 (列名, 任务号) 只留一条（见 `_CLIP_WARNED`）：截断本身每次都做，
    只是不再每跳重复同一句话。
    """
    if value is None or len(value) <= limit:
        return value
    key = (column, task_id)
    if key not in _CLIP_WARNED:
        if len(_CLIP_WARNED) > 512:
            _CLIP_WARNED.clear()
        _CLIP_WARNED.add(key)
        logger.warning(
            "计费事件字段超长，按列宽截断 column=%s limit=%d len=%d kind=%s id=%s",
            column,
            limit,
            len(value),
            kind,
            task_id,
        )
    return value[:limit]


# 「这次提交有没有可能已被上游受理」由 `infra/delivery.py` **统一**判定。
#
# 为什么必须共用一份：提交台账（`modules/model_driver/kit/submission_guard.py`）
# 要把每一轮提交记成「明确拒绝」还是「可能已受理」，用的必须是同一套规则 ——
# 否则两边结论打架（框架判「可安全重试」、台账判「可能已受理」）时，人会同时
# 看到「任务失败」与「可能已计费」两句矛盾的话。
#
# 保留 `_possibly_delivered` 这个名字：既有测试直接 `from generation.runner
# import _possibly_delivered`，改名会让它们静默失去被测对象。
# import _possibly_delivered



class GenerationRunner:
    def __init__(self, queue: JobQueue) -> None:
        self._queue = queue

    # ------------------------------------------------------------------ 入口
    async def dispatch(self, kind: str, record_id: str) -> str:
        """任务创建后调用：把提交动作入队。

        业务 service 只写这一行，不关心供应商、重试、轮询。
        """
        get_pipeline(kind)  # 未注册立即暴露，而不是异步失败后才发现
        job = Job(
            name=JOB_SUBMIT,
            payload={"kind": kind, "record_id": record_id},
            idempotency_key=f"submit:{kind}:{record_id}",
            timeout_sec=await self._submit_budget(kind, record_id),
        )
        return await self._queue.enqueue(job)

    #: 框架默认的提交预算（秒）。驱动没声明 `submit_timeout_sec` 时用它。
    _DEFAULT_SUBMIT_TIMEOUT_SEC = 120.0
    #: 在驱动自报预算之外留给建连 / 序列化 / 落库的余量
    _SUBMIT_TIMEOUT_MARGIN_SEC = 30.0

    async def _submit_budget(self, kind: str, record_id: str) -> float:
        """提交 job 的硬超时 = 驱动的提交预算 + 余量。

        写死一个值会与驱动声明打架：agnes 声明 180 秒（2K 图 / 上游排队），
        框架按 120 秒取消 handler，任务重投时 `submit_attempts=1` 且没有
        external_id，于是被判「提交结果未知」——钱可能花了、图丢了、还不许重试。
        预算解析失败一律回退默认值：算不出来也必须能提交。

        **同步形态（`supports_poll=False`）必须把落盘预算也算进来**：同步供应商在
        `submit` 里就等到了结果，落盘发生在**同一个 submit job 内**（见
        `handle_submit` 的 `_settle`）。轮询侧早就把落盘放在查询预算之外
        （`_poll_job_timeout` = 查询 + 落盘 + 余量）——提交侧漏了这一项，
        落盘就会被 job 的硬超时腰斩：重投 → 走轮询 → 同步驱动判死 →
        已付费的产物丢失，而失败文案还引导用户重试（= 第二笔账单）。

        **形态认不出来时按同步算**：预算是上限，多给只会让「卡住的提交」
        晚一点被杀掉，不会让正常提交变慢。
        """
        declared: object = None
        sync_shape = True
        try:
            async with get_session_factory()() as session:
                record = await get_pipeline(kind).store(session).load(record_id)
            if record is not None:
                provider = _provider_for(get_pipeline(kind), record.model)
                declared = (
                    provider.submit_timeout_sec
                    if isinstance(provider, SubmitBudget)
                    else None
                )
                # 形态判定按**协议**走（与 `generation/recovery.py`、
                # `modules/task/pipeline.py` 同一形状）：没实现 `PollCapable` 的
                # 供应商一律按**同步**算 —— 提交预算里必须带上落盘的那一段
                # （兜底路径也不能少，见本函数的注释）。
                #
                # 早先写的是 `not provider.supports_poll`：属性没声明时抛
                # AttributeError → 被上面的 except 吃掉 → 整笔预算退回默认值
                # （落盘那段就没了），而 mypy 也因此报「没有这个属性」。
                sync_shape = not (
                    isinstance(provider, PollCapable) and provider.supports_poll
                )
        except Exception:  # noqa: BLE001 - 预算算不出来不该阻止提交
            logger.warning("提交超时预算解析失败，按默认值 kind=%s id=%s", kind, record_id)
        if not isinstance(declared, (int, float)) or isinstance(declared, bool) or declared <= 0:
            base = self._DEFAULT_SUBMIT_TIMEOUT_SEC
        else:
            base = float(declared)
        budget = base + self._SUBMIT_TIMEOUT_MARGIN_SEC
        if sync_shape:
            # 同步形态的落盘就在这个 job 里，得给它留出预算
            budget += float(settings.generation_persist_timeout_sec)
        return budget

    async def resume(self, kind: str, record_id: str, *, delay: float = 0) -> None:
        """进程重启后恢复：只续轮询，**绝不重新提交**。

        已有 `external_id` 意味着供应商侧任务已经在跑（也可能已经扣费），
        再走一遍 `dispatch` 会重复提交、重复计费，并生成两个不同的产物。

        注意：轮询预算是「本次进程生命周期」内的计数，重启会归零。
        也就是说反复重启的极端情况下，单条任务可能超过 `generation_timeout_sec`
        仍在轮询。要严格按墙钟时间算，得把 polls 持久化到记录上（当前未做，
        因为重启本身是异常事件，且供应商侧同样有自己的超时）。
        """
        get_pipeline(kind)
        await self._schedule_poll(kind, record_id, polls=0, delay=delay)

    # ------------------------------------------------------------------ 提交
    async def handle_submit(self, job: Job) -> None:
        kind, record_id = self._ticket(job)
        pipeline = get_pipeline(kind)
        factory = get_session_factory()

        async with factory() as session:
            store = pipeline.store(session)
            record = await store.load(record_id)
            if record is None:
                logger.warning("生成记录不存在，跳过 kind=%s id=%s", kind, record_id)
                return
            if record.terminal:
                return

            if record.submitted:
                # 幂等：上次提交其实成功了，只是没来得及写库
                logger.info("记录已有 external_id，跳过提交 id=%s", record_id)
            elif record.submit_unknown:
                # 进程在「供应商已受理 → 写库」之间崩过。库里既没有 external_id
                # 也没有成功记录，无法判断供应商是否已经扣费，因此**绝不自动重提**：
                # 宁可让一条任务失败等人核对，也不能产生第二份账单。
                #
                # 但它可能还在提交窗口内：停机把 submit job release 回队列、或租约
                # 到期被重投时，另一个实例（或同一实例尚未退出的旧进程）可能仍在
                # 提交/落盘。提交 job 的硬超时就是「提交预算 + 余量 + 落盘预算」，
                # 窗口内先跳过不判死，到期后由周期巡检 / 下次启动恢复判死（审查 P2-3）。
                started_at = record.timeout_started_at or record.created_at
                if started_at is not None:
                    if started_at.tzinfo is None:
                        started_at = started_at.replace(tzinfo=UTC)
                    window = await self._submit_budget(kind, record_id)
                    if await read_now(session) < started_at + timedelta(seconds=window):
                        logger.warning(
                            "提交结果未知但仍在提交窗口内（可能仍在提交/落盘），跳过判死 "
                            "kind=%s id=%s attempts=%d",
                            kind,
                            record_id,
                            record.submit_attempts,
                        )
                        return
                logger.warning(
                    "提交结果未知，跳过自动重提（可能已计费）kind=%s id=%s attempts=%d",
                    kind,
                    record_id,
                    record.submit_attempts,
                )
                await self._fail(
                    store=store,
                    session=session,
                    kind=kind,
                    record_id=record_id,
                    owner_id=record.owner_id,
                    message=SUBMIT_UNKNOWN_MESSAGE,
                )
                return
            else:
                # 发起人已被停用：不再替一个被关在门外的人花钱。
                # 放在这里而不是更早，是因为「已经拿到 external_id」的任务在上面就返回了
                # （钱已经花了，停掉只会让成片烂在盘里），只有还没提交过的才拦。
                # 三态语义：None（查不到 / 没接实现）按放行，见 core/ports/accounts.py。
                if await account_is_active(record.owner_id) is False:
                    logger.warning(
                        "发起人已停用，取消提交 kind=%s id=%s owner=%s",
                        kind,
                        record_id,
                        record.owner_id,
                    )
                    await self._fail(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=OWNER_DISABLED_MESSAGE,
                    )
                    return

                # 「记录提交意图」不是「调用供应商」：它出错说明代码有问题
                # （典型是脚手架里的占位实现），此时请求根本没发出去。
                # 必须在 try 之外拦下来：落进下面的分支会被误判成「可能已计费」（R4-03）
                slot_taken = False
                try:
                    if not await store.mark_submitting(record_id):
                        # 抢不到提交权：**三种情况必须分开**。合成一种就会把
                        # 「别人正在提交」当成「记录已终态」而放弃本轮，
                        # 或者把「别人已经提交成功」当成失败。
                        fresh = await store.load(record_id)
                        if fresh is None or fresh.terminal:
                            # 排队期间已被取消（或记录被删）：不能再向供应商提交，
                            # 否则用户已经看到「已取消」，账单却照样产生
                            logger.info("记录已终态，放弃提交 kind=%s id=%s", kind, record_id)
                            return
                        if fresh.submitted:
                            # 别人已经提交成功：赢家会排轮询，这里绝不重复提交
                            logger.info(
                                "记录已由他人提交，放弃本次提交 kind=%s id=%s",
                                kind,
                                record_id,
                            )
                            return
                        # 未终态、未提交：别人正持有提交权 → 退避重试（不判失败）
                        logger.info(
                            "提交权已被他人占用，退避重试 kind=%s id=%s", kind, record_id
                        )
                        slot_taken = True
                    else:
                        await session.commit()
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "提交准备失败（未调用供应商）kind=%s id=%s", kind, record_id
                    )
                    await self._fail(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=f"提交准备失败：{exc}"[:_MAX_ERROR_LEN],
                    )
                    return

                if slot_taken:
                    # 别人持有提交权 → 抛出去让 worker 退避重试。
                    # **不能在上面的 try 里 raise**：那会被 except 捕到并判成
                    # 「提交准备失败」而把任务判死 —— 那正是要避免的结果。
                    #
                    # 也不能用裸 `raise`：这里已经在 except 块之外，没有「当前异常」
                    # 可重抛，裸 raise 会变成 `RuntimeError: No active exception to
                    # reraise` —— 行为凑巧对（worker 会重试），日志里却是一句
                    # 天书。所以抛一个有意义的异常类型。
                    raise SubmitRightHeld(
                        "提交权已被他人占用，本轮不提交，退避后重试"
                    )

                # 「解析供应商 + 构造请求」都发生在请求发出**之前**，出错是我们
                # 自己的 bug（模型配置写错、记录缺字段）。放进下面的 try 会被
                # `_possibly_delivered` 判成「供应商可能已受理」——它对非 AppError
                # 一律返回 True——于是自动重试被永久放弃，锅推给了上游。
                try:
                    provider = _provider_for(pipeline, record.model)
                    request = await pipeline.build_request(record)
                except ModelUnavailable as exc:
                    # 模型已下线：直接把这个原因说给用户，不要包成「无法构造」
                    logger.warning(
                        "模型已下线，提交终止 kind=%s id=%s err=%s", kind, record_id, exc
                    )
                    await store.clear_submit_attempt(record_id)
                    await self._fail(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=str(exc)[:_MAX_ERROR_LEN],
                    )
                    return
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "生成请求构造失败（未调用供应商）kind=%s id=%s", kind, record_id
                    )
                    await store.clear_submit_attempt(record_id)
                    await self._fail(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=f"生成请求无法构造：{exc}"[:_MAX_ERROR_LEN],
                    )
                    return

                try:
                    delivered = await provider.submit(request)
                except RateLimited as exc:
                    # 限流 / 上游队列满：**确定没受理**（429 语义），所以可以安全重投；
                    # 而且它不是失败，只是「还没轮到」。
                    #
                    # 这里不能交给 worker 的 2s/4s 指数退避：那张表是给瞬时抖动用的，
                    # 上游视频队列满了要等的是别人跑完，6 秒内打三次必然还是满的，
                    # 用户看到的是一句像永久失败的「提交生成失败」。
                    # 所以按 `GENERATION_THROTTLE_DELAYS` 排队重投，任务保持 queued。
                    logger.warning(
                        "提交被上游限流，转入排队 kind=%s id=%s err=%s", kind, record_id, exc
                    )
                    await store.clear_submit_attempt(record_id)
                    delays = _throttle_delays()
                    used = int(job.payload.get("throttle_retries") or 0)
                    if used < len(delays):
                        await session.commit()
                        await self._queue.enqueue(
                            Job(
                                name=job.name,
                                payload={**job.payload, "throttle_retries": used + 1},
                                # **必须带幂等键**。`dispatch()` 入队时用
                                # `submit:{kind}:{record_id}`，队列靠它在途去重；
                                # 这条无键重投会让同一记录同时存在两条提交作业：
                                # 父作业 `ack` 把有键的那行删掉、键随之释放，巡检
                                # 再 `dispatch()` 就会**再插一条带键的** —— 两条作业
                                # 各调一次 `provider.submit()`，而 `handle_submit`
                                # 唯一的防线是看记录有没有 `external_id`，并发读到的
                                # 都是空 → 双计费。
                                idempotency_key=job.idempotency_key,
                                # max_attempts 与原来一致：这条新作业万一撞上
                                # 的是另一种瞬时故障，仍然按普通重试处理
                                max_attempts=job.max_attempts,
                                timeout_sec=job.timeout_sec,
                            ),
                            delay=delays[used],
                        )
                        logger.info(
                            "排队重试 %d/%d：%0.0f 秒后再提交 kind=%s id=%s",
                            used + 1,
                            len(delays),
                            delays[used],
                            kind,
                            record_id,
                        )
                        return
                    await self._fail(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=(
                            f"上游一直排队（等了 {sum(delays):.0f} 秒、重试 {used} 次仍被拒）："
                            f"{exc}"
                        )[:_MAX_ERROR_LEN],
                    )
                    return
                except Exception as exc:  # noqa: BLE001
                    logger.exception("提交生成失败 kind=%s id=%s", kind, record_id)

                    if getattr(exc, "no_submission_sent", False):
                        # 回执冲突：本次**没有发出**付费请求，是另一个实例正在提交
                        # 或持有回执。清标记/判死都会破坏赢家的记录；保留意图标记
                        # 让 worker 退避重试，等赢家把结果落库。
                        logger.warning(
                            "提交被并发抢占（本次未发出请求），退避重试 kind=%s id=%s",
                            kind,
                            record_id,
                        )
                        raise

                    if _possibly_delivered(exc):
                        # 超时 / 5xx / 连接中途断开：请求已发出，供应商可能已受理。
                        # 清标记重试就是在赌「它没收到」，赌错 = 第二份账单，
                        # 所以保留意图标记、置为「结果未知」失败等人核对。
                        await self._fail(
                            store=store,
                            session=session,
                            kind=kind,
                            record_id=record_id,
                            owner_id=record.owner_id,
                            message=SUBMIT_UNKNOWN_MESSAGE,
                        )
                        return

                    # 确定没送达（4xx 拒绝 / 根本连不上 / 功能未实现）：
                    # 清掉意图标记，允许安全重试
                    await store.clear_submit_attempt(record_id)
                    if self._retryable(exc, job):
                        await session.commit()
                        raise  # 交给 worker nack + 指数退避重试

                    await self._fail(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=f"提交生成失败：{exc}"[:_MAX_ERROR_LEN],
                    )
                    return

                # 同步供应商（多数图片厂商）在 submit 里就等到了结果，
                # 这里拿到的是终态快照而不是任务 ID
                resolved_id: str
                sync_result: GenerationProgress | None
                if isinstance(delivered, GenerationProgress):
                    sync_result = delivered
                    resolved_id = delivered.external_id
                else:
                    sync_result = None
                    resolved_id = delivered

                # 同步供应商在 submit 里就给了终态快照：它带的消耗样本属于
                # 「这次响应」，此刻就落事件，不要等终态收尾（那条路径可能提前返回）。
                if sync_result is not None:
                    await self._record_billing(
                        kind=kind,
                        record=record,
                        provider_name=getattr(provider, "name", ""),
                        sample=sync_result.billing,
                        task_state=sync_result.state.value,
                    )

                if not await store.mark_submitted(record_id, resolved_id):
                    # 提交期间被取消：供应商那边**可能已经受理**（钱照花），而记录
                    # 已是终态，既不能继续轮询写回结果，也不会被启动恢复捞到。
                    # 所以不能只记一条日志：任务号要留痕（审计），并尽力取消，
                    # 否则这笔钱只会在账单上现形、且无从对账。
                    logger.warning(
                        "记录已终态，提交结果无处安放 kind=%s id=%s external=%s",
                        kind,
                        record_id,
                        resolved_id,
                    )
                    await audit(
                        "generation.submit.discarded",
                        actor_id=record.owner_id,
                        target_type="generation",
                        target_id=record_id,
                        detail={"kind": kind, "externalId": resolved_id, "reason": "terminal"},
                    )
                    with contextlib.suppress(Exception):
                        await provider.cancel(resolved_id)
                    return
                # `mark_submitted` 只发一条 UPDATE，**不会**把新任务号回写进刚读出来的
                # 这份记录（`generation/store.py` 的接口约定就是如此）。不在这里补一句，
                # 下面同一分支上的同步终态补拉与 `_settle(external_id=...)` 拿到的都是
                # `None` —— 补拉就会带着空 `external_ref` 去问上游，等于没问。
                record.external_id = resolved_id
                await session.commit()
                await self._emit(
                    EVT_GENERATION_SUBMITTED,
                    kind=kind,
                    record_id=record_id,
                    owner_id=record.owner_id,
                    model=record.model,
                    external_id=resolved_id,
                )

                if sync_result is not None and sync_result.state.terminal:
                    # 已经出结果，再排一次轮询只是白跑一跳
                    #
                    # 同步供应商同样享有「终态补拉一次」：它在 submit 里就拿到了终态，
                    # 之后一次轮询都不会走 —— 漏掉这里，声明了 `SettledBillingCapable`
                    # 的同步驱动永远拿不到真实结算值（只有预估）。放在 `_settle` 之前：
                    # 落库之后这条记录就冻结了，补拉再失败也只留日志，不影响判定。
                    # 「至多一次」的边界见 `_settle_billing`（重放只会重复问上游）。
                    await self._settle_billing(
                        kind=kind,
                        record=record,
                        provider=provider,
                        task_state=sync_result.state.value,
                    )
                    await self._settle(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        model=record.model,
                        result=sync_result,
                        # 用**刚拿到的**任务号，不是提交前读到的快照：
                        # record 是进 submit 之前加载的，那时的 external_id 还是空的
                        # —— 落盘失败时 OutputNotPersisted 的文案里就会说
                        # 「（未取得任务号）」，而真实任务号已经入库了。
                        # 这个异常的设计目的正是让用户凭任务号去核对。
                        external_id=resolved_id,
                    )
                    return

        # 首跳也按这条链路的节奏：慢供应商 2 秒就问一次纯属浪费，还可能撞上
        # 上游的查询频率限制。供应商解析不出来时回退到「全局 + 业务声明」。
        try:
            interval = self._pacing(pipeline, _provider_for(pipeline, record.model))
        except Exception:  # noqa: BLE001 - 算不出节奏不能挡住已提交的记录
            logger.warning(
                "首跳节奏解析失败，按默认节奏 kind=%s id=%s", kind, record_id
            )
            interval = self._pacing(pipeline, None)
        await self._schedule_poll(
            kind,
            record_id,
            polls=0,
            delay=interval,
            # 用记录上的任务号（它刚被写成 resolved_id）：不依赖局部分支里的
            # 临时变量在某条路径上是否已经绑定。
            external_id=record.external_id,
        )

    # ------------------------------------------------------------------ 轮询
    async def handle_poll(self, job: Job) -> None:
        kind, record_id = self._ticket(job)
        polls = int(job.payload.get("polls", 0))
        pipeline = get_pipeline(kind)
        factory = get_session_factory()
        next_delay: float | None = None
        queued_wait = False
        # 这条链路的**基础节奏**（供应商还没解析出来时的口径）：全局兜底 +
        # 业务链路声明。用于两处「供应商解析不了也必须有值」的地方 —— 次数上限
        # 的折算与退避底（模型下线、路由异常时都要继续往下走）。
        base_interval = self._pacing(pipeline, None)
        # 记录可能因为「读库就抛异常」而根本没被赋值：下一跳要用它的任务号，
        # 所以先给个空值（下面读到了会被覆盖）。
        record: GenerationRecord | None = None

        try:
            # 这一跳的预算只覆盖「问一次供应商」。
            #
            # 它与 job 的硬超时是**两个数**：硬超时还要容下落盘（自己的
            # `GENERATION_PERSIST_TIMEOUT_SEC`）与收尾（入库、发事件）。
            # 曾经两者共用一个 `timeout_sec × 0.8`，结果 300 秒的落盘预算
            # 被 60 秒的硬超时裁掉，慢盘上必然腰斩（见 `_POLL_QUERY_BUDGET_SEC`）。
            budget = _POLL_QUERY_BUDGET_SEC
            # 会话开在超时块**外面**：成功了还要用它写终态与事件。
            async with factory() as session:
                store = pipeline.store(session)
                # 成功时只记「供应商说成功了」；失败由终态事务统一收口。
                #: 预算内只记「供应商说成功了」，落盘与提交都留到预算外做
                succeeded: tuple[Any, Any, Any] | None = None
                #: 失败终态同理：结算补拉可能很慢（如外部账单分页接口），
                #: 放到预算外做，避免已失败的任务被外层超时反复取消、排下一跳。
                failed_terminal: tuple[Any, Any, Any] | None = None
                # 轮询也有硬上限：单次 poll 卡住（供应商不回、连接半开）会一直占着协程，
                # 队列 timeout 到点直接丢弃 job，整条轮询链就断了。超时按普通异常兜住，
                # 由下面的 except 排下一跳。
                async with asyncio.timeout(budget):
                    record = await store.load(record_id)
                    if record is None or record.terminal:
                        # 静默返回过：任务卡住时日志里看不到这一跳来过，无法区分
                        # 「worker 没消费」与「消费了但直接 return」。留一条。
                        logger.info(
                            "轮询跳过：记录不存在或已终态 kind=%s id=%s polls=%d "
                            "record_none=%s terminal=%s",
                            kind,
                            record_id,
                            polls,
                            record is None,
                            getattr(record, "terminal", None) if record else None,
                        )
                        return
                    if not record.external_id:
                        # 记录没有任务号：**不在这儿发起提交**。
                        #
                        # 旧实现在这里 dispatch，理由是「状态被重置过（如手动重试）
                        # 就重新走提交」。但手动重试自己会排一条提交作业，而
                        # **用户点重试后旧的轮询作业还留在队列里**——旧作业醒来时
                        # 记录可能恰好没有 external_id（新提交还没完成），于是它
                        # 再发一次提交 = 第二笔账单。
                        #
                        # 现在只记日志返回：提交归提交作业，这里再排一次就是双提交。
                        logger.info(
                            "轮询跳过：记录没有 external_id（提交由提交作业负责）"
                            " kind=%s id=%s polls=%d",
                            kind,
                            record_id,
                            polls,
                        )
                        return
                    stale_external = str(job.payload.get("external_id") or "")
                    if stale_external and stale_external != record.external_id:
                        # 这一跳属于**旧轮次**（用户点过重试，任务号已经换了）。
                        #
                        # 旧轮次的轮询次数不能算进新轮次：新一轮的 poll 在入队时
                        # 撞上了同幂等键的在途行，载荷被丢弃（队列不覆盖在途行的
                        # 载荷 —— 那是对带租约行的丢失更新）。所以这里补排一条
                        # polls=0 的新轮询：它走「续接」机制写进父行的 next_job，
                        # 由 ack 原地转成 pending，不新建行也不占幂等键。
                        logger.info(
                            "轮询属于旧轮次，改排新一轮 kind=%s id=%s polls=%d old=%s new=%s",
                            kind,
                            record_id,
                            polls,
                            stale_external,
                            record.external_id,
                        )
                        await self._schedule_poll(
                            kind,
                            record_id,
                            polls=0,
                            delay=base_interval,
                            external_id=record.external_id,
                        )
                        return

                    # 「现在」一律取**数据库时钟**：判定必须与本轮起点同源，
                    # 否则两台机器的时钟偏差会随时长累积，把在飞的已付费任务
                    # 提前判死（见 `db/clock.py`）。一次轮询跳只读一次。
                    now = await read_now(session)

                    if self._timed_out(record, now):
                        # 墙钟预算优先于轮询次数：max_polls 是「本次进程内」的计数，
                        # 重启会归零（见 resume 的注释），反复重启时它永远到不了上限
                        message = self._timeout_message(record, polls, reason="墙钟", now=now)
                        logger.warning(
                            "墙钟超时 kind=%s id=%s polls=%d elapsed=%.0fs budget=%ds progress=%d",
                            kind,
                            record_id,
                            polls,
                            self._elapsed_seconds(record, now),
                            settings.generation_timeout_sec,
                            record.progress,
                        )
                        if await self._settle_failed(
                            store=store,
                            session=session,
                            kind=kind,
                            record_id=record_id,
                            owner_id=record.owner_id,
                            message=message,
                        ):
                            await session.commit()
                        return

                    # 次数上限按这条链路的节奏折算（墙钟能容纳几次就是几次），
                    # 而不是照抄配置里的 `GENERATION_MAX_POLLS`：慢链路下配置
                    # 的 900 次永远到不了，写进日志会让人以为「才轮了 180 次就
                    # 超时了，是不是漏判了」（2026-11-19 排障那半小时的由来）。
                    #
                    # 这里用 `base_interval`（还没解析供应商，口径是「全局 + 业务
                    # 声明」）而不是真实节奏：真实节奏只会**更慢**，折算值只会
                    # **更大** —— 而更大的次数上限意味着墙钟一定先到，判定结果
                    # 不变（原本能跑完的任务不会提前失败）。把供应商解析提到
                    # 判定之前会改变「模型已下线」与「次数用尽」的先后顺序，
                    # 那是语义变更，不该由这个优化捎带。
                    max_polls = self._effective_max_polls(base_interval)
                    if polls >= max_polls:
                        # 事件里的 error 与落库文案必须一致：接上通知渠道后，
                        # 用户收到的说法不能和任务详情页不一样（R4-10）
                        message = self._timeout_message(
                            record, polls, reason="轮询次数", limit=max_polls, now=now
                        )
                        logger.warning(
                            "轮询次数用尽 kind=%s id=%s polls=%d max=%d elapsed=%.0fs progress=%d",
                            kind,
                            record_id,
                            polls,
                            max_polls,
                            self._elapsed_seconds(record, now),
                            record.progress,
                        )
                        if await self._settle_failed(
                            store=store,
                            session=session,
                            kind=kind,
                            record_id=record_id,
                            owner_id=record.owner_id,
                            message=message,
                        ):
                            await session.commit()
                        return

                    interval = base_interval
                    try:
                        provider = _provider_for(pipeline, record.model)
                        # 轮询节奏由三方共同决定，取最慢：全局兜底 + 业务链路声明
                        # + 驱动声明。Agnes 视频的查询接口对频率敏感（2 秒一问会被
                        # 429「查询过于频繁」挡回来），驱动声明 `poll_interval_sec`
                        # 后，这条链路按它的节奏问。
                        interval = self._pacing(pipeline, provider)
                    except ModelUnavailable as exc:
                        # 模型已下线：这条历史记录**不可能再有结果**。
                        # 当场判失败，别把它当成瞬时故障退避重试——退避会让它
                        # 在队列里反复醒来又失败，用户等满墙钟预算看到的却是
                        # 「生成超时，请重试」，完全指不出真正原因。
                        #
                        # 但「判失败」不是所有流水线都想要的：替换链跑的是**已经
                        # 付费**的任务，渠道停用只说明联系不上供应商，判失败会
                        # 诱导用户重试 → 重复计费。它声明 `fail_on_model_gone=False`，
                        # 保留 `running` 等人工核对。
                        if not fail_on_model_gone(pipeline):
                            logger.warning(
                                "模型已下线，按流水线声明保留任务等人工处理 "
                                "kind=%s id=%s polls=%d err=%s",
                                kind,
                                record_id,
                                polls,
                                exc,
                            )
                            # **必须在这里收手**：解析供应商失败时 `provider` 根本没绑定，
                            # 往下走就是 NameError → 被下面那个 `except Exception`
                            # 当成「轮询失败（稍后重试）」吞掉：日志里只剩一句误导性的
                            # 重试提示，真因（模型已下线）被埋掉，任务还在队列里反复空转。
                            # 声明「保留等人工核对」的流水线，正是不该再自动轮询。
                            return
                        else:
                            message = str(exc)[:_MAX_ERROR_LEN]
                            logger.warning(
                                "模型已下线，终止轮询 kind=%s id=%s polls=%d err=%s",
                                kind,
                                record_id,
                                polls,
                                exc,
                            )
                            if await self._settle_failed(
                                store=store,
                                session=session,
                                kind=kind,
                                record_id=record_id,
                                owner_id=record.owner_id,
                                message=message,
                            ):
                                await session.commit()
                            return
                    try:
                        # 诊断：确认这一跳真的问了供应商，用的是哪个任务号/模型。
                        # 之前「polls 一直涨但状态不动」时，日志里没有任何轮询痕迹，
                        # 分不清是没走到这里、还是走了但结果被判成 RUNNING。
                        logger.debug(
                            "轮询发起 kind=%s id=%s polls=%d provider=%s ext=%s model=%s",
                            kind,
                            record_id,
                            polls,
                            getattr(provider, "name", type(provider).__name__),
                            record.external_id,
                            record.model,
                        )
                        result = await provider.poll(record.external_id, model=record.model)
                    except Exception as exc:  # noqa: BLE001
                        # 4xx / 501 是永久错误：任务号失效、参数不再被接受、
                        # 权限被收回。继续退避只会烧满墙钟预算，最后给用户一句
                        # 「生成超时，请重试」，把真正原因埋在日志里。
                        permanent = isinstance(exc, AppError) and not exc.retryable
                        if permanent:
                            message = str(exc)[:_MAX_ERROR_LEN]
                            logger.warning(
                                "轮询失败且不可重试，终止 kind=%s id=%s polls=%d err=%s",
                                kind,
                                record_id,
                                polls,
                                exc,
                            )
                            if await self._settle_failed(
                                store=store,
                                session=session,
                                kind=kind,
                                record_id=record_id,
                                owner_id=record.owner_id,
                                message=message,
                            ):
                                await session.commit()
                            return
                        logger.warning(
                            "轮询失败（稍后重试）kind=%s id=%s polls=%d err=%s",
                            kind,
                            record_id,
                            polls,
                            exc,
                        )
                        next_delay = self._backoff(polls, base=interval)
                    else:
                        # 每一次响应都可能带消耗样本（积分 / 金额）。先落事件再判状态：
                        # 样本属于「这次响应」这个时间点，`task_state` 也用它报的状态，
                        # 而不是下面落库后才变成的业务状态。
                        await self._record_billing(
                            kind=kind,
                            record=record,
                            provider_name=getattr(provider, "name", ""),
                            sample=result.billing,
                            task_state=result.state.value,
                        )
                        state = result.state
                        # 诊断：这一跳拿到的状态是排下一跳还是写终态，全靠它分辨。
                        logger.debug(
                            "轮询结果 kind=%s id=%s polls=%d state=%s progress=%s has_url=%s",
                            kind,
                            record_id,
                            polls,
                            state,
                            result.progress,
                            bool(result.output_url),
                        )

                        if state == GenerationState.SUCCEEDED:
                            # 落盘（可能几百 MB）**不能**在轮询预算里跑。
                            # 预算（`job.timeout_sec * 0.8` = 48 秒）是给「问一次
                            # 供应商」留的：一套 300MB 的成片下载塞进去就把它耗光，
                            # 这一跳被判「没拿到结果」，下一跳重新拉一遍，而它照样
                            # 超时 —— 无限重跳，产物永远进不了库。
                            #
                            # 结算补拉（终态补拉一次真实结算值）也可能访问很慢的
                            # 外部账单接口：必须在预算之外做，否则 48 秒查询预算被
                            # 它耗光，这一跳被外层超时取消，下一跳又看到 SUCCEEDED
                            # 再补拉超时，循环到墙钟判「生成超时」，而已付费的上游
                            # 结果永远落不了库（审查 P2-7）。
                            #
                            # 所以这里只记「拿到结果」，结算补拉、落盘与提交都放到
                            # 预算之外（见下方 `succeeded` 分支）。
                            succeeded = (record, result, provider)
                        elif state == GenerationState.FAILED:
                            if result.retryable and polls + 1 < self._effective_max_polls(
                                interval
                            ):
                                next_delay = self._backoff(polls, base=interval)
                            else:
                                # 失败也是终态：补拉结算与落终态都放到预算之外
                                # （见下方 `failed_terminal` 分支）。放在终态
                                # 落库**之前**调 —— 落库之后这条记录就冻结了。
                                failed_terminal = (record, result, provider)
                        elif state == GenerationState.CANCELLED:
                            # 取消不是「成功/失败」的结算点：不补拉结算，避免把
                            # 上游还没结算的取消误记成一笔账。
                            if not await self._settle_cancelled(
                                store=store,
                                session=session,
                                kind=kind,
                                record_id=record_id,
                                owner_id=record.owner_id,
                                message=(result.error or "上游已取消该任务")[:_MAX_ERROR_LEN],
                            ):
                                return
                            await session.commit()
                            return
                        else:
                            # 「排队」不等于「在生成」：免费队列按名额串行、限流队列按上游
                            # 节拍，把这段等待算进墙钟就等于「排得越久越容易被判超时」
                            # （2026-11-17 任务 29dc66ae 因此在 48% 被判超时，上游其实正常）。
                            queued_wait = bool(result.queued)
                            db_now = await read_now(session) if queued_wait else None
                            extended = (
                                await self._extend_deadline(
                                    store, record, kind, record_id, now=db_now
                                )
                                if queued_wait and isinstance(store, DeadlineExtendable)
                                else False
                            )
                            # 进度只增不减，且轮询期不报 100——供应商偶发回一个更小的值
                            # 会让用户看到进度条倒退；99 留给「已提交、还在等终态」。
                            progress = max(record.progress, min(99, result.progress))
                            progress_updated = (
                                progress != record.progress
                                and await store.mark_progress(record_id, progress)
                            )
                            # 排队期间进度常常停在同一个百分比：必须独立提交 extend_deadline
                            # 写入的 started_at，否则 session 退出即回滚、墙钟顺延会悄然失效。
                            if progress_updated or extended:
                                await session.commit()
                            if progress_updated:
                                await self._emit(
                                    EVT_GENERATION_PROGRESS,
                                    kind=kind,
                                    record_id=record_id,
                                    owner_id=record.owner_id,
                                    progress=progress,
                                )
                            next_delay = (
                                max(interval, _QUEUED_POLL_INTERVAL_SEC)
                                if queued_wait
                                else interval
                            )

                # ---- 预算之外：落盘 + 落库 ----
                #
                # 这一段刻意不在 `asyncio.timeout(budget)` 里（原来它在里面，
                # 于是 `_persist` 自己的 300 秒预算被外层 48 秒完全压制，
                # 配置项一次都不生效）。落盘慢是可以接受的，把这一跳判成
                # 「没拿到结果」才不可接受。
                if failed_terminal is not None:
                    record, result, provider = failed_terminal
                    # 补拉失败只留日志（_settle_billing 自己兜住）；它不再
                    # 消耗轮询预算，所以慢账单接口不会把失败终态拖成无限重跳。
                    await self._settle_billing(
                        kind=kind,
                        record=record,
                        provider=provider,
                        task_state=result.state.value,
                    )
                    if not await self._settle_failed(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        message=self._failure_message(record, result),
                    ):
                        return
                    await session.commit()
                    return
                if succeeded is not None:
                    record, result, provider = succeeded
                    await self._settle_billing(
                        kind=kind,
                        record=record,
                        provider=provider,
                        task_state=result.state.value,
                    )
                    try:
                        output_url = await self._persist(
                            kind,
                            record_id,
                            result.output_url,
                            persist_required=result.persist_required,
                            external_id=record.external_id,
                        )
                    except OutputNotPersisted as exc:
                        # 落盘失败且没有可用的直链兜底：**不能**标成功。
                        # 标成成功就是「已完成 + 播放 404 + 草稿箱空」三件事同时成立，
                        # 用户无法自救，值班的人也只能从存储日志里猜。
                        message = str(exc)[:_MAX_ERROR_LEN]
                        logger.error(
                            "产物未落库，判失败 kind=%s id=%s ext=%s",
                            kind,
                            record_id,
                            record.external_id,
                        )
                        if await self._settle_failed(
                            store=store,
                            session=session,
                            kind=kind,
                            record_id=record_id,
                            owner_id=record.owner_id,
                            message=message,
                        ):
                            await session.commit()
                        return
                    cover_url = self._persisted_cover(result, output_url)
                    # 终态保护必须接返回值：轮询期间用户点了取消时，
                    # `mark_succeeded` 会拒绝写入（记录已是 cancelled）。
                    if not await self._settle_succeeded(
                        store=store,
                        session=session,
                        kind=kind,
                        record_id=record_id,
                        owner_id=record.owner_id,
                        model=record.model,
                        output_url=output_url,
                        cover_url=cover_url,
                        progress=result.progress or 100,
                    ):
                        logger.info(
                            "记录已终态，丢弃轮询结果 kind=%s id=%s polls=%d",
                            kind,
                            record_id,
                            polls,
                        )
                        return
                    await session.commit()
                    # 诊断：落库已提交 = 用户此时能看到「已完成」。补跑那次就是
                    # 卡在这里之前；日志里出现这条即证明这一跳写库成功。
                    logger.info(
                        "轮询写库成功（completed）kind=%s id=%s polls=%d",
                        kind,
                        record_id,
                        polls,
                    )
                    # 归档/封面由同一事务写入的 generation.finalize 工作项重放，
                    # 不再依赖这一跳的剩余预算。
        except Exception:  # noqa: BLE001
            # 轮询 job 的 max_attempts=1，异常冒到 worker 会被直接丢弃；一旦丢弃，
            # 任务就永久停在 running（队列里已经没它的 job 了）。
            # 所以这里自己兜住：DB 抖动、进度写失败都只算「这一跳失败」，继续下一跳。
            logger.exception(
                "轮询执行异常（继续下一轮）kind=%s id=%s polls=%d", kind, record_id, polls
            )
            if next_delay is None:
                next_delay = self._backoff(polls, base=base_interval)

        if next_delay is not None:
            next_polls = polls if queued_wait else polls + 1
            # 诊断：每条「没写终态」的轮询都会排下一跳。连同上面的「轮询结果」
            # 一起看，就能判断是供应商一直回 RUNNING、还是异常退避在空转。
            logger.debug(
                "轮询排下一跳 kind=%s id=%s polls=%d -> %d delay=%.1fs queued=%s",
                kind,
                record_id,
                polls,
                next_polls,
                next_delay,
                queued_wait,
            )
            await self._schedule_poll(
                kind,
                record_id,
                polls=next_polls,
                delay=next_delay,
                external_id=record.external_id if record is not None else None,
            )

    # ------------------------------------------------------------------ 内部
    async def _persist(
        self,
        kind: str,
        record_id: str,
        url: str | None,
        *,
        persist_required: bool = False,
        external_id: str | None = None,
    ) -> str | None:
        """把供应商产物落到自己的存储上（可选钩子 `pipeline.persist_output`）。

        没有这个钩子时原样返回 —— 视频那类「供应商直链长期有效」的能力不必落盘。

        ## 落盘有**自己的预算**

        `_persist` 是在轮询那一跳的预算里跑的，而那一跳的预算是给「问一次供应商」
        留的。几百 MB 的成片下载塞进去就把它耗光 —— 预算耗尽会把这一跳判成
        「没拿到结果」，下一跳重新拉一遍，而它照样超时，于是**无限重跳**，
        产物永远进不了库。所以落盘单独计时（`GENERATION_PERSIST_TIMEOUT_SEC`），
        并在 job 的硬超时里为它留位置（见 `_poll_job_timeout`）。

        ## 兜底分两种地址，不能一律「退回原地址」

        原地址是公网 `https` 直链且未标 `persist_required` 时，落盘失败退回它是
        **可用结果**：片子还在，签名过期前能播。但本地执行器型供应商回的是
        相对路径，或去字幕这类供应商回的是会过期的临时 CDN 链接（`persist_required=True`），
        退回去等于给用户一个即将失效/404 的「已完成」，同时入库在生产环境会被
        白名单拦下。因此这两种情况落盘失败必须重试并最终**判失败**。
        """
        if not url:
            return url
        pipeline = get_pipeline(kind)
        if not isinstance(pipeline, Persistable):
            return url
        persist = pipeline.persist_output

        durable = _is_public_url(url) and not persist_required
        # 相对地址与必须搬运的临时直链没有兜底，多试两次把存储/CDN 瞬时抖动挡掉；
        # 耐久公网直链一次就够（失败时退回直链本身就是可用结果）。
        tries = 1 if durable else 3
        last: BaseException | None = None
        try:
            async with asyncio.timeout(settings.generation_persist_timeout_sec):
                for attempt in range(1, tries + 1):
                    try:
                        return await persist(record_id, url)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - 见下面的分流
                        last = exc
                        if attempt >= tries:
                            raise
                        logger.warning(
                            "产物落盘失败，%.0fs 后重试（%d/%d）kind=%s id=%s err=%s",
                            _PERSIST_RETRY_BACKOFF_SEC * attempt,
                            attempt,
                            tries,
                            kind,
                            record_id,
                            exc,
                        )
                        await asyncio.sleep(_PERSIST_RETRY_BACKOFF_SEC * attempt)
        except asyncio.CancelledError:
            # 取消**不能吞**：外层（队列 job timeout、进程关闭）正是靠这个异常
            # 停手；吞掉会让 worker 以为这一跳正常结束，接着去做 `mark_succeeded`。
            # 这里只留痕 —— 落盘被取消时「产物没进去」这件事要能查到。
            logger.warning("产物落盘期间被取消 kind=%s id=%s", kind, record_id)
            raise
        except Exception as exc:  # noqa: BLE001 - 失败分类见 docstring
            last = exc
        if durable and not isinstance(last, OutputNotPersisted):
            logger.error(
                "产物落盘失败，退回供应商直链 kind=%s id=%s err=%s", kind, record_id, last
            )
            return url
        if isinstance(last, OutputNotPersisted):
            raise last
        logger.error("产物落盘失败且无可用直链 kind=%s id=%s err=%s", kind, record_id, last)
        task_ref = external_id or "（未取得任务号）"
        raise OutputNotPersisted(
            "产物未落库：成片没能从运行工作区搬进对象存储，而原地址不是可长期访问的直链。"
            f"上游任务号 {task_ref} 的结果可能仍在运行归档里，请核对后再决定是否重试"
        ) from last

    async def _archive(
        self,
        kind: str,
        session: AsyncSession,
        record_id: str,
        stored: str | None,
        *,
        raise_on_error: bool = False,
    ) -> None:
        """把生成结果送进资产库草稿箱（可选钩子 `pipeline.archive_request`）。

        这是「AI 生成的图 / 视频先进草稿箱，本人确认后才进库」的唯一入口。
        没有这一步，资产库的草稿箱永远是个空架子：`POST /assets/from-generation`
        与 `library-ingest` 端口都建好了，但没有任何人调用它们（2026-11-10 查出的
        线上问题——用户生成完图去草稿箱，一条都没有）。

        **为什么是钩子而不是框架里写死字段映射**：`image_jobs.size`、
        `video_tasks.aspect_ratio` 分别怎么对应入库快照，是各业务模块自己的事；
        框架连它们的 ORM 实体都不认识，硬写一张映射表就是把三个模块的知识
        塞回框架里。模块不实现这个钩子 = 它的产物不进草稿箱，语义明确。

        **失败只记日志**：此刻生成已经 commit 成功，用户界面上就是「生成完成」。
        这里抛异常会把它改成失败，用户会以为图没了；静默吞掉又无法排查，所以
        留一条带 `kind/id` 的 error 日志，并保持 `source_key` 幂等——同一个任务
        再跑一次（重试、恢复）不会产生第二行草稿。
        """
        if not stored:
            return
        pipeline = get_pipeline(kind)
        if not isinstance(pipeline, ArchiveRequestable):
            return
        build = pipeline.archive_request
        if not has_library_ingest():
            # 生成与资产库可以分别部署（资产库还没上线的环境）。库不在时打断
            # 生成是更坏的选择：用户连生成都用不了。留痕，等库上线后由重试补齐。
            logger.warning(
                "资产库入库端口未注册，生成结果不落草稿箱 kind=%s id=%s", kind, record_id
            )
            if raise_on_error:
                # 用**专用异常**：outbox 据此判断「这是暂时失败，挂起等库上线」，
                # 而不是「重试几次后转 failed 留档」——后者会让生成成功的任务
                # 在草稿箱里永远缺一条，而这条链路的承诺恰恰是「等库上线后补齐」。
                raise PortUnavailable("资产库入库端口未注册，等待可用后重试")
            return
        try:
            record = await pipeline.store(session).load(record_id)
            if record is None:
                return
            request = await build(session, record, stored)
            if request is None:
                return
            result = await get_library_ingest().ingest_generated(session, request)
            await session.commit()
        except Exception:  # noqa: BLE001 - 见 docstring：生成成功不能被入库失败反噬
            logger.exception("生成结果入库失败 kind=%s id=%s", kind, record_id)
            # 入库口只 flush；失败时这里回滚未提交的半截语句，
            # 否则后续同一会话里的查询会撞在「事务已被中止」上。
            with contextlib.suppress(Exception):
                await session.rollback()
            if raise_on_error:
                raise
            return
        logger.info(
            "生成结果已入草稿箱 kind=%s id=%s asset=%s created=%s",
            kind,
            record_id,
            result.asset_id,
            result.created,
        )
        if isinstance(pipeline, AssetLinkable):
            try:
                if await pipeline.attach_asset(session, record_id, result.asset_id):
                    await session.commit()
            except Exception:  # noqa: BLE001 - 入库已成功，指针写回失败只能留痕
                # 静默吞掉的后果：业务行缺 asset_id，派生任务下次派生时无法原地
                # 替换，资产库悄悄多一份，而日志里一句都没有。
                logger.exception(
                    "资产指针写回失败（入库已成功）kind=%s id=%s asset=%s",
                    kind,
                    record_id,
                    result.asset_id,
                )
                with contextlib.suppress(Exception):
                    await session.rollback()
        await self._attach_cover(
            pipeline=pipeline, session=session, record_id=record_id, asset_id=result.asset_id
        )

    async def _attach_cover(
        self,
        *,
        pipeline: GenerationPipeline,
        session: AsyncSession,
        record_id: str,
        asset_id: str,
    ) -> None:
        """把库里抽好的封面写回业务记录（可选钩子 `pipeline.attach_cover`）。

        供应商多半**不返回视频首帧**（Agnes 只给 mp4 直链），而任务中心 / 分享 /
        导出都靠 `cover_url` 渲染卡片。以前这里没人补，卡片就一直显示创建时那张
        占位图 —— 用户看到的是「生成结果没出来」，其实成片早就在库里了。
        抽帧发生在入库那一步（`library` 的预览派生，ffmpeg 首帧），所以只能入库之后补。

        写回的是**对象 key**（不是地址）：与 `output_url` 同一套口径，列表接口
        按当前存储驱动现签。任何一步拿不到就安静退出 —— 封面的缺失不该把
        「已经生成成功」改成失败。
        """
        # 协议判定：没实现 `CoverAttachable` 的流水线只是不补封面，不是错误。
        if not isinstance(pipeline, CoverAttachable) or not has_library_lookup():
            return
        try:
            refs = await get_library_lookup().get_many(session, [asset_id])
            cover_key = refs[asset_id].cover_key if asset_id in refs else ""
            if not cover_key:
                return
            if await pipeline.attach_cover(session, record_id, cover_key):
                await session.commit()
        except Exception:  # noqa: BLE001 - 见 docstring：封面缺失不影响生成结果
            logger.exception("封面写回失败 id=%s asset=%s", record_id, asset_id)
            with contextlib.suppress(Exception):
                await session.rollback()

    async def _public_urls(
        self, output_url: str | None, cover_url: str | None
    ) -> tuple[str, str]:
        try:
            urls = await artifact_urls([output_url, cover_url])
            return urls[0], urls[1]
        except Exception:  # noqa: BLE001 - 地址算不出来也要把「成功」发出去
            logger.exception("产物地址转换失败，事件改用原始值")
            return output_url or "", cover_url or ""

    async def _settle_succeeded(
        self,
        *,
        store: GenerationStore,
        session: AsyncSession,
        kind: str,
        record_id: str,
        owner_id: str,
        model: str,
        output_url: str | None,
        cover_url: str | None,
        progress: int,
    ) -> bool:
        """成功终态与事件同事务：成功事实 + 收尾工作项都不会丢。"""
        public_output, public_cover = await self._public_urls(output_url, cover_url)
        if not await store.mark_succeeded(
            record_id,
            output_url=output_url,
            cover_url=cover_url,
            progress=progress,
        ):
            logger.info("记录已终态，跳过成功结算 kind=%s id=%s", kind, record_id)
            return False
        await record_event(
            session,
            EVT_GENERATION_SUCCEEDED,
            kind=kind,
            record_id=record_id,
            owner_id=owner_id,
            model=model,
            output_url=public_output,
            cover_url=public_cover,
        )
        # 归档/封面是另一件事：即使订阅方或进程在 commit 后崩溃，outbox 也会重放。
        await record_event(
            session, EVT_GENERATION_FINALIZE, kind=kind, record_id=record_id
        )
        SETTLED.inc(kind=kind, outcome="succeeded")
        return True

    @staticmethod
    def _failure_message(record: GenerationRecord, result: GenerationProgress) -> str:
        """失败文案：同步形态不能引导「重新提交」。

        同步供应商的 `poll()` 只会说「不支持轮询；请重新提交」——而那条记录
        **可能已经付费完成**，照着做就是第二笔账单。这里换成「结果未知，
        请到供应商后台核对」。

        `submit_mode` 是提交时落库的形态快照（"sync" / "async"）；
        迁移前的老记录是 None，那时保持原文案（认不出来就不改）。
        """
        message = (result.error or "生成失败")[:_MAX_ERROR_LEN]
        if record.submit_mode == "sync" and (
            "请重新提交" in message or "不支持轮询" in message
        ):
            return (
                "同步供应商的结果未能确认（可能已付费完成）："
                "请到供应商后台核对，不要直接重新提交（会产生第二笔账单）"
            )[:_MAX_ERROR_LEN]
        return message

    async def _settle_failed(
        self,
        *,
        store: GenerationStore,
        session: AsyncSession,
        kind: str,
        record_id: str,
        owner_id: str,
        message: str,
    ) -> bool:
        """失败终态与失败事件同事务。"""
        if not await store.mark_failed(record_id, message):
            logger.info("记录已终态，跳过失败收尾 kind=%s id=%s", kind, record_id)
            return False
        await record_event(
            session,
            EVT_GENERATION_FAILED,
            kind=kind,
            record_id=record_id,
            owner_id=owner_id,
            error=message,
        )
        SETTLED.inc(kind=kind, outcome="failed")
        return True

    async def _settle_cancelled(
        self,
        *,
        store: GenerationStore,
        session: AsyncSession,
        kind: str,
        record_id: str,
        owner_id: str,
        message: str,
    ) -> bool:
        """取消终态与事件同事务。

        存储没有实现可选协议时按失败收尾：宁可让用户看到「生成失败」，
        也不要把一条其实没有取消能力的记录标成 cancelled。
        """
        if not isinstance(store, CancelSettleable):
            logger.warning(
                "存储不支持取消终态，按失败收尾 kind=%s id=%s", kind, record_id
            )
            return await self._settle_failed(
                store=store,
                session=session,
                kind=kind,
                record_id=record_id,
                owner_id=owner_id,
                message=message,
            )
        settler = cast(CancelSettleable, store)
        if not await settler.mark_cancelled(record_id, message):
            logger.info("记录已终态，跳过取消收尾 kind=%s id=%s", kind, record_id)
            return False
        await record_event(
            session,
            EVT_GENERATION_CANCELLED,
            kind=kind,
            record_id=record_id,
            owner_id=owner_id,
            error=message,
        )
        SETTLED.inc(kind=kind, outcome="cancelled")
        return True

    async def finalize(self, kind: str, record_id: str) -> None:
        """成功后的可重放收尾（outbox `generation.finalize` 的消费者）。"""
        async with get_session_factory()() as session:
            record = await get_pipeline(kind).store(session).load(record_id)
            if record is None or not record.terminal or not record.output_url:
                logger.info("跳过收尾 kind=%s id=%s（记录不存在/非终态/无产物）", kind, record_id)
                return
            await self._archive(
                kind, session, record_id, record.output_url, raise_on_error=True
            )

    @staticmethod
    def _persisted_cover(
        result: GenerationProgress, stored: str | None
    ) -> str | None:
        """封面和产物是同一张图时，封面也跟着换成落盘地址。

        图片类能力的 `cover_url` 往往就是 `output_url`（供应商返回同一个签名地址），
        `persist_output` 只搬了产物——不跟着换，前端拿 `coverUrl` 渲染的卡片会在
        签名过期后裂图，而 `outputUrl` 明明是好的。两者不同（视频封面单独一张）时不碰，
        因为那张图没有落盘，换过去等于指向一个不存在的地址。
        """
        cover = result.cover_url
        if cover and result.output_url and stored and cover == result.output_url:
            return stored
        return cover

    # ------------------------------------------------------------------ 计费
    async def _record_billing(
        self,
        *,
        kind: str,
        record: GenerationRecord,
        provider_name: str,
        sample: BillingSample | None,
        task_state: str | None,
    ) -> None:
        """把驱动解析到的消耗落成一条事件。没接计费端口 / 没有样本就直接返回。

        计费是**旁路**：端口未注册、写库失败都只留日志，绝不能改变任务结局
        ——「图已经出了、事后再报失败」比账单少一条糟得多。

        `task_state` 必须是**样本发生那一刻**的供应商状态，不是落库后的业务状态：
        模板预估只认 `succeeded`，整条链路写成 `running` 会让模板均价永远「样本不足」。
        金额只透传，这里不做任何算术（净额由 `infra.billing` 在读时聚合）。
        """
        port = billing()
        if port is None or sample is None:
            return
        params = record.params or {}
        template_key = _clip_snapshot(
            record.template_key,
            _EVENT_TEMPLATE_KEY_MAX,
            "template_key",
            kind=kind,
            task_id=record.id,
        )
        template_version = _clip_snapshot(
            record.template_version,
            _EVENT_TEMPLATE_VERSION_MAX,
            "template_version",
            kind=kind,
            task_id=record.id,
        )
        template_name = _clip_snapshot(
            record.template_name,
            _EVENT_TEMPLATE_NAME_MAX,
            "template_name",
            kind=kind,
            task_id=record.id,
        )
        # 这三列同样来自记录/驱动，长度不受我们控制（`billingMode` 直接来自请求体）。
        # 原样透传时一个超长标签会让 PG 拒收整条事件 —— 见 `_EVENT_MODEL_MAX`。
        model = _clip_snapshot(
            record.model or None, _EVENT_MODEL_MAX, "model", kind=kind, task_id=record.id
        )
        provider_label = _clip_snapshot(
            provider_name or None,
            _EVENT_PROVIDER_MAX,
            "provider",
            kind=kind,
            task_id=record.id,
        )
        billing_mode = _clip_snapshot(
            str(params.get("billingMode") or "") or None,
            _EVENT_BILLING_MODE_MAX,
            "billing_mode",
            kind=kind,
            task_id=record.id,
        )
        try:
            await port.record_sample(
                source=kind if kind in ("video", "image") else "driver",
                task_id=record.id,
                owner_id=record.owner_id,
                provider=provider_label or "",
                model=model,
                template_key=template_key,
                template_version=template_version,
                template_name=template_name,
                billing_mode=billing_mode,
                task_state=task_state,
                sample=sample,
            )
        except Exception:  # noqa: BLE001 - 计费失败绝不能影响任务状态
            logger.warning("计费事件写入失败 kind=%s id=%s", kind, record.id, exc_info=True)

    async def _settle_billing(
        self,
        *,
        kind: str,
        record: GenerationRecord,
        provider: Any,
        task_state: str | None,
    ) -> None:
        """终态补拉一次真实结算值（驱动没实现这个能力就跳过）。

        **「至多一次」是按「观察到的终态跃迁」算，不是按任务**：进程若在终态落库
        之前崩过，下一跳会再观察到同一个终态、再调一次驱动。那是**重复问一次上游**，
        不是重复扣费 —— 事件存储按幂等键合成（同值忽略、异值追加修正），账本仍然对。

        这里不对账、不重试，补拉失败只留日志。补拉拿到的样本走与轮询完全相同的
        落库路径，幂等键的重放保护由 store 负责。

        没有计费端口时连上游都不问：样本拿回来也没人收，白花一次调用配额 ——
        与 `_record_billing` 的「静默跳过」同一条规则。
        """
        if billing() is None:
            return
        if not isinstance(provider, SettledBillingCapable):
            return
        external_ref = record.external_id or ""
        try:
            sample = await provider.fetch_settled_billing(
                task_id=record.id, external_ref=external_ref
            )
        except Exception:  # noqa: BLE001 - 终态已定，补齐账单不该反噬任务
            logger.warning("结算补拉失败 kind=%s id=%s", kind, record.id, exc_info=True)
            return
        await self._record_billing(
            kind=kind,
            record=record,
            provider_name=getattr(provider, "name", ""),
            sample=sample,
            task_state=task_state,
        )

    async def _settle(
        self,
        *,
        store: GenerationStore,
        session: AsyncSession,
        kind: str,
        record_id: str,
        owner_id: str,
        model: str,
        result: GenerationProgress,
        external_id: str | None = None,
    ) -> None:
        """同步供应商直接给终态：落结果 + 发事件，不排轮询。

        与 `handle_poll` 的收尾逻辑必须保持一致 —— 两条路径写出的事件字段
        和错误文案要是不同的，前端会出现「同一件事两种说法」。
        """
        # 终态保护（R11-02 现象 C）：并发下可能已经有另一个 worker 把这条记录
        # 判成 failed（典型是巡检误伤在途任务）。此时再落 succeeded 会让用户
        # 先收到失败、再收到成功，状态与事件来回跳。这里以库里的终态为准，
        # 让用户走显式重试，而不是让一条记录自称成功又自称失败。
        # 用独立会话读：当前 session 的 identity map 可能还缓存着本次进程写入的
        # `running`，看不到另一个 worker 已经提交的 `failed`。
        async with get_session_factory()() as check_session:
            current = await get_pipeline(kind).store(check_session).load(record_id)
        if current is None or current.terminal:
            logger.warning(
                "记录已终态或不存在，跳过结算 kind=%s id=%s status=%s",
                kind,
                record_id,
                None if current is None else current.status,
            )
            return
        if result.state == GenerationState.SUCCEEDED:
            # 供应商给的 URL 多半会过期（签名地址），能不能落盘由 pipeline 自己决定。
            # 落盘失败不改变「生成成功」这个事实，只退回原 URL 并留一条警告。
            try:
                output_url = await self._persist(
                    kind,
                    record_id,
                    result.output_url,
                    # 同步路径也必须带这个标志：临时 CDN 直链落盘失败时不能
                    # 「退回原链接并标成功」，否则几小时后就是 404 的「已完成」。
                    persist_required=result.persist_required,
                    external_id=external_id,
                )
            except OutputNotPersisted as exc:
                # 与轮询路径同口径：没有可用直链兜底时判失败，绝不标成功。
                message = str(exc)[:_MAX_ERROR_LEN]
                logger.error(
                    "产物未落库，判失败 kind=%s id=%s", kind, record_id
                )
                if await self._settle_failed(
                    store=store,
                    session=session,
                    kind=kind,
                    record_id=record_id,
                    owner_id=owner_id,
                    message=message,
                ):
                    await session.commit()
                return
            cover_url = self._persisted_cover(result, output_url)
            if not await self._settle_succeeded(
                store=store,
                session=session,
                kind=kind,
                record_id=record_id,
                owner_id=owner_id,
                model=model,
                output_url=output_url,
                cover_url=cover_url,
                progress=result.progress or 100,
            ):
                return
            await session.commit()
            return

        if result.state == GenerationState.CANCELLED:
            message = (result.error or "上游已取消该任务")[:_MAX_ERROR_LEN]
            if not await self._settle_cancelled(
                store=store,
                session=session,
                kind=kind,
                record_id=record_id,
                owner_id=owner_id,
                message=message,
            ):
                return
            await session.commit()
            return

        message = (result.error or "生成失败")[:_MAX_ERROR_LEN]
        if not await self._settle_failed(
            store=store,
            session=session,
            kind=kind,
            record_id=record_id,
            owner_id=owner_id,
            message=message,
        ):
            return
        await session.commit()

    @staticmethod
    def _elapsed_seconds(record: GenerationRecord, now: datetime) -> float:
        """本轮已耗时（墙钟）。未指定起点的业务沿用创建时间。

        `now` 由调用方从**数据库时钟**取（`db/clock.py`）——判定必须与本轮起点
        同源：起点是某一台机器写的，若判定用的是另一台机器的本机时钟，两者
        的偏差会随时长累积，在飞的已付费任务会被提前判死。
        """
        started = record.timeout_started_at or record.created_at
        if started is None:
            return 0.0
        if started.tzinfo is None:  # sqlite 读回来是 naive，按 UTC 解释
            started = started.replace(tzinfo=UTC)
        return (now - started).total_seconds()

    @classmethod
    def _timed_out(cls, record: GenerationRecord, now: datetime) -> bool:
        """按本轮执行起点判定墙钟超时；未指定起点的业务沿用创建时间。

        `generation_timeout_sec` 之前没有任何代码读取：真实预算等于
        `max_polls × poll_interval`（默认 150×2 = 300 秒），与配置里写的
        1800 秒差了 6 倍 —— 一个 5 分钟的视频会在第 5 分钟被判「生成超时」。
        """
        if record.timeout_started_at is None and record.created_at is None:
            # store 忘了映射时间字段：只能靠 max_polls 兜底，但必须留下可查的
            # 证据（同一记录只吼一次，避免每次轮询刷屏）。
            if record.id not in _BUDGET_MISSING_WARNED:
                if len(_BUDGET_MISSING_WARNED) > 512:
                    _BUDGET_MISSING_WARNED.clear()
                _BUDGET_MISSING_WARNED.add(record.id)
                logger.warning(
                    "生成记录缺少时间字段，墙钟预算失效，仅靠 max_polls kind=%s id=%s",
                    record.kind,
                    record.id,
                )
            return False
        return cls._elapsed_seconds(record, now) > settings.generation_timeout_sec

    @classmethod
    def _timeout_message(
        cls,
        record: GenerationRecord,
        polls: int,
        *,
        reason: str,
        now: datetime,
        limit: int | None = None,
    ) -> str:
        """超时文案必须带判据。

        「生成超时，请重试」这一句同时覆盖「墙钟到」与「次数到」，而两者的处置
        完全不同：前者是上游太慢（该等 / 该换队列），后者是本地轮询节奏失控
        （2026-11-19 的 900 次预算在 5.7 分钟内烧完就属于后者）。不带数字时，
        排障只能靠 `/metrics` 反推 —— 那次花了半小时才确认是次数先到，不是墙钟。

        `limit` 是次数上限（已按这条链路的节奏折算）。写出来有两个用处：一是
        让人一眼看出「到了上限」而不是「才 180 次就超时了，是不是漏判」；二是
        折算后的上限本身就是排障信息 —— 它直接反映这条链路的真实节奏。
        """
        counted = f"{polls}/{limit} 次" if limit is not None else f"{polls} 次"
        return (
            f"生成超时，请重试（{reason}判据；已轮询 {counted}、"
            f"耗时 {cls._format_elapsed(cls._elapsed_seconds(record, now))}、"
            f"最后进度 {record.progress}%）"
        )[:_MAX_ERROR_LEN]

    @staticmethod
    def _format_elapsed(seconds: float) -> str:
        """耗时文案：不足 1 小时按分钟（沿用旧文案），满 1 小时起按小时写。

        2026-12-30 起墙钟预算是 1 小时，超时文案要能一眼看出「超过了一个小时」
        才到点，而不是继续报「耗时 60 分钟」这种看着像 30 分钟预算的数字。
        """
        if seconds >= 3600:
            hours, remainder = divmod(int(seconds), 3600)
            minutes = remainder // 60
            return f"{hours} 小时 {minutes} 分钟" if minutes else f"{hours} 小时"
        return f"{seconds / 60:.0f} 分钟"

    @staticmethod
    def _poll_job_timeout() -> float:
        """轮询这一跳的硬超时 = 查供应商 + 落盘 + 收尾。

        三段各有自己的预算，硬超时必须容得下它们之和。写成常数（原来是 60 秒）
        会让最后两段永远跑不完 —— 落盘被砍时 `_persist` 抛 `CancelledError`，
        `wait_for` 把它当超时，poll job 直接进死信，任务停在 running 没有任何人接手。
        """
        return (
            _POLL_QUERY_BUDGET_SEC
            + float(settings.generation_persist_timeout_sec)
            + _POLL_FINISH_MARGIN_SEC
        )

    async def _schedule_poll(
        self,
        kind: str,
        record_id: str,
        *,
        polls: int,
        delay: float,
        external_id: str | None = None,
    ) -> None:
        """排一条轮询作业。

        **载荷里带上这一轮的任务号**（`external_id`）：用户点重试后任务号会换，
        而队列的幂等键只认 `poll:<kind>:<record_id>` —— 新一轮的 poll 在旧一轮
        还在队列里时会撞上同键，载荷被丢弃（队列不覆盖在途行的载荷，那是对
        带租约行的丢失更新）。带上任务号，执行时就能认出「这一跳属于旧轮次」，
        并补排一条新一轮的（走「续接」机制写进父行，ack 时原地转 pending）。
        """
        if external_id is None:
            external_id = await self._external_id_of(kind, record_id)
        job = Job(
            name=JOB_POLL,
            payload={
                "kind": kind,
                "record_id": record_id,
                "polls": polls,
                "external_id": external_id or "",
            },
            # 幂等：同一记录在队列中最多一个待执行的轮询
            idempotency_key=f"poll:{kind}:{record_id}",
            max_attempts=1,
            timeout_sec=self._poll_job_timeout(),
        )
        try:
            await self._queue.enqueue(job, delay=delay)
        except Exception:  # noqa: BLE001
            # 入队失败 = 链路断在这里，任务没有任何后续跳。先重试一次，
            # 仍失败就把任务显式置为失败，绝不让它静默停在 running。
            logger.exception("轮询入队失败，重试一次 kind=%s id=%s", kind, record_id)
            try:
                await self._queue.enqueue(job, delay=0)
            except Exception:  # noqa: BLE001
                logger.exception("轮询入队再次失败，标记任务失败 kind=%s id=%s", kind, record_id)
                await self._fail_orphan(kind, record_id, "轮询调度失败，请重试")

    async def _external_id_of(self, kind: str, record_id: str) -> str:
        """读一次记录的任务号（只用于补齐 poll 载荷；读不到就留空）。

        轮询热路径不查库：调用方拿得到记录时直接把 `external_id` 传进来。
        """
        try:
            async with get_session_factory()() as session:
                record = await get_pipeline(kind).store(session).load(record_id)
        except Exception:  # noqa: BLE001 - 读不到就让载荷留空，不该挡住排队列
            return ""
        return (record.external_id or "") if record is not None else ""

    async def _fail_orphan(self, kind: str, record_id: str, message: str) -> None:
        """链路已断时的兜底：无供应商任务号的才判失败；已受理的留给巡检续接。"""
        try:
            async with get_session_factory()() as session:
                store = get_pipeline(kind).store(session)
                record = await store.load(record_id)
                if record is None or record.terminal:
                    return
                if record.submitted:
                    # 上游可能已经在跑、甚至已计费。判失败会诱导用户「请重试」，
                    # 而重试就是第二份账单。正确处置是保留 running，等
                    # `_resume_accepted` 按 `updated_at` 把轮询链接回来。
                    logger.error(
                        "轮询链路断开但任务已有供应商任务号，保留 running 等巡检续接 "
                        "kind=%s id=%s ext=%s reason=%s",
                        kind,
                        record_id,
                        record.external_id,
                        message,
                    )
                    return
                if not await self._settle_failed(
                    store=store,
                    session=session,
                    kind=kind,
                    record_id=record_id,
                    owner_id=record.owner_id,
                    message=message,
                ):
                    return
                await session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("兜底标记失败也失败（只能等重启恢复）kind=%s id=%s", kind, record_id)

    async def _fail(
        self,
        *,
        store: GenerationStore,
        session: AsyncSession,
        kind: str,
        record_id: str,
        owner_id: str,
        message: str,
    ) -> None:
        """统一的「确定失败」收尾：落库 → 提交 → 发事件。

        三个失败分支（准备失败 / 结果未知 / 确定未送达）文案不同但动作相同。
        各写一遍的后果已经有先例：旧的任务链恢复器在「结果未知」分支漏发过事件（R4-10）。
        """
        if not await self._settle_failed(
            store=store,
            session=session,
            kind=kind,
            record_id=record_id,
            owner_id=owner_id,
            message=message,
        ):
            # 记录已被取消：不要再发失败事件，否则用户收到的是「已取消」+「失败」
            return
        await session.commit()

    @staticmethod
    def _retryable(exc: Exception, job: Job) -> bool:
        """只有「可能自愈」的失败才占用重试次数。

        `BadRequest`（未知模型、参数非法）这类永久错误重试三次，结果是
        多等 2s+4s、并且在最后一次覆盖掉真正的错误信息。
        """
        if job.attempts + 1 >= job.max_attempts:
            return False
        if isinstance(exc, AppError):
            return exc.retryable
        return True

    async def _extend_deadline(
        self,
        store: DeadlineExtendable,
        record: GenerationRecord,
        kind: str,
        record_id: str,
        *,
        now: datetime | None = None,
    ) -> bool:
        """上游还在排队：把墙钟起点挪到现在，但不超过硬上限。

        上限按**建单时间**算，不是按挪过的起点算——否则一路顺延下去，
        一个永远排不上的任务会既不失败也不出片，把列表和队列一起占死。
        `now` 由调用方传数据库时钟（与 `_timed_out` / `started_at` 同源，审查 P3-7）；
        不传只用于离线单测。
        """
        created = record.created_at
        if created is not None:
            if created.tzinfo is None:  # sqlite 读回来是 naive，按 UTC 解释
                created = created.replace(tzinfo=UTC)
            current = now if now is not None else datetime.now(tz=UTC)
            elapsed = (current - created).total_seconds()
            if elapsed > settings.generation_max_wall_clock_sec:
                logger.warning(
                    "排队已超过硬上限 %d 秒，不再顺延 kind=%s id=%s",
                    settings.generation_max_wall_clock_sec,
                    kind,
                    record_id,
                )
                return False
        if await store.extend_deadline(record_id):
            logger.info("上游仍在排队，顺延墙钟预算 kind=%s id=%s", kind, record_id)
            return True
        return False

    @staticmethod
    def _pacing(
        pipeline: GenerationPipeline | None,
        provider: ModelProvider | None = None,
    ) -> float:
        """这条链路两次轮询之间等多久。**取所有声明里最慢的那个**。

        三处可能声明：

        - 全局 `GENERATION_POLL_INTERVAL_SEC`（兜底，2 秒）
        - 业务链路（`generation.pipeline.PollPacingDeclared`）
        - 供应商驱动（`infra.ai.base.PollPacing`）

        ## 为什么取最慢

        间隔小 = 请求频繁 = 上游限流（Agnes 2 秒一问就被 429「查询过于频繁」
        挡回来）。宁可慢，也不要让任何一方把节奏调快 —— 上游的承受力是瓶颈，
        业务与驱动都无权替它决定。

        ## 为什么业务链路也要能声明

        驱动是**供应商级**的（一家供应商的所有业务共享一个节奏），而「这条链路
        慢」是业务事实（替换链的上游本来就慢）。没有业务声明点，就得为了一个
        业务去改驱动 —— 代价是那家供应商的所有业务一起变慢。

        `provider` 传 `None` 时只取「全局 + 业务声明」：供应商还没解析出来
        （模型已下线）或解析失败时，用得到的是这个口径。
        """
        candidates: list[float] = []
        base = float(settings.generation_poll_interval_sec)
        if base > 0:
            candidates.append(base)
        declared = poll_interval_of(pipeline)
        if declared is not None:
            candidates.append(declared)
        if provider is not None and isinstance(provider, PollPacing):
            value = provider.poll_interval_sec
            # 仍然校验取值：驱动把间隔写成 0 或负数时不能把轮询变成忙等。
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                candidates.append(float(value))
        return max(candidates) if candidates else 1.0

    @classmethod
    def _effective_max_polls(cls, interval: float) -> int:
        """这条链路**实际**能轮询的次数上限（两个上限取小）。

        - 部署级的硬闸：`GENERATION_MAX_POLLS`
        - 墙钟预算按这条链路的节奏能容纳的次数：`TIMEOUT / 间隔`

        ## 为什么要有第二个

        慢供应商（10 秒一跳）下 `MAX_POLLS=900` 永远用不到 —— 墙钟 1800 秒先到。
        日志里写「已轮询 180 次」而配置写着 900，排障只能反推（2026-11-19 那次
        花了半小时才确认是次数先到、不是墙钟）。

        ## 为什么不会改变实际结果

        第二个上限 = 墙钟能容纳的次数，所以它总是**先于**墙钟到达的那个判据；
        把次数上限收紧到它，不会让原本能跑完的任务提前失败 —— 原本能跑完就说明
        没到墙钟，也就没到次数。

        ## 为什么不打折

        系数与 `_timed_out` **同口径**（1.0，不乘 0.8）。墙钟判据用的是满额
        预算，次数折算再打个折就等于给同一份预算两个口径：墙钟 1800 秒能装
        900 次 2 秒的轮询，而打折后次数上限只有 720 → 任务提前 6 分钟被判失败。
        """
        budget = int(settings.generation_timeout_sec / max(interval, 0.001))
        return max(1, min(settings.generation_max_polls, budget))

    @staticmethod
    def _backoff(polls: int, *, base: float | None = None) -> float:
        return min(
            _MAX_BACKOFF_SEC,
            (base or settings.generation_poll_interval_sec) * (2 ** min(polls, 4)),
        )

    @staticmethod
    def _ticket(job: Job) -> tuple[str, str]:
        kind = str(job.payload.get("kind", ""))
        record_id = str(job.payload.get("record_id", ""))
        if not kind or not record_id:
            raise ValueError(f"{job.name} 缺少 kind/record_id: {job.payload}")
        return kind, record_id

    @staticmethod
    async def _emit(name: str, **payload: object) -> None:
        await get_event_bus().publish(name, **payload)


def get_runner(queue: JobQueue | None = None) -> GenerationRunner:
    from infra import get_queue

    return GenerationRunner(queue or get_queue())


__all__ = ["JOB_POLL", "JOB_SUBMIT", "GenerationRunner", "get_runner"]
