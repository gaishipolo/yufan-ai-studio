"""AI 分类 worker：把一条任务里的素材逐条送给视频模型，写回建议。

## 它不做什么

不建任务（发起在 `classification_tasks`）、不写素材（审核应用在 Task 4）。
建议只是**候选**：这条链路上没有任何一处会把模型的结论写进素材的类别/标签。

## 串行与失败隔离

任务里的素材按 `position` 串行处理，每条独立落库（自己的状态、用量、耗时、错误），
所以进度条能逐条前进，进程在中途退出也不会丢掉已经付过费的结果。单条失败只写
这条的 `error`，循环继续下一条——一批里大部分结果仍然可用。

## 重试口径（钱）

- **连接都没建立**（`ConnectError` / `ConnectTimeout`）：请求没送出去、不会计费，
  自动再试一次；
- **其余失败**（读写超时、5xx、429、解析失败…）：**不自动重试**。请求可能已经被
  上游受理并计费，自动再打一次就是重复付费。这类失败由用户显式调用单条重试接口
  （`POST .../suggestions/{id}/retry`）。

## 取消

每取下一条之前重读任务状态；`cancelled` 就收工，不再发出还没开始的素材。已经发出
的那一条会跑完：结论照写（钱已经花了），但**不自动应用**。取消时未开始的建议已被
`cancel_task` 置为 `skipped`，任务与建议的状态因此始终一致。

## 中断与恢复

进程崩在「请求已发出、结论未落库」这个窗口里，那一条会停在 `running`。它**可能已经
计费**，所以启动恢复（`recover_interrupted_classifications`）把它判为失败并写明
「请手动重试」，绝不自动重发；剩下的待处理条目一并判失败、整条任务置 `failed`——
与 `mixcut.render` 的启动恢复同一取舍：宁可留下一条可排查的记录。

启动恢复只在进程启动时跑一次。任务卡在 `running` 还有两种「进程没死」的形状：
队列驱动重启丢掉了 job（`queued` 永远没人取）、job 超时被队列取消但 handler 的
收尾没写完。这两种只有**周期巡检**（`sweep_stale_classifications`）能收口：按
「job 超时阈值 + 最后更新时间」判死，与在途执行者靠同一组时间口径错开。

## 一次编码

原片只 `storage.get()` 一次，交给 `LlmVideoPart` 的是**原始字节**；base64 只在供应商
适配层发生（`openai_compatible.wire_message`）。本条结论落库时不会再次读盘，第二次
尝试（连接级自动重试 / 手动重试）复用同一份 Python bytes，不重复读文件。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, cast

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.exceptions import AppError
from core.logging import get_logger
from core.ports.library_lookup import LibraryAssetRef, get_library_lookup
from core.scheduler import periodic
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from infra.llm import LlmRequest, LlmResponse
from infra.llm import complete as llm_complete
from infra.queue.base import Job
from modules.mixcut.classification import (
    MAX_VIDEO_BYTES,
    ClassificationParseError,
    ClassificationTaxonomy,
    build_classification_messages,
    check_video_limits,
    load_taxonomy,
    material_duration_sec,
    parse_classification_answer,
    require_video_asset,
    video_media_type,
)
from modules.mixcut.classification_config import (
    CLASSIFY_BATCH_SIZE,
    DEFAULT_BUDGET_SEC,
    DEFAULT_USER_PROMPT_TEMPLATE,
    check_extra_params,
    classify_job_timeout_sec,
    classify_task_timeout_sec,
    require_video_model,
    validate_user_prompt_template,
)
from modules.mixcut.classification_tasks import (
    audit_suggestion_finish,
    refresh_task_counts,
)
from modules.mixcut.errors import MixcutClassifyRejected
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
)
from modules.mixcut.status import (
    CLASSIFY_SUGGESTION_ACTIVE_STATUSES,
    CLASSIFY_TASK_ACTIVE_STATUSES,
    ClassifySuggestionStatus,
    ClassifyTaskStatus,
)
from workers import register_handler

logger = get_logger(__name__)

#: `mixcut_classification_suggestions.error` / `.reason` 的列宽（String(300)）。
_TEXT_MAX = 300

#: 连接级异常：请求根本没送出去。只有这一类允许自动再试一次。
_CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)

#: 任务还可以继续推进的状态（字符串形式，直接与库里的列值比对）。
_ACTIVE_TASK_STATUSES = frozenset(
    str(status) for status in CLASSIFY_TASK_ACTIVE_STATUSES
)

#: 建议还被某个执行者占着的两种状态：`pending`（还没认领）/ `running`（已认领）。
_ACTIVE_SUGGESTION_STATUSES = frozenset(
    str(status) for status in CLASSIFY_SUGGESTION_ACTIVE_STATUSES
)

#: 逐条审计要的事实列。**只取事实列**：`reason` / `raw_response` 是模型正文，
#: 不进审计；`status` / `error` 由调用方按这次 UPDATE 写入的值给出。
_SUGGESTION_FACT_COLUMNS = (
    MixcutClassificationSuggestion.id,
    MixcutClassificationSuggestion.task_id,
    MixcutClassificationSuggestion.asset_id,
    MixcutClassificationSuggestion.library_asset_id,
    MixcutClassificationSuggestion.prompt_tokens,
    MixcutClassificationSuggestion.completion_tokens,
    MixcutClassificationSuggestion.total_tokens,
    MixcutClassificationSuggestion.elapsed_ms,
)


class _TaskAborted(RuntimeError):
    """整批无法继续。文案直接进任务的 `error` 与剩余建议的 `error`。"""


@dataclass(frozen=True, slots=True)
class _Snapshot:
    """发起时冻结的执行参数（不是当前配置页的生效值）。"""

    model: str
    system_prompt: str
    user_prompt_template: str
    temperature: float
    max_tokens: int
    timeout_sec: float
    budget_sec: float
    extra_params: dict[str, Any]
    #: 备用模型（可选）：主模型这一轮调用或解析失败后再试一次
    fallback_model: str = ""

    @property
    def params(self) -> dict[str, Any]:
        return {
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            **self.extra_params,
        }


@dataclass(slots=True)
class _UsageTotals:
    """一条素材为完成分类实际花掉的全部 token（主模型 + 备用模型各次尝试相加）。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, usage: Any) -> None:
        self.prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
        self.completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
        self.total_tokens += int(getattr(usage, "total_tokens", 0) or 0)


@dataclass(frozen=True, slots=True)
class _Prepared:
    """一条素材通过执行前校验后，真正要发给模型的材料。"""

    ref: LibraryAssetRef
    duration_sec: float
    video: bytes


def _number(raw: Any, default: float, *, allow_zero: bool = False) -> float:
    """把快照里的数值收敛成可执行值；非数值/非正数回落到默认。

    `allow_zero` 给 temperature 用：0 是合法的「贪心」采样温度，不能被当成
    「没填」悄悄替换成默认的 0.2（那会让任务实际发出的参数与快照不一致）。
    """
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if value > 0:
        return value
    return value if allow_zero and value == 0 else default


def _row_fact(row: Any, *, status: str, error: str) -> dict[str, Any]:
    """把一条建议行拍平成审计参数：素材、状态、错误/跳过原因与累计用量。

    只取事实列，不碰 `reason` / `raw_response`（正文不进审计）。调用方要在
    commit 之前拍平：审计写入发生在提交之后，那时对象可能已过期。
    """
    return {
        "task_id": str(row.task_id),
        "suggestion_id": str(row.id),
        "asset_id": str(row.asset_id),
        "library_asset_id": str(row.library_asset_id),
        "status": status,
        "error": error,
        "prompt_tokens": int(getattr(row, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(row, "completion_tokens", 0) or 0),
        "total_tokens": int(getattr(row, "total_tokens", 0) or 0),
        "elapsed_ms": int(getattr(row, "elapsed_ms", 0) or 0),
    }


def _suggestion_fact(row: MixcutClassificationSuggestion) -> dict[str, Any]:
    return _row_fact(row, status=str(row.status), error=str(row.error or ""))


def _read_snapshot(task: MixcutClassificationTask) -> _Snapshot:
    """读发起时冻结的设置快照，并在发请求之前再验一次模型能力。

    快照是历史事实（配置页后来改了也不影响这次运行），但模型**能不能收视频**是
    执行时的事实：能力被取消 / 模型下线之后，这一批十条都会以同一种方式失败，
    不如在第一批请求之前就整批判失败，让用户改完配置后逐条重试。
    """
    raw = task.settings or {}
    model = str(raw.get("model") or "").strip()
    if not model:
        raise _TaskAborted("任务的模型快照为空，无法执行；请重新发起分类")
    try:
        model = require_video_model(model, purpose="素材分类任务")
    except ValueError as exc:
        raise _TaskAborted(str(exc)) from exc
    raw_fallback = raw.get("fallback_model")
    fallback_model = raw_fallback.strip() if isinstance(raw_fallback, str) else ""
    if fallback_model:
        try:
            fallback_model = require_video_model(
                fallback_model, purpose="素材分类备用模型"
            )
        except ValueError as exc:
            logger.warning(
                "分类备用模型不可用，已忽略 task=%s：%s", task.id, str(exc)[:200]
            )
            fallback_model = ""
        if fallback_model == model:
            fallback_model = ""
    extra = raw.get("extra_params")
    extra_params = dict(extra) if isinstance(extra, dict) else {}
    try:
        check_extra_params(extra_params)
    except ValueError as exc:
        raise _TaskAborted(str(exc)) from exc
    raw_template = raw.get("user_prompt_template")
    template = (
        raw_template
        if isinstance(raw_template, str) and raw_template.strip()
        else DEFAULT_USER_PROMPT_TEMPLATE
    )
    try:
        validate_user_prompt_template(template)
    except ValueError as exc:
        raise _TaskAborted(str(exc)) from exc
    return _Snapshot(
        model=model,
        system_prompt=str(raw.get("system_prompt") or ""),
        user_prompt_template=template,
        temperature=_number(raw.get("temperature"), 0.2, allow_zero=True),
        max_tokens=int(_number(raw.get("max_tokens"), 1024)),
        timeout_sec=_number(raw.get("timeout_sec"), 120.0),
        budget_sec=_number(raw.get("budget_sec"), 180.0),
        extra_params=extra_params,
        fallback_model=fallback_model,
    )


# --------------------------------------------------------------------------- #
# handler
# --------------------------------------------------------------------------- #
# 装饰器参数写成字面量：`tests/test_assembly.py` 用 AST 比对「注册的名字是否在
# `ModuleSpec.jobs` 里声明过」，它只认常量字符串；写成变量会让那条守卫静默跳过。
# 与 `classification_config.CLASSIFY_JOB_NAME` 的一致性由用例钉住。
@register_handler("mixcut.classify")
async def classify_task(job: Job) -> None:
    """`mixcut.classify`：整批（`taskId` + 可选 `batchIndex`）或单条重试。

    一次选择最多 50 条，发起方按 `CLASSIFY_BATCH_SIZE` 拆成多个 job；每个 job 的
    payload 带 `batchIndex`，只处理自己的 `position` 区间。**没有 `batchIndex`
    的旧 job 走 legacy 全任务逻辑**：部署窗口里队列可能还躺着升级前投递的任务。
    """
    task_id = str(job.payload.get("taskId") or "")
    suggestion_id = str(job.payload.get("suggestionId") or "")
    if not task_id:
        return
    batch_index: int | None = None
    raw_batch_index = job.payload.get("batchIndex")
    if raw_batch_index is not None:
        try:
            batch_index = max(0, int(raw_batch_index))
        except (TypeError, ValueError):
            # 坏 payload（手改队列/旧版本序列化）：退回 legacy，而不是抛异常。
            logger.warning("分类 job 的 batchIndex 不可解析，按 legacy 处理: %r", raw_batch_index)
    async with get_session_factory()() as session:
        if suggestion_id:
            await _run_single(session, task_id, suggestion_id)
        else:
            await _run_task(session, task_id, batch_index=batch_index)


def _batch_range(total_count: int, batch_index: int | None) -> tuple[int | None, int | None]:
    """本 job 负责的 position 半开区间 `[start, end)`；None 表示 legacy 全任务。"""
    if batch_index is None:
        return None, None
    start = max(0, int(batch_index)) * CLASSIFY_BATCH_SIZE
    return start, min(start + CLASSIFY_BATCH_SIZE, int(total_count))


# --------------------------------------------------------------------------- #
# 整批
# --------------------------------------------------------------------------- #
async def _run_task(
    session: AsyncSession, task_id: str, *, batch_index: int | None = None
) -> None:
    task = await _claim_task(session, task_id)
    if task is None:
        # 已取消 / 已结束 / 重复投递：重读状态是幂等的全部意义，什么都不做。
        return
    position_start, position_end = _batch_range(task.total_count, batch_index)

    model = str(task.model or "")
    # rollback 会让身份映射里的 `task` 全部过期，收尾统一用提交前拍下的纯值。
    actor_id = task.created_by
    await audit(
        "mixcut.classification.task.start",
        actor_id=actor_id,
        target_type="mixcut_classification_task",
        target_id=task.id,
        detail={
            "model": model,
            "prompt_version": task.prompt_version,
            "total_count": task.total_count,
        },
    )

    try:
        snapshot = _read_snapshot(task)
        # 上一次进程停在「请求已发出、结论未落库」的条目：可能已计费，不自动重发。
        # 只处理真正陈旧的（超过单条 job 超时），还在另一个执行者手里的在途条目不碰。
        stale_before = utcnow() - timedelta(
            seconds=classify_job_timeout_sec(snapshot.budget_sec, 1)
        )
        await _fail_stale_running(
            session, task.id, stale_before=stale_before, actor_id=actor_id
        )
        taxonomy = await load_taxonomy(session)
        await session.commit()
        await _run_pending(
            session,
            task,
            snapshot,
            taxonomy,
            position_start=position_start,
            position_end=position_end,
        )
    except _TaskAborted as exc:
        message = str(exc)[:_TEXT_MAX]
        logger.warning("分类任务无法继续 task=%s：%s", task_id, message)
        await session.rollback()
        # rollback 会让身份映射里的 `task` 全部过期，再读 `task.id` 就是一次隐式
        # 同步 IO（异步会话里直接炸 MissingGreenlet）。收尾一律用入参里的 id。
        await _fail_remaining(session, task_id, message, actor_id=actor_id)
        await _finalize(
            session, task_id, desired_status=str(ClassifyTaskStatus.FAILED), error=message
        )
        return
    except Exception:  # noqa: BLE001 - 兜底：任务不能停在 running
        logger.exception("分类任务执行异常 task=%s batch=%s", task_id, batch_index)
        message = "分类任务执行异常中断，请稍后重试"
        await session.rollback()
        if batch_index is None:
            # legacy（升级前的旧 job）：保持「整任务失败」的旧语义。
            await _fail_remaining(session, task_id, message, actor_id=actor_id)
            await _finalize(
                session, task_id, desired_status=str(ClassifyTaskStatus.FAILED), error=message
            )
            return
        # 批次级异常只失败本区间：别的批次的结果不能被一次异常一起废掉。
        await _fail_remaining(
            session,
            task_id,
            message,
            actor_id=actor_id,
            position_start=position_start,
            position_end=position_end,
        )
        if await _has_active_suggestion(session, task_id):
            # 其他批次还在 pending/running：计数照刷，终态留给最后一个收尾的人。
            await refresh_task_counts(session, task_id)
            await session.commit()
            return
        await _finalize(
            session, task_id, desired_status=str(ClassifyTaskStatus.COMPLETED)
        )
        return

    if await _has_active_suggestion(session, task_id):
        # 另一个执行者还在跑：计数照刷，但终态留给最后一个收尾的人。
        await refresh_task_counts(session, task_id)
        await session.commit()
        return
    await _finalize(session, task_id, desired_status=str(ClassifyTaskStatus.COMPLETED))


async def _run_pending(
    session: AsyncSession,
    task: MixcutClassificationTask,
    snapshot: _Snapshot,
    taxonomy: ClassificationTaxonomy,
    *,
    position_start: int | None = None,
    position_end: int | None = None,
) -> None:
    """按 position 逐条取待处理建议；每轮都重读任务状态（取消在这里生效）。

    `position_start/end` = 本 job 负责的半开区间；None 表示 legacy 全任务。
    区间过滤是**严格**的：每个 job 只处理自己那 10 条，job 超时才能按 10 条算。
    """
    while True:
        if await _task_status(session, task.id) not in _ACTIVE_TASK_STATUSES:
            return
        conditions = [
            MixcutClassificationSuggestion.task_id == task.id,
            MixcutClassificationSuggestion.status
            == str(ClassifySuggestionStatus.PENDING),
        ]
        if position_start is not None:
            conditions.append(MixcutClassificationSuggestion.position >= position_start)
        if position_end is not None:
            conditions.append(MixcutClassificationSuggestion.position < position_end)
        suggestion_id = await session.scalar(
            select(MixcutClassificationSuggestion.id)
            .where(*conditions)
            .order_by(
                MixcutClassificationSuggestion.position,
                MixcutClassificationSuggestion.id,
            )
            .limit(1)
        )
        await session.commit()
        if suggestion_id is None:
            return
        if not await _claim_suggestion(session, str(suggestion_id)):
            continue
        # 认领之后再看一眼任务：取消可能刚发生在「这是一条 pending」与「它变成
        # running」之间。这时还没发出请求，把它退回「已跳过」，一条都不多花。
        if await _task_status(session, task.id) not in _ACTIVE_TASK_STATUSES:
            await _skip_unstarted(
                session, str(suggestion_id), actor_id=task.created_by
            )
            return
        await _process_one(session, task, str(suggestion_id), snapshot, taxonomy)


# --------------------------------------------------------------------------- #
# 单条重试
# --------------------------------------------------------------------------- #
async def _run_single(session: AsyncSession, task_id: str, suggestion_id: str) -> None:
    """手动重试一条失败建议：与整批共用同一套单条处理与收尾。"""
    task = await session.get(MixcutClassificationTask, task_id)
    if task is None:
        return
    status = await _task_status(session, task_id)
    if status not in _ACTIVE_TASK_STATUSES:
        # 发起重试之后又被取消 / 结束：不发出请求，建议保持 pending 由取消方处置。
        return
    model = str(task.model or "")
    # 收尾分支可能 rollback；先拍下纯值，后面不再读身份映射里的 `task`。
    actor_id = task.created_by
    await audit(
        "mixcut.classification.task.start",
        actor_id=actor_id,
        target_type="mixcut_classification_task",
        target_id=task.id,
        detail={
            "model": model,
            "prompt_version": task.prompt_version,
            "total_count": task.total_count,
            "retry": True,
        },
    )
    try:
        snapshot = _read_snapshot(task)
        taxonomy = await load_taxonomy(session)
        await session.commit()
        if not await _claim_suggestion(session, suggestion_id):
            # 拿不到这一条：别人先动了它（重复投递 / 另一执行者已认领 / 已经被
            # 别处落定）。分清「在途」与「已落定」再决定要不要收尾——见函数注释。
            await _close_after_losing_the_claim(session, task_id, suggestion_id)
            return
        if await _task_status(session, task_id) not in _ACTIVE_TASK_STATUSES:
            await _skip_unstarted(session, suggestion_id, actor_id=actor_id)
            return
        await _process_one(session, task, suggestion_id, snapshot, taxonomy)
    except _TaskAborted as exc:
        message = str(exc)[:_TEXT_MAX]
        await session.rollback()
        # 同 `_run_task`：rollback 之后 `task` 已过期，收尾只能用 id 字符串。
        await _fail_suggestion(session, suggestion_id, message, actor_id=actor_id)
        await _finalize(
            session, task_id, desired_status=str(ClassifyTaskStatus.FAILED), error=message
        )
        return
    except Exception:  # noqa: BLE001
        logger.exception("分类重试执行异常 task=%s suggestion=%s", task_id, suggestion_id)
        await session.rollback()
        await _fail_suggestion(
            session, suggestion_id, "分类重试异常中断，请稍后重试", actor_id=actor_id
        )
    if await _has_active_suggestion(session, task_id):
        # 同一任务还有 pending / running 的条目（在另一个执行者手里，或还没轮到）：
        # 与 `_run_task` 同一口径——只刷新计数，终态留给最后一个收尾的人。
        await refresh_task_counts(session, task_id)
        await session.commit()
        return
    await _finalize(session, task_id, desired_status=str(ClassifyTaskStatus.COMPLETED))


# --------------------------------------------------------------------------- #
# 单条处理
# --------------------------------------------------------------------------- #
async def _process_one(
    session: AsyncSession,
    task: MixcutClassificationTask,
    suggestion_id: str,
    snapshot: _Snapshot,
    taxonomy: ClassificationTaxonomy,
) -> None:
    """一条素材：读一次原片、调一次模型、写一次结论。

    **任何异常都在这里收口**（写进这条的 `error`），绝不往外抛：批量任务里一条
    坏素材不能把后面九条的付费结果一起废掉。
    """
    suggestion = await session.get(
        MixcutClassificationSuggestion, suggestion_id, populate_existing=True
    )
    if suggestion is None:
        return
    # 这条结论的审计记在任务发起人名下（系统代其执行）。
    actor_id = task.created_by
    # 逐条预算从**读盘之前**就开始算：读文件、拼提示词都花在这一次调用里。
    # 也正因为如此，整批的硬超时（`budget_sec × 条数 + 余量`）才撑得住每一条。
    deadline = time.monotonic() + snapshot.budget_sec

    try:
        prepared = await _prepare(session, suggestion)
    except AppError as exc:
        # 素材/权限/装配类拒绝：文案已经是给用户看的那一句。
        await _fail_suggestion(
            session, suggestion_id, exc.message, actor_id=actor_id
        )
        return
    except Exception:  # noqa: BLE001 - 素材侧异常同样只影响这一条
        logger.exception("分类素材准备失败 suggestion=%s", suggestion_id)
        await _fail_suggestion(
            session, suggestion_id, "素材准备失败，请稍后重试", actor_id=actor_id
        )
        return

    # 读盘结束：取消可能发生在这几秒里，发出前再确认一次（这条还没花钱）。
    if await _task_status(session, task.id) not in _ACTIVE_TASK_STATUSES:
        await _skip_unstarted(session, suggestion_id, actor_id=actor_id)
        return

    messages = build_classification_messages(
        taxonomy=taxonomy,
        system_prompt=snapshot.system_prompt,
        user_prompt_template=snapshot.user_prompt_template,
        asset_name=prepared.ref.name or suggestion.library_asset_id,
        duration_sec=prepared.duration_sec,
        video=prepared.video,
        media_type=video_media_type(prepared.ref),
    )
    candidates = [snapshot.model]
    if snapshot.fallback_model and snapshot.fallback_model != snapshot.model:
        candidates.append(snapshot.fallback_model)
    # 耗时只记模型调用这一跳；预算截止点在上面（读盘之前）已经定下。
    started = time.monotonic()
    totals = _UsageTotals()
    last_answer: LlmResponse | None = None
    for index, target_model in enumerate(candidates):
        is_last = index == len(candidates) - 1
        request = LlmRequest(model=target_model, messages=messages, params=snapshot.params)
        try:
            answer = await _complete(
                request, snapshot=snapshot, deadline=deadline, model=target_model
            )
        except Exception as exc:  # noqa: BLE001 - 失败原因必须落库，不能只进日志
            if not is_last:
                logger.warning(
                    "分类调用主模型失败，改用备用模型 %s：%s: %s",
                    candidates[index + 1],
                    type(exc).__name__,
                    str(exc)[:200],
                )
                continue
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            await _fail_suggestion(
                session,
                suggestion_id,
                _failure_message(exc),
                elapsed_ms=elapsed_ms,
                answer=last_answer,
                usage=totals,
                actor_id=actor_id,
            )
            return
        totals.add(answer.usage)
        last_answer = answer
        try:
            parsed = parse_classification_answer(answer.text, taxonomy)
        except ClassificationParseError as exc:
            if not is_last:
                logger.warning(
                    "分类主模型解析失败，改用备用模型 %s：%s",
                    candidates[index + 1],
                    str(exc)[:200],
                )
                continue
            # 调用已成功并计费：用量、耗时、原始回复都要留下，只是解析判失败。
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            await _fail_suggestion(
                session,
                suggestion_id,
                str(exc),
                elapsed_ms=elapsed_ms,
                answer=answer,
                usage=totals,
                actor_id=actor_id,
            )
            return

        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        suggestion.status = str(ClassifySuggestionStatus.SUCCEEDED)
        suggestion.category_id = parsed.category_id or None
        suggestion.tag_ids = list(parsed.tag_ids)
        suggestion.confidence = parsed.confidence
        suggestion.reason = parsed.reason[:_TEXT_MAX]
        suggestion.raw_response = answer.text
        suggestion.error = ""
        _accumulate_usage(suggestion, totals, elapsed_ms)
        finish = _suggestion_fact(suggestion)
        task_id = task.id
        await refresh_task_counts(session, task_id)
        await session.commit()
        # 逐条留痕：素材、状态、用量与耗时；模型的 reason / raw_response 不进审计。
        await audit_suggestion_finish(actor_id=actor_id, **finish)
        return


async def _prepare(
    session: AsyncSession, suggestion: MixcutClassificationSuggestion
) -> _Prepared:
    """执行前的素材校验：与发起时同一组判断，不因为「已经建了任务」就放行。

    发起与执行之间素材可能被删、被移到回收站、被人工分类、元数据被改。这里用
    `classification` 里同一份 `require_video_asset` / `check_video_limits`，
    再对**读回来的真实字节**守一次 50MB（元数据可能滞后）。
    """
    row = await session.get(MixcutAsset, suggestion.asset_id)
    if row is None:
        raise MixcutClassifyRejected("素材引用已被删除，无法分类")
    if row.category_id:
        raise MixcutClassifyRejected(
            "素材已经有类别，不再重复分类；首版不支持重新分类已有类别的素材"
        )

    lookup = get_library_lookup()
    refs = await lookup.get_many(session, [row.library_asset_id])
    ref = refs.get(row.library_asset_id)
    if ref is None:
        raise MixcutClassifyRejected("素材原片不存在，可能已被删除")
    require_video_asset(ref)
    projection = await session.get(MixcutAssetProjection, row.library_asset_id)
    duration_sec = material_duration_sec(ref, projection)
    check_video_limits(ref, duration_sec)
    if duration_sec is None:  # pragma: no cover - check_video_limits 已拒绝未知时长
        raise MixcutClassifyRejected("无法确认素材时长，不能校验 30 秒上限")

    video = await get_storage().get(ref.storage_key.strip())
    if not video:
        raise MixcutClassifyRejected("素材原片文件为空，无法发送给模型")
    if len(video) > MAX_VIDEO_BYTES:
        raise MixcutClassifyRejected(
            f"原视频 {len(video) / (1024 * 1024):.1f}MB，超过 "
            f"{MAX_VIDEO_BYTES / (1024 * 1024):.0f}MB 上限；不会自动压缩，请换一条素材"
        )
    # 读盘打开了一个只读事务：在真正发请求之前结束它，别把连接借给一次最长
    # `timeout_sec` 的上游调用。
    await session.commit()
    return _Prepared(ref=ref, duration_sec=duration_sec, video=video)


async def _complete(
    request: LlmRequest,
    *,
    snapshot: _Snapshot,
    deadline: float,
    model: str | None = None,
) -> LlmResponse:
    """发一次调用；只有「连接没建立」允许自动重试一次。

    为什么这一条可以重试而别的都不行：`ConnectError` / `ConnectTimeout` 发生在
    TCP/TLS 建连阶段，请求体还没有发出去，上游不可能受理、也不会计费。读写超时
    与 5xx 则相反——请求已经在路上甚至已被受理，再打一次就是重复付费。
    `model` 用于显式指定这一轮发给哪个模型（主模型或备用模型）。
    """
    target = model or request.model
    call_request = request if target == request.model else replace(request, model=target)
    try:
        return await llm_complete(
            call_request,
            timeout_sec=snapshot.timeout_sec,
            deadline=deadline,
        )
    except _CONNECT_ERRORS as exc:
        logger.warning(
            "分类调用连接失败，自动重试一次 model=%s：%s: %s",
            target,
            type(exc).__name__,
            str(exc)[:200],
        )
    return await llm_complete(
        call_request,
        timeout_sec=snapshot.timeout_sec,
        deadline=deadline,
    )


def _failure_message(exc: BaseException) -> str:
    """把异常翻译成一句能直接给用户看的话（不泄露密钥，也不说「未知错误」）。"""
    if isinstance(exc, _CONNECT_ERRORS):
        return "无法连接到模型网关（请求未发出，未计费）；请确认网络后手动重试"
    if isinstance(exc, httpx.TimeoutException):
        return "模型调用超时；请求可能已发出并计费，请核对供应商用量后再手动重试"
    if isinstance(exc, AppError):
        return (exc.message or "模型调用失败")[:_TEXT_MAX]
    return "模型调用失败，请稍后手动重试"


# --------------------------------------------------------------------------- #
# 状态读写
# --------------------------------------------------------------------------- #
async def _claim_task(
    session: AsyncSession, task_id: str
) -> MixcutClassificationTask | None:
    """原子认领：`queued` 或 `running`（上一个执行者中断的续跑）都接。

    `running` 也接是为了让「停机把 job 放回队列」之后能真正续上：条目的认领
    仍然只能从 `pending` 拿走，所以重复投递不会让同一条素材被调用两次。
    """
    active = [str(status) for status in CLASSIFY_TASK_ACTIVE_STATUSES]
    claimed = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationTask)
            .where(
                MixcutClassificationTask.id == task_id,
                MixcutClassificationTask.status.in_(active),
            )
            .values(
                status=str(ClassifyTaskStatus.RUNNING),
                started_at=func.coalesce(MixcutClassificationTask.started_at, utcnow()),
                finished_at=None,
            )
            .execution_options(synchronize_session=False)
        ),
    )
    await session.commit()
    if (claimed.rowcount or 0) == 0:
        return None
    return await session.get(
        MixcutClassificationTask, task_id, populate_existing=True
    )


async def _claim_suggestion(session: AsyncSession, suggestion_id: str) -> bool:
    """把一条建议从 `pending` 原子挪到 `running`；拿不到就说明别人先动了它。"""
    claimed = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationSuggestion)
            .where(
                MixcutClassificationSuggestion.id == suggestion_id,
                MixcutClassificationSuggestion.status
                == str(ClassifySuggestionStatus.PENDING),
            )
            .values(status=str(ClassifySuggestionStatus.RUNNING))
            .execution_options(synchronize_session=False)
        ),
    )
    await session.commit()
    return bool(claimed.rowcount)


async def _task_status(session: AsyncSession, task_id: str) -> str | None:
    """读一次任务状态并结束只读事务（判「要不要继续」不看身份映射里的旧值）。"""
    status = await session.scalar(
        select(MixcutClassificationTask.status).where(
            MixcutClassificationTask.id == task_id
        )
    )
    await session.commit()
    return str(status) if status is not None else None


async def _suggestion_status(session: AsyncSession, suggestion_id: str) -> str | None:
    """读一次建议状态并结束只读事务（认领失败后判「谁还会收尾这一条」）。"""
    status = await session.scalar(
        select(MixcutClassificationSuggestion.status).where(
            MixcutClassificationSuggestion.id == suggestion_id
        )
    )
    await session.commit()
    return str(status) if status is not None else None


async def _has_active_suggestion(session: AsyncSession, task_id: str) -> bool:
    """任务里还有没有 `pending` / `running` 的条目（有就说明还有活要干）。"""
    found = await session.scalar(
        select(MixcutClassificationSuggestion.id)
        .where(
            MixcutClassificationSuggestion.task_id == task_id,
            MixcutClassificationSuggestion.status.in_(
                sorted(_ACTIVE_SUGGESTION_STATUSES)
            ),
        )
        .limit(1)
    )
    await session.commit()
    return found is not None


async def _close_after_losing_the_claim(
    session: AsyncSession, task_id: str, suggestion_id: str
) -> None:
    """认领不到这一条：分清「别人还在跑」与「已经有人落定、没人会收尾」。

    `_claim_suggestion` 只在状态已经不是 `pending` 时失败。它仍是 `pending` /
    `running` 时另有执行者持有它（重复投递、或停机重投后的另一个进程），收尾交给
    它——这里提前标完成会掩盖那次在途调用的真实结果（M7 的取舍）。

    但它已经是终态（`succeeded` / `failed` / `applied` / `skipped`）时，持有它的
    那次执行已经走完，不会再有人替这条任务收尾：任务停在 `running` 就只能等用户
    取消或进程重启。这里重算计数，确认没有别的活动条目后按实际结果收口——与
    「整批跑完」同一口径（**单条失败仍是 failed 行，任务本身是 completed**）。
    任务若已被并发取消，`_finalize` 的活动态谓词会保留 `cancelled`。
    """
    status = await _suggestion_status(session, suggestion_id)
    if status in _ACTIVE_SUGGESTION_STATUSES:
        logger.info(
            "分类重试未认领到建议，交由当前持有者收尾 task=%s suggestion=%s",
            task_id,
            suggestion_id,
        )
        return
    if await _has_active_suggestion(session, task_id):
        logger.info(
            "分类重试未认领到建议，同一任务还有活动条目，稍后由执行方收尾 "
            "task=%s suggestion=%s",
            task_id,
            suggestion_id,
        )
        return
    logger.info(
        "分类重试未认领到建议且已无活动条目，按实际结果收口 task=%s suggestion=%s",
        task_id,
        suggestion_id,
    )
    await _finalize(
        session, task_id, desired_status=str(ClassifyTaskStatus.COMPLETED)
    )


async def _skip_unstarted(
    session: AsyncSession, suggestion_id: str, *, actor_id: str | None = None
) -> None:
    """取消后把「已认领但还没发出去」的一条退回「已跳过」，保持状态一致。"""
    reason = "任务已取消，这条素材没有发出"
    skipped = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationSuggestion)
            .where(
                MixcutClassificationSuggestion.id == suggestion_id,
                MixcutClassificationSuggestion.status
                == str(ClassifySuggestionStatus.RUNNING),
            )
            .values(
                status=str(ClassifySuggestionStatus.SKIPPED),
                error=reason,
            )
            .returning(*_SUGGESTION_FACT_COLUMNS)
            .execution_options(synchronize_session=False)
        ),
    )
    rows = skipped.all()
    await session.commit()
    for row in rows:
        await audit_suggestion_finish(
            actor_id=actor_id,
            **_row_fact(
                row, status=str(ClassifySuggestionStatus.SKIPPED), error=reason
            ),
        )


async def _fail_stale_running(
    session: AsyncSession,
    task_id: str,
    *,
    stale_before: datetime,
    actor_id: str | None = None,
) -> None:
    """把上一次执行中断、停在 `running` 的条目判失败：可能已计费，不自动重发。

    只处理 `updated_at < stale_before`（超过单条 job 超时）的条目：
    `_claim_task` 接受 `running` 是为了让停机重投能续跑，同一任务因此可能有
    两个执行者在跑。另一个执行者手里「刚认领、还在等模型」的条目没有被超时，
    绝不能在这里被误判为中断——那会让在途的那一次付费调用白花。

    审计按这次 UPDATE 真正命中的行写（`RETURNING`），与建议行的状态一一对应。
    """
    reason = "上一次执行中断，请求可能已发出并计费；请手动重试这一条"
    failed = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationSuggestion)
            .where(
                MixcutClassificationSuggestion.task_id == task_id,
                MixcutClassificationSuggestion.status
                == str(ClassifySuggestionStatus.RUNNING),
                MixcutClassificationSuggestion.updated_at < stale_before,
            )
            .values(
                status=str(ClassifySuggestionStatus.FAILED),
                error=reason,
            )
            .returning(*_SUGGESTION_FACT_COLUMNS)
            .execution_options(synchronize_session=False)
        ),
    )
    rows = failed.all()
    await session.commit()
    for row in rows:
        await audit_suggestion_finish(
            actor_id=actor_id,
            **_row_fact(
                row, status=str(ClassifySuggestionStatus.FAILED), error=reason
            ),
        )


async def _fail_suggestion(
    session: AsyncSession,
    suggestion_id: str,
    message: str,
    *,
    elapsed_ms: int = 0,
    answer: LlmResponse | None = None,
    usage: Any = None,
    actor_id: str | None = None,
) -> None:
    """写一条失败结论；用量与耗时照实累加（调用可能已经计费）。

    `usage` 给了就按它累加（主模型 + 备用模型多次尝试的合计），否则回落到 `answer.usage`。
    """
    suggestion = await session.get(
        MixcutClassificationSuggestion, suggestion_id, populate_existing=True
    )
    if suggestion is None:
        return
    suggestion.status = str(ClassifySuggestionStatus.FAILED)
    suggestion.error = (message or "").strip()[:_TEXT_MAX]
    suggestion.category_id = None
    suggestion.tag_ids = []
    suggestion.confidence = None
    suggestion.reason = ""
    suggestion.raw_response = answer.text if answer is not None else ""
    effective_usage = usage if usage is not None else (answer.usage if answer is not None else None)
    if effective_usage is not None:
        _accumulate_usage(suggestion, effective_usage, elapsed_ms)
    elif elapsed_ms:
        suggestion.elapsed_ms = (suggestion.elapsed_ms or 0) + elapsed_ms
    finish = _suggestion_fact(suggestion)
    await refresh_task_counts(session, suggestion.task_id)
    await session.commit()
    await audit_suggestion_finish(actor_id=actor_id, **finish)


def _accumulate_usage(
    suggestion: MixcutClassificationSuggestion, usage: Any, elapsed_ms: int
) -> None:
    """token 与耗时按「累计」写。

    手动重试复用同一行（一条素材只有一行建议，审核视图不再分叉），所以这里把
    每次尝试的用量加起来：一条建议的 token 数就是它真正花掉的量，失败的重试不会
    把已付费的第一次尝试抹掉。
    """
    suggestion.prompt_tokens = int(suggestion.prompt_tokens or 0) + int(
        getattr(usage, "prompt_tokens", 0) or 0
    )
    suggestion.completion_tokens = int(suggestion.completion_tokens or 0) + int(
        getattr(usage, "completion_tokens", 0) or 0
    )
    suggestion.total_tokens = int(suggestion.total_tokens or 0) + int(
        getattr(usage, "total_tokens", 0) or 0
    )
    suggestion.elapsed_ms = int(suggestion.elapsed_ms or 0) + max(0, int(elapsed_ms))


async def _fail_remaining(
    session: AsyncSession,
    task_id: str,
    message: str,
    *,
    actor_id: str | None = None,
    position_start: int | None = None,
    position_end: int | None = None,
) -> None:
    """整批无法继续：把还没结论的条目一并判失败（保留「为什么」）。

    审计按 **UPDATE 真正命中的行** 写（`RETURNING`），不是按先读到的行写：
    「先 SELECT、再 UPDATE」之间，另一个执行者可能刚好把某条改成 `succeeded`，
    那条不会被这里改写，却会被报成「失败」——审计与建议行就对不上了。

    `position_start/end` 非空时只处理本批次区间（批次级异常隔离）；None 保持
    legacy「整个任务」语义。`_TaskAborted` 的任务级配置错误仍走全任务。
    """
    reason = (message or "")[:_TEXT_MAX]
    conditions = [
        MixcutClassificationSuggestion.task_id == task_id,
        MixcutClassificationSuggestion.status.in_(
            [
                str(ClassifySuggestionStatus.PENDING),
                str(ClassifySuggestionStatus.RUNNING),
            ]
        ),
    ]
    if position_start is not None:
        conditions.append(MixcutClassificationSuggestion.position >= position_start)
    if position_end is not None:
        conditions.append(MixcutClassificationSuggestion.position < position_end)
    failed = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationSuggestion)
            .where(*conditions)
            .values(
                status=str(ClassifySuggestionStatus.FAILED),
                error=reason,
            )
            .returning(*_SUGGESTION_FACT_COLUMNS)
            .execution_options(synchronize_session=False)
        ),
    )
    rows = failed.all()
    await refresh_task_counts(session, task_id)
    await session.commit()
    for row in rows:
        await audit_suggestion_finish(
            actor_id=actor_id,
            **_row_fact(
                row, status=str(ClassifySuggestionStatus.FAILED), error=reason
            ),
        )


async def _finalize(
    session: AsyncSession,
    task_id: str,
    *,
    desired_status: str,
    error: str = "",
) -> None:
    """收尾：刷新计数、落状态与结束时间；**只改写仍在活动态的任务**。

    「先读状态、再写状态」两条语句之间有窗口：用户恰好在这个窗口里点了取消，
    旧的写会把它从 `cancelled` 覆盖回 `completed`。这里把「必须还是活动态」
    放进 UPDATE 的 WHERE：`rowcount=0` 就说明任务已经被取消（或已由另一个
    执行者收尾），只补计数、保留对方写下的状态——取消是用户决定，不能被回写。
    """
    await refresh_task_counts(session, task_id)
    active = [str(status) for status in CLASSIFY_TASK_ACTIVE_STATUSES]
    updated = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationTask)
            .where(
                MixcutClassificationTask.id == task_id,
                MixcutClassificationTask.status.in_(active),
            )
            .values(
                status=desired_status,
                finished_at=utcnow(),
                error=(error or "")[:_TEXT_MAX],
            )
            .execution_options(synchronize_session=False)
        ),
    )
    await session.commit()
    if (updated.rowcount or 0) == 0:
        logger.info(
            "分类任务收尾时已不是活动态，保留现状态 task=%s desired=%s",
            task_id,
            desired_status,
        )

    task = await session.get(
        MixcutClassificationTask, task_id, populate_existing=True
    )
    if task is None:  # pragma: no cover - 上面刚读过
        return
    await audit(
        "mixcut.classification.task.complete",
        actor_id=task.created_by,
        target_type="mixcut_classification_task",
        target_id=task.id,
        detail={
            "status": task.status,
            "model": task.model,
            "succeeded": task.succeeded_count,
            "failed": task.failed_count,
            "total_count": task.total_count,
        },
    )


# --------------------------------------------------------------------------- #
# 周期巡检：卡在 running（或排队没人取）的任务
# --------------------------------------------------------------------------- #
#: 巡检周期。判死阈值最小也是「逐条预算 + 60 秒」，一分钟一轮足够让卡住的任务
#: 在两分钟内收口，又不会给库添压力。
SWEEP_EVERY_SEC = 60

#: 一轮最多处理多少条任务 / 多少个持有 `running` 建议的任务。巡检是兜底，
#: 不该把一次 tick 拖成批量重写；剩下的下一轮继续。
_SWEEP_BATCH = 200

#: `queued` 任务的额外等待窗口（秒）。job 还躺在队列里没被取走时，「job 超时」
#: 并不是它的年龄上限——前面可能排着一条几十分钟的渲染。只在超过这个宽限之后
#: 才认为「队列把它丢了」。`running` 不需要这层宽限：那时 job 已经开始计时。
_QUEUED_GRACE_SEC = 900.0


def _snapshot_budget(task: MixcutClassificationTask | None) -> float:
    """任务快照里的逐条预算；读不到时回落到代码默认值（与执行侧同一口径）。"""
    raw = (task.settings if task is not None else None) or {}
    try:
        budget = float(raw.get("budget_sec") or 0)
    except (TypeError, ValueError):
        budget = 0.0
    return budget if budget > 0 else DEFAULT_BUDGET_SEC


async def _sweep_running_suggestions(session: AsyncSession, *, now: datetime) -> int:
    """把**超过单条 job 超时**还停在 `running` 的建议判失败，释放它占着的素材。

    为什么按 `updated_at` 而不是只看任务状态：同一任务允许两个执行者（停机重投
    后 `_claim_task` 会接 `running`）。另一个执行者手里刚认领、正在等模型的那一条
    不能被误判——判失败会把它那笔已发出的付费调用白花掉，还会让结论无处可写。
    阈值用 `classify_job_timeout_sec(budget, 1)`：与入队时给单条重试 job 的硬超时
    是同一个函数，正常在途的那一条不可能超过它。

    `running` 是「已被某个执行者认领」的活动态，会占住素材的唯一索引，让这条素材
    永远无法再发起分类；所以这里必须收口，而不是等下一个任务。
    """
    task_ids = list(
        await session.scalars(
            select(MixcutClassificationSuggestion.task_id)
            .where(
                MixcutClassificationSuggestion.status
                == str(ClassifySuggestionStatus.RUNNING)
            )
            .group_by(MixcutClassificationSuggestion.task_id)
            .limit(_SWEEP_BATCH)
        )
    )
    if not task_ids:
        return 0
    tasks = {
        task.id: task
        for task in (
            await session.scalars(
                select(MixcutClassificationTask).where(
                    MixcutClassificationTask.id.in_(task_ids)
                )
            )
        ).all()
    }

    reason = (
        "分类执行超时仍未收尾（worker 可能中断），请求可能已发出并计费；"
        "请手动重试这一条"
    )
    facts: list[dict[str, Any]] = []
    touched: set[str] = set()
    for task_id in task_ids:
        budget = _snapshot_budget(tasks.get(task_id))
        stale_before = now - timedelta(seconds=classify_job_timeout_sec(budget, 1))
        rows = cast(
            CursorResult[Any],
            await session.execute(
                update(MixcutClassificationSuggestion)
                .where(
                    MixcutClassificationSuggestion.task_id == task_id,
                    MixcutClassificationSuggestion.status
                    == str(ClassifySuggestionStatus.RUNNING),
                    MixcutClassificationSuggestion.updated_at < stale_before,
                )
                .values(
                    status=str(ClassifySuggestionStatus.FAILED),
                    error=reason,
                )
                # 审计跟着这次 UPDATE 真正命中的行走：与执行方并发时，「读到的
                # running」可能刚好被它写成结论，那条不能被报成失败。
                .returning(*_SUGGESTION_FACT_COLUMNS)
                .execution_options(synchronize_session=False)
            ),
        ).all()
        if not rows:
            continue
        touched.add(task_id)
        facts.extend(
            _row_fact(row, status=str(ClassifySuggestionStatus.FAILED), error=reason)
            for row in rows
        )
    if not facts:
        return 0
    for task_id in touched:
        await refresh_task_counts(session, task_id)
    await session.commit()
    for fact in facts:
        await audit_suggestion_finish(actor_id=None, **fact)
    return len(facts)


async def _sweep_stale_tasks(session: AsyncSession, *, now: datetime) -> int:
    """把超过**任务级超时**仍是 `queued` / `running` 的任务收口成 `failed`。

    两种卡法都在这里收口：队列驱动重启把 job 弄丢了（`queued` 永远没人取），
    或者 job 被队列超时取消但 handler 的收尾没写完（`running`）。不处理的话任务
    永远不是终态——审核视图进不去、失败条目不能重试，素材也可能被 `pending`
    建议一直占着。

    阈值按每份任务快照的预算算（**批数 × 单批超时**，见 `classify_task_timeout_sec`），
    与拆批入队同源：单个 job 只跑 10 条，50 条任务是 5 个 job，用「总条数 × 预算 +
    一个余量」会少算每个批次的 60 秒收尾，最后一个 job 可能在正常收尾前被判死。
    正常执行的任务每落定一条都会刷新 `updated_at`，因此不会在「另一条还在发请求」
    的时候被判死。`queued` 还额外给 `_QUEUED_GRACE_SEC` 宽限——job 没被取走时，
    前面可能排着一条很长的渲染。
    """
    active = [str(status) for status in CLASSIFY_TASK_ACTIVE_STATUSES]
    tasks = (
        await session.scalars(
            select(MixcutClassificationTask)
            .where(MixcutClassificationTask.status.in_(active))
            .order_by(MixcutClassificationTask.updated_at)
            .limit(_SWEEP_BATCH)
        )
    ).all()
    if not tasks:
        return 0

    # 每份快照的超时不同：按超时值分组，一组一条带阈值的 SELECT（避免逐任务查）。
    buckets: dict[float, list[str]] = {}
    budgets: dict[str, float] = {}
    for task in tasks:
        budget = _snapshot_budget(task)
        budgets[task.id] = budget
        timeout = classify_task_timeout_sec(budget, int(task.total_count or 1))
        if task.status == str(ClassifyTaskStatus.QUEUED):
            # 还在排队：前面可能排着长任务，只有超过宽限才算「队列把 job 丢了」。
            timeout = max(timeout, _QUEUED_GRACE_SEC)
        buckets.setdefault(timeout, []).append(task.id)

    stale_ids: list[str] = []
    for timeout, ids in buckets.items():
        stale_ids.extend(
            await session.scalars(
                select(MixcutClassificationTask.id).where(
                    MixcutClassificationTask.id.in_(ids),
                    MixcutClassificationTask.status.in_(active),
                    MixcutClassificationTask.updated_at
                    < now - timedelta(seconds=timeout),
                )
            )
        )
    if not stale_ids:
        return 0

    message = (
        "分类任务超过执行时限仍未收尾（worker 可能中断）；"
        "未完成的素材已置为失败，请手动重试失败的素材"
    )
    for task_id in stale_ids:
        await _fail_remaining(session, task_id, message)
        await _finalize(
            session,
            task_id,
            desired_status=str(ClassifyTaskStatus.FAILED),
            error=message,
        )
        # `_finalize` 的审计记的是「任务结束」，这里补一条「谁判的」：不是用户
        # 取消、也不是 worker 自己收尾，而是巡检认定它超时了。
        await audit(
            "mixcut.classification.task.sweep",
            actor_id=None,
            target_type="mixcut_classification_task",
            target_id=task_id,
            detail={
                "status": str(ClassifyTaskStatus.FAILED),
                "reason": message,
                "budget_sec": budgets.get(task_id, DEFAULT_BUDGET_SEC),
            },
        )
    return len(stale_ids)


@periodic("mixcut.classify.sweep", every=SWEEP_EVERY_SEC, leader_only=True)
async def sweep_stale_classifications() -> None:
    """`mixcut.classify.sweep`：把超时未收尾的分类任务与建议判失败。

    与启动恢复（`recover_interrupted_classifications`）同一取舍——**绝不自动重发**
    可能已计费的请求，只留一条可排查、可手动重试的失败记录——区别是这条链路
    在进程活着的时候也生效。
    """
    now = utcnow()
    async with get_session_factory()() as session:
        items = await _sweep_running_suggestions(session, now=now)
        tasks = await _sweep_stale_tasks(session, now=now)
    if items or tasks:
        logger.warning(
            "分类巡检：%s 条建议、%s 条任务超时未收尾，已置为失败", items, tasks
        )


# --------------------------------------------------------------------------- #
# 启动恢复
# --------------------------------------------------------------------------- #
async def recover_interrupted_classifications() -> None:
    """worker 重启：把停在 `running` 的分类任务与建议判失败，等人手动重试。

    为什么不自动续跑那条 `running` 建议：它可能已经把整个视频发出去并被计费，
    重发就是重复付费。剩下的 `pending` 条目也不再处理——队列里的 job 可能已经
    随进程消失（memory 驱动重启即丢），任务不能永远挂在 `running` 上。

    扫两遍：

    1. **建议**按自己的状态扫（不只按任务状态）。一条已取消任务里残留的
       `running` 建议仍然是活动态，会一直占着素材（部分唯一索引），让这条素材
       永远无法再分类；
    2. **任务**停在 `running` 的，把剩余 `pending` 一并判失败并收口任务。
       任务 UPDATE 带 `status='running'` 谓词，不会把并发取消改写的终态覆盖掉。

    当前按单实例部署设计（2026-12-05 决策）：多实例需要给在途建议加实例归属/心跳，
    只回收失联实例的条目，否则滚动重启会打断别的实例正在跑的付费调用。
    """
    running_error = "服务重启导致分类中断；请求可能已发出并计费，请手动重试"
    task_error = "服务重启导致分类中断，请手动重试失败的素材"
    async with get_session_factory()() as session:
        # ① 任何停在 running 的建议（含已取消 / 已结束任务里的）都判失败。
        # 逐条审计跟着 UPDATE 真正命中的行走（`RETURNING`），不是先读后写。
        facts: dict[str, dict[str, Any]] = {}
        stuck = cast(
            CursorResult[Any],
            await session.execute(
                update(MixcutClassificationSuggestion)
                .where(
                    MixcutClassificationSuggestion.status
                    == str(ClassifySuggestionStatus.RUNNING)
                )
                .values(
                    status=str(ClassifySuggestionStatus.FAILED),
                    error=running_error,
                )
                .returning(*_SUGGESTION_FACT_COLUMNS)
                .execution_options(synchronize_session=False)
            ),
        ).all()
        for row in stuck:
            facts[str(row.id)] = _row_fact(
                row, status=str(ClassifySuggestionStatus.FAILED), error=running_error
            )

        # ② 任务本身停在 running：剩余 pending 一并判失败，任务收口。
        tasks = (
            await session.scalars(
                select(MixcutClassificationTask)
                .where(
                    MixcutClassificationTask.status == str(ClassifyTaskStatus.RUNNING)
                )
                .order_by(MixcutClassificationTask.updated_at)
                .limit(100)
            )
        ).all()
        for task in tasks:
            failed_rows = cast(
                CursorResult[Any],
                await session.execute(
                    update(MixcutClassificationSuggestion)
                    .where(
                        MixcutClassificationSuggestion.task_id == task.id,
                        MixcutClassificationSuggestion.status.in_(
                            [
                                str(ClassifySuggestionStatus.PENDING),
                                str(ClassifySuggestionStatus.RUNNING),
                            ]
                        ),
                    )
                    .values(
                        status=str(ClassifySuggestionStatus.FAILED),
                        error=running_error,
                    )
                    .returning(*_SUGGESTION_FACT_COLUMNS)
                    .execution_options(synchronize_session=False)
                ),
            ).all()
            for row in failed_rows:
                facts.setdefault(
                    str(row.id),
                    _row_fact(
                        row,
                        status=str(ClassifySuggestionStatus.FAILED),
                        error=running_error,
                    ),
                )
            await session.execute(
                update(MixcutClassificationTask)
                .where(
                    MixcutClassificationTask.id == task.id,
                    MixcutClassificationTask.status
                    == str(ClassifyTaskStatus.RUNNING),
                )
                .values(
                    status=str(ClassifyTaskStatus.FAILED),
                    finished_at=utcnow(),
                    error=task_error,
                )
                .execution_options(synchronize_session=False)
            )

        touched = {fact["task_id"] for fact in facts.values()} | {
            task.id for task in tasks
        }
        for task_id in touched:
            await refresh_task_counts(session, task_id)
        await session.commit()

        for fact in facts.values():
            await audit_suggestion_finish(actor_id=None, **fact)
        if facts or tasks:
            logger.warning(
                "混剪启动恢复：%s 条中断的任务、%s 条建议已置为失败",
                len(tasks),
                len(facts),
            )


__all__ = [
    "SWEEP_EVERY_SEC",
    "classify_task",
    "recover_interrupted_classifications",
    "sweep_stale_classifications",
]
