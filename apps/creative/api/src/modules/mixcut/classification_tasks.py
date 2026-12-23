"""AI 分类任务：发起、读取、取消、单条重试与应用建议。

这一层**不调用模型**：发起/读取/取消/重试只管理任务与建议，真正的串行调用在
`classification_worker` 里做。**应用**（`apply_suggestions`）是唯一在这里写素材的
路径——人工审核确认后，才把建议里的类别/标签原子写进素材；建议本身永远不会自动
应用。这样分开的理由是**钱**：发起一次错误的批量 = 立刻产生 N 次付费调用，而
这几条校验（未分类、1–50 条、视频、50MB / 30 秒、视频模型）必须比任何一次请求
都早失败。

## 应用为什么逐条跳过而不是整批失败

审核时素材可能刚好被人工整理过，或者词表被改过。一条冲突让另外九条作废，用户就
得重新发起一次付费任务。所以应用只写「仍未分类且版本与发起快照一致」的素材，
其余条目置为「已跳过」并在结果与审计里写清原因；人工结果永远不被覆盖。

## 为什么设置在这里冻结

任务表存的是**发起时**的模型、提示词版本、温度、token 与预算快照。配置页之后
再改，历史任务看到的仍是当时真正发出去的那一份；否则「这条建议是用哪个模型、
哪版提示词判的」就永远答不出来，而建议本身是长期保留的审计对象。

## 与素材的关系

建议只引用素材（引用 id + 原片 id 快照），不复制素材元数据，也不建外键：
素材被删之后，任务与建议仍要在历史里读得到——那是已经付过费的调用。

## 取消

取消只改状态、不打断任何在途请求（本层手上根本没有请求）：`queued` / `running`
的任务置为 `cancelled`，还没开始的建议置为 `skipped`。执行方每次取下一 条之前
必须重新读任务状态；在途那一条跑完由它自己落结论，但**不得自动应用**。

## 单条重试

已发出的付费请求不自动重试（见 `classification_worker` 的重试口径）。这里只提供
**显式**入口：只有 `failed` 的建议能重试，且任务不能还在排队/运行中——否则两个
重试会和整批执行叠在一起，同一任务出现并发付费调用。重试把这一行重置为
`pending`、任务退回 `running`（结束时间清空），再投一条只带 `suggestionId` 的
job。token 与耗时**不清零**：那行记录的是一次素材分类的总花费，含之前失败过、
已经计费的那几次尝试。

## 同一素材不被两个任务重复收费

「一条素材同时只能属于一条待处理/运行中建议」有三道闸：

1. 建任务前 `SELECT ... FOR UPDATE` 锁住选中的素材行（PG 上行锁；SQLite 单写者
   本来就串行，SQLAlchemy 会静默忽略这个子句）。锁在**按 id 排序**后获取，避免
   两个批次交叉勾选时互相等出死锁；
2. 锁内查一遍有没有 `pending` / `running` 建议，有就 422；
3. 建议表的**部分唯一索引**（`status IN ('pending','running')` 时 `asset_id` 唯一）
   兜底：应用层两次「查无占用」都通过时，第二条插入由数据库拒绝，接口照样回 422。
   没有它，两个人同时点发起就是同一素材被收两次费。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.context import CurrentUser
from core.logging import get_logger
from core.ports.library_lookup import get_library_lookup
from core.ports.org_directory import user_names
from core.response import Page, PageParams
from db.base import utcnow
from infra import get_queue
from infra.queue.base import Job
from modules.mixcut.classification import (
    CLASSIFICATION_PROMPT_VERSION,
    check_video_limits,
    material_duration_sec,
    require_video_asset,
)
from modules.mixcut.classification_config import (
    CLASSIFY_BATCH_SIZE,
    CLASSIFY_JOB_NAME,
    MAX_CLASSIFY_SELECTION_SIZE,
    classify_job_timeout_sec,
    require_video_model,
)
from modules.mixcut.classification_settings import (
    ClassificationSettingsState,
    read_classification_settings,
)
from modules.mixcut.errors import (
    MixcutAssetNotFound,
    MixcutClassifyRejected,
    MixcutClassifyTaskInvalid,
    MixcutClassifyTaskNotFound,
    MixcutClassifyTaskState,
)
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutAssetTag,
    MixcutCategory,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
    MixcutTag,
)
from modules.mixcut.schema import (
    MixcutClassifyApplyIn,
    MixcutClassifyApplyOut,
    MixcutClassifyApplyResultOut,
    MixcutClassifySuggestionOut,
    MixcutClassifyTaskOut,
    MixcutClassifyTaskSettingsOut,
    MixcutClassifyTaskSummaryOut,
)
from modules.mixcut.status import (
    CLASSIFY_SUGGESTION_ACTIVE_STATUSES,
    CLASSIFY_TASK_ACTIVE_STATUSES,
    ClassifyApplyOutcome,
    ClassifySuggestionStatus,
    ClassifyTaskStatus,
)

#: 报错里最多列几条素材名：一次 50 条全列出来会把 message 撑成一堵墙，
#: 前端弹窗只显示 message，排在后面的用户也看不到。
_MAX_PROBLEM_ITEMS = 3

#: 取消 / 入队失败时逐条审计要的事实列（只写状态与原因，用量不在这两条路径上）。
_SUGGESTION_AUDIT_COLUMNS = (
    MixcutClassificationSuggestion.id,
    MixcutClassificationSuggestion.task_id,
    MixcutClassificationSuggestion.asset_id,
    MixcutClassificationSuggestion.library_asset_id,
)

logger = get_logger(__name__)


def _normalize_ids(asset_ids: Sequence[str]) -> list[str]:
    """校验并保持请求顺序；重复 / 空 / 超量都在这里拒绝。

    重复不去重而是报错：这是在挑「要花几次调用」的清单，静默去重会让确认弹窗
    显示的条数和真正执行的不一致。
    """
    requested = [item.strip() for item in asset_ids]
    if any(not item for item in requested):
        raise MixcutClassifyTaskInvalid("素材 id 不能为空，请重新选择后再发起")
    if not requested:
        raise MixcutClassifyTaskInvalid("请至少选择一条未分类素材再发起分类")
    if len(requested) > MAX_CLASSIFY_SELECTION_SIZE:
        raise MixcutClassifyTaskInvalid(
            f"一次最多分类 {MAX_CLASSIFY_SELECTION_SIZE} 条素材，当前选了 {len(requested)} 条；"
            "请分批发起"
        )
    if len(set(requested)) != len(requested):
        raise MixcutClassifyTaskInvalid("同一素材不能在一个任务里重复出现，请去掉重复项")
    return requested


def _problem_message(headline: str, problems: Sequence[str]) -> str:
    shown = list(problems[:_MAX_PROBLEM_ITEMS])
    rest = len(problems) - len(shown)
    detail = "；".join(shown)
    if rest > 0:
        detail = f"{detail}；等共 {len(problems)} 条"
    return f"{headline}：{detail}"


async def _load_references(
    session: AsyncSession, asset_ids: Sequence[str]
) -> list[MixcutAsset]:
    """按请求顺序取引用行（并锁住选中行）；缺一条就整体拒绝。

    `FOR UPDATE` 把「同一素材的两次发起」串行化：第二个请求要等第一个提交后才拿
    得到行，那时它再查占用就能看到刚插进去的 `pending` 建议。锁按 `id` 排序获取，
    两个批次勾选顺序不同也不会交叉等锁。SQLite 没有行锁但单写者本来就串行，
    SQLAlchemy 会静默忽略 `FOR UPDATE`（与 `library.access.load_asset_for_update`
    同一约定）。
    """
    rows = (
        await session.scalars(
            select(MixcutAsset)
            .where(MixcutAsset.id.in_(list(asset_ids)))
            .order_by(MixcutAsset.id)
            .with_for_update()
        )
    ).all()
    by_id = {row.id: row for row in rows}
    missing = [asset_id for asset_id in asset_ids if asset_id not in by_id]
    if missing:
        raise MixcutAssetNotFound(details={"assetIds": missing})
    return [by_id[asset_id] for asset_id in asset_ids]


def _require_unclassified(rows: Sequence[MixcutAsset]) -> None:
    """只有未分类的素材能进 AI 分类：已有人工类别的素材不重复处理。"""
    classified = [row.id for row in rows if row.category_id]
    if classified:
        raise MixcutClassifyTaskInvalid(
            f"有 {len(classified)} 条素材已经有类别，AI 分类只处理未分类素材；"
            "请把它们从选中里去掉。首版不支持重新分类已有类别的素材",
            details={"assetIds": classified},
        )


async def _require_no_active_suggestion(
    session: AsyncSession, asset_ids: Sequence[str]
) -> None:
    """一条素材同一时间最多属于一条「待处理 / 运行中」建议。

    占用只看 `pending` / `running`：已有结论的 `succeeded` 不挡新任务（新任务会把
    它置为「已跳过」并保留历史），`failed` 则留给手动重试，不能因为一次失败就永久
    锁住这条素材。否则同一素材会被两个任务各收一次费，审核时也分不清该应用哪一条。
    """
    busy = list(
        await session.scalars(
            select(MixcutClassificationSuggestion.asset_id).where(
                MixcutClassificationSuggestion.asset_id.in_(list(asset_ids)),
                MixcutClassificationSuggestion.status.in_(
                    [str(status) for status in CLASSIFY_SUGGESTION_ACTIVE_STATUSES]
                ),
            )
        )
    )
    if busy:
        unique = list(dict.fromkeys(busy))
        # 只报条数、不报 id：引用 id 是 32 位十六进制，列在弹窗里对用户没有意义，
        # 具体是哪几条放在 details 里给排障和前端高亮用。
        raise MixcutClassifyTaskInvalid(
            f"有 {len(unique)} 条素材已经在另一次分类任务里，"
            "同一素材同时只能有一条待处理的建议；请等那次任务结束或取消后再发起",
            details={"assetIds": unique},
        )


async def _require_no_other_active_suggestion(
    session: AsyncSession, asset_id: str, suggestion_id: str
) -> None:
    """单条重试前再查一次素材占用：这条失败建议之外，不能还有别的活动建议。

    为什么重试也要查：`failed` 不占素材，所以「这条失败建议所属的素材」完全可能
    已经被另一次新任务（`pending` / `running`）接管。把这一行重置为 `pending`
    会撞上部分唯一索引（`status IN (pending,running)` 时 `asset_id` 唯一），
    数据库报 IntegrityError，接口就变成 500。这里先给出可读的 422；
    真正的并发窗口仍由提交时的索引兜底（见 `retry_suggestion`）。
    """
    busy = await session.scalar(
        select(MixcutClassificationSuggestion.id)
        .where(
            MixcutClassificationSuggestion.asset_id == asset_id,
            MixcutClassificationSuggestion.id != suggestion_id,
            MixcutClassificationSuggestion.status.in_(
                [str(status) for status in CLASSIFY_SUGGESTION_ACTIVE_STATUSES]
            ),
        )
        .limit(1)
    )
    if busy:
        raise MixcutClassifyTaskInvalid(
            "该素材已经在另一次分类任务里，同一素材同时只能有一条待处理的建议；"
            "请等那次任务结束或取消后再重试"
        )


async def _supersede_stale_suggestions(
    session: AsyncSession, asset_ids: Sequence[str]
) -> None:
    """新任务接管素材：旧的、已有结论但从未应用的 `succeeded` 建议置为「已跳过」。

    为什么不留着当候选：审核视图里一条素材出现两条候选建议，操作人无从选择，
    也分不清哪条的素材版本还对得上。历史仍然保留（状态改为 `skipped`、写清原因），
    「谁在什么时候用哪个模型判过什么」照样查得到。

    `failed` 不动：失败建议的正路是手动重试（ticket 03），把它一并跳过会让「重试」
    在发起新任务后失去对象；`applied` 更不能动（那是已经写进素材的事实）。

    接管会改变**旧任务**的 `succeeded_count`（从 succeeded 挪到 skipped），旧任务
    必须就地重算：否则它永远显示「成功 1」，而历史里那条建议早就是「已跳过」了。
    """
    if not asset_ids:
        return
    superseded_task_ids = list(
        dict.fromkeys(
            await session.scalars(
                select(MixcutClassificationSuggestion.task_id).where(
                    MixcutClassificationSuggestion.asset_id.in_(list(asset_ids)),
                    MixcutClassificationSuggestion.status
                    == str(ClassifySuggestionStatus.SUCCEEDED),
                )
            )
        )
    )
    if not superseded_task_ids:
        return
    await session.execute(
        update(MixcutClassificationSuggestion)
        .where(
            MixcutClassificationSuggestion.asset_id.in_(list(asset_ids)),
            MixcutClassificationSuggestion.status
            == str(ClassifySuggestionStatus.SUCCEEDED),
        )
        .values(
            status=str(ClassifySuggestionStatus.SKIPPED),
            error="该素材已由更新的分类任务接管，这条旧建议未应用，已跳过",
        )
    )
    # 同一个事务里重算旧任务汇总：接管与计数要么一起生效，要么一起回滚。
    for old_task_id in superseded_task_ids:
        await refresh_task_counts(session, old_task_id)


def _snapshot(state: ClassificationSettingsState) -> tuple[str, dict[str, Any]]:
    """把生效配置冻结成任务快照；返回 (平台模型 id, 快照)。"""
    settings = state.settings
    model = (settings.model or "").strip()
    if not model:
        raise MixcutClassifyTaskInvalid(
            "还没有配置用于素材分类的视频模型，请先在 LLM 配置页保存生产配置后再发起"
        )
    try:
        model = require_video_model(model, purpose="素材分类任务")
    except ValueError as exc:
        # 模型被删 / 能力被取消 / 供应商下线：文案来自 `infra.llm`，可直接展示。
        raise MixcutClassifyTaskInvalid(str(exc)) from exc
    fallback_model = ""
    fallback_raw = (settings.fallback_model or "").strip()
    if fallback_raw:
        try:
            fallback_model = require_video_model(
                fallback_raw, purpose="素材分类备用模型"
            )
        except ValueError as exc:
            # 备用模型是可选兜底：过期的备用模型不该挡住主模型可用的分类任务。
            logger.warning("素材分类备用模型不可用，已忽略：%s", str(exc)[:200])
            fallback_model = ""
        if fallback_model == model:
            fallback_model = ""
    return model, {
        "model": model,
        "fallback_model": fallback_model,
        "system_prompt": settings.system_prompt,
        "user_prompt_template": settings.user_prompt_template,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "timeout_sec": settings.timeout_sec,
        "budget_sec": settings.budget_sec,
        "extra_params": dict(settings.extra_params),
    }


async def _check_media(
    session: AsyncSession, actor: CurrentUser, rows: Sequence[MixcutAsset]
) -> None:
    """原片有效（active）、是视频、50MB / 30 秒内。

    与配置页测试共用 `classification` 里的同一组判断；这里只多做一件事：
    把「哪一条不满足」拼进文案，因为一次最多 50 条，用户需要知道去掉哪一条。
    不按资产库可读性拦截（2026-12-17 决策）。
    """
    lookup = get_library_lookup()
    library_ids = [row.library_asset_id for row in rows]
    refs = await lookup.get_many(session, library_ids)
    projections = {
        row.library_asset_id: row
        for row in (
            await session.scalars(
                select(MixcutAssetProjection).where(
                    MixcutAssetProjection.library_asset_id.in_(library_ids)
                )
            )
        ).all()
    }

    problems: list[str] = []
    for row in rows:
        ref = refs.get(row.library_asset_id)
        name = (ref.name if ref is not None else "") or row.library_asset_id
        if ref is None:
            problems.append(f"「{name}」原片已删除")
            continue
        try:
            require_video_asset(ref)
            check_video_limits(
                ref, material_duration_sec(ref, projections.get(row.library_asset_id))
            )
        except MixcutClassifyRejected as exc:
            problems.append(f"「{name}」{exc.message}")
    if problems:
        raise MixcutClassifyRejected(_problem_message("有素材不能用于分类", problems))


def _settings_out(snapshot: dict[str, Any]) -> MixcutClassifyTaskSettingsOut:
    return MixcutClassifyTaskSettingsOut(
        model=str(snapshot.get("model") or ""),
        fallback_model=str(snapshot.get("fallback_model") or ""),
        temperature=float(snapshot.get("temperature") or 0),
        max_tokens=int(snapshot.get("max_tokens") or 0),
        timeout_sec=float(snapshot.get("timeout_sec") or 0),
        budget_sec=float(snapshot.get("budget_sec") or 0),
        extra_params=dict(snapshot.get("extra_params") or {}),
    )


def _suggestion_out(
    row: MixcutClassificationSuggestion,
    *,
    include_raw: bool,
    names: Mapping[str, str],
) -> MixcutClassifySuggestionOut:
    return MixcutClassifySuggestionOut(
        id=row.id,
        asset_id=row.asset_id,
        library_asset_id=row.library_asset_id,
        position=row.position,
        status=row.status,
        category_id=row.category_id,
        tag_ids=list(row.tag_ids or []),
        confidence=row.confidence,
        reason=row.reason,
        error=row.error,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        total_tokens=row.total_tokens,
        elapsed_ms=row.elapsed_ms,
        asset_version=row.asset_version,
        applied_by=row.applied_by,
        # 应用人按**当前**昵称现取（与 usage 同一口径）；账号已删时留空，前端退回 id。
        applied_by_name=names.get(row.applied_by, "") if row.applied_by else "",
        applied_at=row.applied_at,
        applied_category_id=row.applied_category_id,
        applied_tag_ids=list(row.applied_tag_ids or []),
        raw_response=row.raw_response if include_raw else "",
    )


def _task_out(
    row: MixcutClassificationTask,
    suggestions: Sequence[MixcutClassificationSuggestion],
    *,
    include_raw: bool,
    names: Mapping[str, str],
) -> MixcutClassifyTaskOut:
    return MixcutClassifyTaskOut(
        id=row.id,
        status=row.status,
        created_by=row.created_by,
        created_by_name=names.get(row.created_by, ""),
        model=row.model,
        prompt_version=row.prompt_version,
        settings=_settings_out(row.settings or {}),
        total_count=row.total_count,
        succeeded_count=row.succeeded_count,
        failed_count=row.failed_count,
        # 跳过条数按传入的建议现算，不另存一列：它只用于展示「这几条已经定案、
        # 不会再有结论」，与逐条建议天然一致；存成列反而会多一个需要同步的计数。
        skipped_count=sum(
            1
            for item in suggestions
            if item.status == str(ClassifySuggestionStatus.SKIPPED)
        ),
        error=row.error,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        suggestions=[
            _suggestion_out(item, include_raw=include_raw, names=names)
            for item in suggestions
        ],
    )


async def _task_payload(
    session: AsyncSession,
    task: MixcutClassificationTask,
    suggestions: Sequence[MixcutClassificationSuggestion],
    *,
    include_raw: bool,
) -> MixcutClassifyTaskOut:
    """任务出参（含发起人/应用人显示名）。

    名字一次批量取：发起人 + 本任务里所有应用人，最多 11 个 id，一次查询足够；
    逐条现查会让一屏 50 条变成 50 个往返。名字只用于**展示**，不落库快照——
    账号改名后历史应显示当前昵称（与 usage 同一口径）。
    """
    names = await user_names(
        session,
        [task.created_by, *(item.applied_by for item in suggestions)],
    )
    return _task_out(task, suggestions, include_raw=include_raw, names=names)


# --------------------------------------------------------------------------- #
# 计数与入队（worker 也会用；放在这里是为了让「谁在写计数」只有一处）
# --------------------------------------------------------------------------- #
async def suggestion_counts(session: AsyncSession, task_id: str) -> dict[str, int]:
    """逐状态条数：进度与汇总的唯一来源。"""
    rows = (
        await session.execute(
            select(MixcutClassificationSuggestion.status, func.count())
            .where(MixcutClassificationSuggestion.task_id == task_id)
            .group_by(MixcutClassificationSuggestion.status)
        )
    ).all()
    return {str(status): int(count) for status, count in rows}


async def refresh_task_counts(session: AsyncSession, task_id: str) -> dict[str, int]:
    """按建议的真实状态重写任务汇总；返回逐状态条数。

    为什么每次重算而不是自增：取消、重试、失败隔离都会让「上一次的计数」变成
    谎言（重试把一条从 failed 挪回 pending），重算不会因为漏减一次就永久偏一位。
    `applied` 计入成功：应用只是建议的下一步，不是失败。
    """
    await session.flush()
    counts = await suggestion_counts(session, task_id)
    succeeded = counts.get(str(ClassifySuggestionStatus.SUCCEEDED), 0) + counts.get(
        str(ClassifySuggestionStatus.APPLIED), 0
    )
    failed = counts.get(str(ClassifySuggestionStatus.FAILED), 0)
    await session.execute(
        update(MixcutClassificationTask)
        .where(MixcutClassificationTask.id == task_id)
        .values(succeeded_count=succeeded, failed_count=failed)
        .execution_options(synchronize_session=False)
    )
    return counts


async def audit_suggestion_finish(
    *,
    actor_id: str | None,
    task_id: str,
    suggestion_id: str,
    asset_id: str,
    library_asset_id: str,
    status: str,
    error: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    elapsed_ms: int = 0,
) -> None:
    """逐条建议落定时的审计：素材、状态、错误/跳过原因与用量。

    只记事实字段，**不记正文**：模型的 `reason` / `raw_response` 与提示词全文都
    不进审计（它们已经在建议行/任务快照里）。`error` 同时承担「失败原因」与
    「跳过原因」两种语义，前端与对账都按这一列读。
    """
    await audit(
        "mixcut.classification.suggestion.finish",
        actor_id=actor_id,
        target_type="mixcut_classification_suggestion",
        target_id=suggestion_id,
        detail={
            "task_id": task_id,
            "asset_id": asset_id,
            "library_asset_id": library_asset_id,
            "status": status,
            "error": (error or "")[:300],
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "total_tokens": int(total_tokens or 0),
            "elapsed_ms": int(elapsed_ms or 0),
        },
    )


async def _enqueue_task(
    task_id: str, *, batch_index: int, budget_sec: float
) -> None:
    """按批次入队：键里带 `batchIndex`，同一批重复投递只保留一条 job。

    每个 job 只负责自己的 10 条区间（worker 按 `batchIndex` 取 position 窗口），
    所以 job 超时只按本批最多 `CLASSIFY_BATCH_SIZE` 条算，而不是总条数——总条数
    乘进单批超时会让每个 job 都占着几小时的时限。
    """
    await get_queue().enqueue(
        Job(
            name=CLASSIFY_JOB_NAME,
            payload={"taskId": task_id, "batchIndex": batch_index},
            idempotency_key=f"{CLASSIFY_JOB_NAME}:{task_id}:{batch_index}",
            max_attempts=1,
            timeout_sec=classify_job_timeout_sec(budget_sec, CLASSIFY_BATCH_SIZE),
        )
    )


async def _enqueue_retry(
    task_id: str, suggestion_id: str, *, budget_sec: float
) -> None:
    """单条重试入队：键里带建议 id，同一任务的不同重试不会互相顶掉。"""
    await get_queue().enqueue(
        Job(
            name=CLASSIFY_JOB_NAME,
            payload={"taskId": task_id, "suggestionId": suggestion_id},
            idempotency_key=f"{CLASSIFY_JOB_NAME}:{task_id}:{suggestion_id}",
            max_attempts=1,
            timeout_sec=classify_job_timeout_sec(budget_sec, 1),
        )
    )


async def _fail_enqueue(
    session: AsyncSession, task_id: str, message: str, *, actor_id: str | None = None
) -> None:
    """入队失败时的收尾：任务与未开始的建议一起判失败。

    为什么不能只把异常抛给调用方：任务已经落库，`queued` + `pending` 建议会挡住
    同一批素材的下一次发起（「已经在另一次分类任务里」），而这条任务永远不会有人
    执行——用户既没结果也没法重来。判失败后历史里留得下「排队失败」，素材立刻可
    重新发起。
    """
    active = [str(status) for status in CLASSIFY_TASK_ACTIVE_STATUSES]
    failed_rows = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationSuggestion)
            .where(
                MixcutClassificationSuggestion.task_id == task_id,
                MixcutClassificationSuggestion.status
                == str(ClassifySuggestionStatus.PENDING),
            )
            .values(status=str(ClassifySuggestionStatus.FAILED), error=message)
            # 审计跟着这次 UPDATE 真正命中的行走：先 SELECT 再 UPDATE 时，中间被
            # worker 认领成 `running` 的那条不会被判失败，却会被报成「失败」。
            .returning(*_SUGGESTION_AUDIT_COLUMNS)
            .execution_options(synchronize_session=False)
        ),
    ).all()
    await refresh_task_counts(session, task_id)
    await session.execute(
        update(MixcutClassificationTask)
        .where(
            MixcutClassificationTask.id == task_id,
            MixcutClassificationTask.status.in_(active),
        )
        .values(
            status=str(ClassifyTaskStatus.FAILED),
            error=message,
            finished_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    for row in failed_rows:
        await audit_suggestion_finish(
            actor_id=actor_id,
            task_id=row.task_id,
            suggestion_id=row.id,
            asset_id=row.asset_id,
            library_asset_id=row.library_asset_id,
            status=str(ClassifySuggestionStatus.FAILED),
            error=message,
        )


async def create_task(
    session: AsyncSession,
    actor: CurrentUser,
    asset_ids: Sequence[str],
) -> MixcutClassifyTaskOut:
    """建任务 + 逐条建议占位；状态 `queued`，并向队列投一条 `mixcut.classify`。"""
    wanted = _normalize_ids(asset_ids)
    rows = await _load_references(session, wanted)
    _require_unclassified(rows)
    await _require_no_active_suggestion(session, wanted)
    model, snapshot = _snapshot(await read_classification_settings(session))
    await _check_media(session, actor, rows)

    # 所有校验都通过之后才动旧建议：校验失败的请求不该把别人的历史改掉。
    await _supersede_stale_suggestions(session, wanted)

    task = MixcutClassificationTask(
        created_by=actor.id,
        status=str(ClassifyTaskStatus.QUEUED),
        model=model,
        prompt_version=CLASSIFICATION_PROMPT_VERSION,
        settings=snapshot,
        total_count=len(rows),
    )
    session.add(task)
    await session.flush()
    for position, row in enumerate(rows):
        session.add(
            MixcutClassificationSuggestion(
                task_id=task.id,
                asset_id=row.id,
                library_asset_id=row.library_asset_id,
                # 任务内顺序 = 用户勾选顺序；读取按它排序。
                position=position,
                status=str(ClassifySuggestionStatus.PENDING),
                # 发起时的素材分类版本：应用时用它判断素材是否已被人工改过。
                asset_version=row.classification_version,
            )
        )
    try:
        await session.commit()
    except IntegrityError as exc:
        # 部分唯一索引兜底：另一个请求在我们「查无占用」之后、提交之前插入了同一
        # 素材的 pending 建议。回滚整笔（任务行也不能留下），按同一种 422 报出去。
        await session.rollback()
        raise MixcutClassifyTaskInvalid(
            "有素材刚刚被另一次分类任务占用，已经在另一次分类任务里；"
            "同一素材同时只能有一条待处理的建议，请刷新后重试"
        ) from exc

    # 任务行先提交、再入队（与 `mixcut.render` 同一顺序）：worker 接手时第一件事
    # 就是按 id 重读任务状态，取消与重复投递都在那里判断。一次选择最多 50 条，
    # 这里按 `CLASSIFY_BATCH_SIZE` 拆成多个 job（50 → 5 个），每个 job 只处理自己
    # 的 position 区间。`max_attempts=1`：job 失败就是失败，**不能靠队列自动重跑
    # 整批**——那等于把已经付过的调用再花一遍；失败的单条走显式重试接口。
    # 任一批入队失败都走 `_fail_enqueue`：任务落库后不能停在 queued 挡住素材。
    batch_count = -(-len(rows) // CLASSIFY_BATCH_SIZE)
    try:
        for batch_index in range(batch_count):
            await _enqueue_task(
                task.id,
                batch_index=batch_index,
                budget_sec=float(snapshot.get("budget_sec") or 0),
            )
    except Exception:
        # 队列不可用：任务已经落库，不能留一个永远排队、还挡住这批素材的任务。
        logger.exception("分类任务入队失败 task=%s", task.id)
        await _fail_enqueue(
            session, task.id, "分类任务排队失败，请重新发起", actor_id=actor.id
        )
        raise

    # 审计只记「谁、用哪个模型、几版提示词、多少条」：视频正文与提示词全文都不进来，
    # 它们已经在任务快照里，长期保留的审计表不需要第二份。
    await audit(
        "mixcut.classification.task.create",
        actor_id=actor.id,
        target_type="mixcut_classification_task",
        target_id=task.id,
        detail={
            "model": model,
            "prompt_version": CLASSIFICATION_PROMPT_VERSION,
            "asset_count": len(rows),
        },
    )
    suggestions = list(
        await session.scalars(
            select(MixcutClassificationSuggestion)
            .where(MixcutClassificationSuggestion.task_id == task.id)
            .order_by(
                MixcutClassificationSuggestion.position,
                MixcutClassificationSuggestion.id,
            )
        )
    )
    return await _task_payload(session, task, suggestions, include_raw=False)


async def get_task(
    session: AsyncSession, task_id: str, *, include_raw: bool = False
) -> MixcutClassifyTaskOut:
    """任务 + 逐条建议。

    `include_raw=False` 时不返回模型原始回复：一屏 50 条、每条几百到几千字，
    常态读取不需要它；要定位解析问题时再带 `includeRaw=true` 读一次。

    详情本身就是审计入口：谁（`createdByName`）、何时（`createdAt`/`appliedAt`）、
    什么模型与提示词版本（`model`/`promptVersion`）、对哪条素材建议了什么
    （`assetId` + `categoryId`/`tagIds`/`reason`）、实际写了什么
    （`appliedCategoryId`/`appliedTagIds`/`appliedBy(Name)`）、为什么跳过
    （`error`）以及用量/耗时（`*Tokens`/`elapsedMs`）。快照里的 system prompt
    与原始视频正文**不出参**：前者在 LLM 配置页，后者从不落库。
    """
    task = await session.get(MixcutClassificationTask, task_id)
    if task is None:
        raise MixcutClassifyTaskNotFound()
    suggestions = list(
        await session.scalars(
            select(MixcutClassificationSuggestion)
            .where(MixcutClassificationSuggestion.task_id == task.id)
            .order_by(
                MixcutClassificationSuggestion.position,
                MixcutClassificationSuggestion.id,
            )
        )
    )
    return await _task_payload(session, task, suggestions, include_raw=include_raw)


async def list_tasks(
    session: AsyncSession, params: PageParams
) -> Page[MixcutClassifyTaskSummaryOut]:
    """任务历史：按发起时间倒序分页，只回汇总，不带逐条建议。

    为什么**不按人过滤**：分类结果一直是共享的（详情接口对 `mixcut:asset:read`
    开放，第三方能读别人的任务）。历史列表若只看本人，「别人发起、我刚看过的那条」
    就在历史里消失了；同一条可见性规则只在一个入口生效，比两套口径更难解释。

    计数口径与详情一致：`succeeded_count` 含已应用，`skipped_count` 按建议真实
    状态现算（取消时未开始、应用时素材已被人工处理/明确不采纳）。跳过条数用
    **一次分组查询**取整页，不逐行 COUNT——它只是列表上的一行小字，不该按行
    变成一页 N 次往返。
    """
    total = int(
        await session.scalar(select(func.count()).select_from(MixcutClassificationTask))
        or 0
    )
    rows = list(
        await session.scalars(
            select(MixcutClassificationTask)
            # 同一微秒内建的两条任务用 id 兜底排序：翻页需要一个稳定顺序，
            # 否则「按 created_at 排」在打平时可能重复或漏行。
            # 索引现状：`created_at` 只有单列索引，倒序可取，`id` 仅用于打平兜底。
            # 更贴合分页的是 (created_at, id) 复合索引，但改索引要走迁移并在真实
            # PG 上验升级/回退，留给 5b——本任务不偷偷加。
            .order_by(
                MixcutClassificationTask.created_at.desc(),
                MixcutClassificationTask.id.desc(),
            )
            .offset(params.offset)
            .limit(params.limit)
        )
    )
    if not rows:
        return Page.create([], total, params)

    task_ids = [row.id for row in rows]
    skipped = {
        str(task_id): int(count)
        for task_id, count in (
            await session.execute(
                select(MixcutClassificationSuggestion.task_id, func.count())
                .where(
                    MixcutClassificationSuggestion.task_id.in_(task_ids),
                    MixcutClassificationSuggestion.status
                    == str(ClassifySuggestionStatus.SKIPPED),
                )
                .group_by(MixcutClassificationSuggestion.task_id)
            )
        ).all()
    }
    names = await user_names(session, [row.created_by for row in rows])
    items = [
        MixcutClassifyTaskSummaryOut(
            id=row.id,
            status=row.status,
            created_by=row.created_by,
            created_by_name=names.get(row.created_by, ""),
            model=row.model,
            prompt_version=row.prompt_version,
            total_count=row.total_count,
            succeeded_count=row.succeeded_count,
            failed_count=row.failed_count,
            skipped_count=skipped.get(row.id, 0),
            error=row.error,
            created_at=row.created_at,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )
        for row in rows
    ]
    return Page.create(items, total, params)


#: 取消报错里用的中文状态名；与 `ClassifyTaskStatus` 一一对应，漏一个就退回原值。
_STATUS_LABELS: dict[str, str] = {
    str(ClassifyTaskStatus.QUEUED): "排队中",
    str(ClassifyTaskStatus.RUNNING): "运行中",
    str(ClassifyTaskStatus.COMPLETED): "完成",
    str(ClassifyTaskStatus.CANCELLED): "取消",
    str(ClassifyTaskStatus.FAILED): "失败",
}


async def cancel_task(
    session: AsyncSession, actor: CurrentUser, task_id: str
) -> MixcutClassifyTaskOut:
    """把任务标记为取消；还没开始的建议置为「已跳过」。

    不在这里停掉任何请求（本层没有请求）：执行方每取下一条前重读任务状态，
    看到 `cancelled` 就收工；在途那一条的结论由它自己落库，但不得自动应用。
    """
    task = await session.get(MixcutClassificationTask, task_id)
    if task is None:
        raise MixcutClassifyTaskNotFound()
    if task.status not in CLASSIFY_TASK_ACTIVE_STATUSES:
        raise MixcutClassifyTaskState(
            f"任务已经是「{_STATUS_LABELS.get(task.status, task.status)}」，不能再取消"
        )

    task.status = str(ClassifyTaskStatus.CANCELLED)
    task.finished_at = utcnow()
    skip_reason = "任务已取消，这条素材没有开始处理"
    skipped = cast(
        CursorResult[Any],
        await session.execute(
            update(MixcutClassificationSuggestion)
            .where(
                MixcutClassificationSuggestion.task_id == task.id,
                MixcutClassificationSuggestion.status
                == str(ClassifySuggestionStatus.PENDING),
            )
            .values(
                status=str(ClassifySuggestionStatus.SKIPPED),
                error=skip_reason,
            )
            # 审计跟着这次 UPDATE 真正命中的行走：先 SELECT 再 UPDATE 时，中间被
            # worker 认领成 `running` 的那条不会被跳过（在途请求照跑），却被报成
            # 「已跳过」——审计与建议行就对不上了。
            .returning(*_SUGGESTION_AUDIT_COLUMNS)
            .execution_options(synchronize_session=False)
        ),
    )
    skipped_rows = skipped.all()
    await session.commit()

    await audit(
        "mixcut.classification.task.cancel",
        actor_id=actor.id,
        target_type="mixcut_classification_task",
        target_id=task.id,
        detail={
            "model": task.model,
            "skipped": len(skipped_rows),
            "total_count": task.total_count,
        },
    )
    for row in skipped_rows:
        await audit_suggestion_finish(
            actor_id=actor.id,
            task_id=row.task_id,
            suggestion_id=row.id,
            asset_id=row.asset_id,
            library_asset_id=row.library_asset_id,
            status=str(ClassifySuggestionStatus.SKIPPED),
            error=skip_reason,
        )
    return await get_task(session, task.id)


#: 重试报错里用的中文建议状态名；与 `ClassifySuggestionStatus` 一一对应。
_SUGGESTION_LABELS: dict[str, str] = {
    str(ClassifySuggestionStatus.PENDING): "待处理",
    str(ClassifySuggestionStatus.RUNNING): "运行中",
    str(ClassifySuggestionStatus.SUCCEEDED): "已完成",
    str(ClassifySuggestionStatus.FAILED): "失败",
    str(ClassifySuggestionStatus.APPLIED): "已应用",
    str(ClassifySuggestionStatus.SKIPPED): "已跳过",
}


async def retry_suggestion(
    session: AsyncSession, actor: CurrentUser, task_id: str, suggestion_id: str
) -> MixcutClassifyTaskOut:
    """手动重试**一条**失败建议：重置这一行、任务退回 `running`、投一条单条 job。

    为什么锁任务行：两个「重试」同时进来会各投一条 job，同一任务里就有两条付费
    调用并发跑（违背「串行」）。行锁 + 锁内再判状态让第二个请求看到 `running` 后
    422；SQLite 单写者本来就串行，会静默忽略 `FOR UPDATE`（与 `create_task` 同一
    约定）。已经发出去的那次失败请求不会被自动重发，重试只由这里显式触发。
    """
    task = await session.scalar(
        select(MixcutClassificationTask)
        .where(MixcutClassificationTask.id == task_id)
        .with_for_update()
    )
    if task is None:
        raise MixcutClassifyTaskNotFound()
    if task.status in CLASSIFY_TASK_ACTIVE_STATUSES:
        raise MixcutClassifyTaskState(
            f"任务当前是「{_STATUS_LABELS.get(task.status, task.status)}」，"
            "请等这一批结束后再重试单条素材"
        )
    if task.status == str(ClassifyTaskStatus.CANCELLED):
        # 取消是用户的「止损」决定：单条重试会把任务重新拉回 running，等于撤销它。
        raise MixcutClassifyTaskState(
            "任务已取消，不能再重试单条素材；如需重判请重新发起分类"
        )

    suggestion = await session.get(MixcutClassificationSuggestion, suggestion_id)
    if suggestion is None or suggestion.task_id != task.id:
        # 没有 404 号段可用（本模块 404 的 seq 已满），用 422 并说清是「不属于」。
        raise MixcutClassifyTaskInvalid("这条建议不存在或不属于该分类任务，请刷新后重试")
    if suggestion.status != str(ClassifySuggestionStatus.FAILED):
        raise MixcutClassifyTaskState(
            f"这条建议当前是「"
            f"{_SUGGESTION_LABELS.get(suggestion.status, suggestion.status)}」，"
            "只有失败的素材可以重试"
        )

    # 素材可能已经被人工分类：再花钱判一次没有意义，也不会被应用。
    row = await session.get(MixcutAsset, suggestion.asset_id)
    if row is None:
        raise MixcutAssetNotFound(details={"assetIds": [suggestion.asset_id]})
    if row.category_id:
        raise MixcutClassifyTaskState(
            "素材已经有类别，不需要再重试 AI 分类；首版不支持重新分类已有类别的素材"
        )

    # 失败建议不占素材：这条素材可能已经被新任务接管。重置为 pending 会撞上
    # 部分唯一索引（pending/running 时 asset_id 唯一），所以先给 422、提交时再兜底。
    await _require_no_other_active_suggestion(session, suggestion.asset_id, suggestion.id)

    previous_error = suggestion.error
    previous_total_tokens = suggestion.total_tokens
    # 先取值：下面会让任务实例过期（见 `session.expire`），过期属性在异步会话里
    # 不能再惰性加载。
    budget_sec = float((task.settings or {}).get("budget_sec") or 0)
    model = task.model

    suggestion.status = str(ClassifySuggestionStatus.PENDING)
    suggestion.category_id = None
    suggestion.tag_ids = []
    suggestion.confidence = None
    suggestion.reason = ""
    suggestion.raw_response = ""
    suggestion.error = ""
    # token 与耗时不清零：这一行记录的是一条素材分类的累计花费（含已计费的失败尝试）。
    task.status = str(ClassifyTaskStatus.RUNNING)
    task.finished_at = None
    task.error = ""
    try:
        await refresh_task_counts(session, task.id)
        await session.commit()
    except IntegrityError as exc:
        # 并发窗口：预检之后、提交之前，另一次任务给同一素材插入了活动建议。
        # 整笔回滚（任务状态与建议状态都别留下半成品），按同一种 422 报出去。
        await session.rollback()
        raise MixcutClassifyTaskInvalid(
            "该素材刚刚被另一次分类任务占用，已经在另一次分类任务里；"
            "同一素材同时只能有一条待处理的建议，请刷新后重试"
        ) from exc

    # 入队失败同上：这一条会卡在 pending、任务停在 running，谁也执行不了它。
    try:
        await _enqueue_retry(task_id, suggestion.id, budget_sec=budget_sec)
    except Exception:
        logger.exception(
            "分类重试入队失败 task=%s suggestion=%s", task_id, suggestion.id
        )
        await _fail_enqueue(
            session, task_id, "分类重试排队失败，请稍后再试", actor_id=actor.id
        )
        raise

    await audit(
        "mixcut.classification.suggestion.retry",
        actor_id=actor.id,
        target_type="mixcut_classification_suggestion",
        target_id=suggestion.id,
        detail={
            "task_id": task_id,
            "model": model,
            "previous_error": previous_error[:300],
            "previous_total_tokens": previous_total_tokens,
        },
    )
    # 汇总是用 Core UPDATE 写的，身份映射里那份还是旧值：丢弃后再读一次，
    # 否则返回的仍是「重试前」的失败条数。
    session.expire(task)
    return await get_task(session, task_id)


# --------------------------------------------------------------------------- #
# 审核与应用：把人工确认后的类别/标签原子写进素材
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class _ApplyItem:
    """一次应用请求里的一条：建议 id + 人工编辑后的类别/标签。"""

    suggestion_id: str
    category_id: str | None
    tag_ids: tuple[str, ...]


#: 建议当前状态不能应用时的固定文案。`succeeded` 不在这里：它才可应用，
#: 冲突由素材侧判断。漏掉的状态退回带中文状态名的通用文案。
_NOT_APPLICABLE_REASONS: dict[str, str] = {
    str(ClassifySuggestionStatus.APPLIED): "这条建议已经应用过，未重复写入",
    str(ClassifySuggestionStatus.SKIPPED): "这条建议已经跳过，未应用",
    str(ClassifySuggestionStatus.PENDING): "这条素材还没有分类结果，不能应用",
    str(ClassifySuggestionStatus.RUNNING): "这条素材还在分类中，不能应用",
    str(ClassifySuggestionStatus.FAILED): "这条素材分类失败，不能应用；请重新发起或重试",
}


def _normalize_apply_items(payload: MixcutClassifyApplyIn) -> list[_ApplyItem]:
    """校验请求形状：1–50 条、建议 id 非空且不重复、类别空白归一为空。

    与发起任务同一批上限（一次选择/应用最多 50 条）：apply 不调用模型，可以一次
    提交整批建议；重复建议直接拒绝而不是静默去重，同一行写两次会让「应用了几条」
    与实际不一致。
    """
    items = payload.items
    if not items:
        raise MixcutClassifyTaskInvalid("请至少选择一条要应用的建议")
    if len(items) > MAX_CLASSIFY_SELECTION_SIZE:
        raise MixcutClassifyTaskInvalid(
            f"一次最多应用 {MAX_CLASSIFY_SELECTION_SIZE} 条建议，当前提交了 {len(items)} 条"
        )
    normalized: list[_ApplyItem] = []
    seen: set[str] = set()
    for item in items:
        suggestion_id = item.suggestion_id.strip()
        if not suggestion_id:
            raise MixcutClassifyTaskInvalid("建议 id 不能为空，请刷新结果后重试")
        if suggestion_id in seen:
            raise MixcutClassifyTaskInvalid("同一条建议不能在一次应用里重复出现，请去掉重复项")
        seen.add(suggestion_id)
        category_id = (item.category_id or "").strip() or None
        # 标签去重但保序：标签行有唯一约束，重复会让整笔写入失败。
        tag_ids = tuple(
            dict.fromkeys(tag.strip() for tag in item.tag_ids if tag and tag.strip())
        )
        normalized.append(
            _ApplyItem(
                suggestion_id=suggestion_id,
                category_id=category_id,
                tag_ids=tag_ids,
            )
        )
    return normalized


async def _load_apply_context(
    session: AsyncSession, task_id: str, wanted: Sequence[_ApplyItem]
) -> tuple[
    MixcutClassificationTask,
    dict[str, MixcutClassificationSuggestion],
    dict[str, MixcutAsset],
]:
    """锁住要写的素材与建议，返回锁内读到的最新状态。

    锁顺序刻意与 `create_task` 一致（**先素材、后任务**，素材按 id 排序）：两个
    批次交叉勾选时不会互相等成死锁。建议行也在锁内重读一次：预检后、提交前可能
    已经有人应用过同一条，必须按最新状态决定是写还是跳过。

    SQLite 没有行锁但单写者本来就串行，SQLAlchemy 会静默忽略 `FOR UPDATE`
    （与 `create_task` 同一约定）。
    """
    task = await session.get(MixcutClassificationTask, task_id)
    if task is None:
        raise MixcutClassifyTaskNotFound()
    # 先按当前状态便宜地拦一次（不建锁、不读建议）；锁内还会按最新状态再拦一次。
    _require_settled_task(task)

    wanted_ids = [item.suggestion_id for item in wanted]
    initial = list(
        await session.scalars(
            select(MixcutClassificationSuggestion).where(
                MixcutClassificationSuggestion.id.in_(wanted_ids)
            )
        )
    )
    initial_by_id = {row.id: row for row in initial}
    missing = [suggestion_id for suggestion_id in wanted_ids if suggestion_id not in initial_by_id]
    if missing:
        # 没有 404 号段可用（本模块 404 的 seq 已满），与单条重试同一口径。
        raise MixcutClassifyTaskInvalid("有建议不存在，请刷新分类结果后重试")
    foreign = [
        suggestion_id
        for suggestion_id in wanted_ids
        if initial_by_id[suggestion_id].task_id != task.id
    ]
    if foreign:
        raise MixcutClassifyTaskInvalid("有建议不属于该分类任务，请刷新分类结果后重试")

    asset_ids = [initial_by_id[suggestion_id].asset_id for suggestion_id in wanted_ids]
    assets = list(
        await session.scalars(
            select(MixcutAsset)
            .where(MixcutAsset.id.in_(asset_ids))
            .order_by(MixcutAsset.id)
            .with_for_update()
        )
    )
    asset_by_id = {row.id: row for row in assets}

    # 素材锁之后才锁任务（与 `create_task` 同一顺序）；重读一次拿最新状态，
    # 顺带把并发的 `refresh_task_counts` 排到我们后面。
    locked_task = await session.scalar(
        select(MixcutClassificationTask)
        .where(MixcutClassificationTask.id == task.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked_task is None:  # 并发删除：历史任务本不该消失，按不存在处理
        raise MixcutClassifyTaskNotFound()
    # 锁内重读的最新状态：拿到锁之前任务可能刚好被重新排队/重试回 `running`，
    # 那时写入会和工作线程抢同一批素材。
    _require_settled_task(locked_task)

    locked_suggestions = list(
        await session.scalars(
            select(MixcutClassificationSuggestion)
            .where(MixcutClassificationSuggestion.id.in_(wanted_ids))
            .order_by(MixcutClassificationSuggestion.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    suggestion_by_id = {row.id: row for row in locked_suggestions}
    return locked_task, suggestion_by_id, asset_by_id


async def _load_apply_taxonomy(
    session: AsyncSession, wanted: Sequence[_ApplyItem]
) -> tuple[set[str], dict[str, str]]:
    """一次读出请求里出现的类别与标签，返回 (类别 id 集合, 标签→类别)。"""
    category_ids = {item.category_id for item in wanted if item.category_id}
    tag_ids = {tag_id for item in wanted for tag_id in item.tag_ids}
    known_categories: set[str] = set()
    if category_ids:
        known_categories = set(
            await session.scalars(
                select(MixcutCategory.id).where(MixcutCategory.id.in_(category_ids))
            )
        )
    tag_category: dict[str, str] = {}
    if tag_ids:
        tag_category = {
            str(tag_id): str(category_id)
            for tag_id, category_id in (
                await session.execute(
                    select(MixcutTag.id, MixcutTag.category_id).where(
                        MixcutTag.id.in_(tag_ids)
                    )
                )
            ).all()
        }
    return known_categories, tag_category


@dataclass(frozen=True, slots=True)
class _ApplyBlock:
    """一条建议这次为什么没写进素材，以及这条建议是否就此定案。

    `settles=True`：这是**终局判断**——素材已经被人工分类/删除，或操作人明确
    不采纳。建议落成 `skipped`，不再允许重试；
    `settles=False`：只是这次提交的内容不合法（类别/标签不存在、素材版本已变
    但仍未分类）。建议保持 `succeeded`，改对之后再提交一次即可；把这类失败也
    记成 `skipped` 会让「一次手滑选错类别」变成不可挽回的定案。
    """

    reason: str
    settles: bool


def _require_settled_task(task: MixcutClassificationTask) -> None:
    """只有任务走到终态才允许应用建议。

    排队/运行时工作线程正在逐条落结论，审核弹窗也不该在这个阶段出现；此时允许
    应用会让「应用」和「在途结果」抢同一批素材，计数与审计都难说清。
    """
    active = {str(status) for status in CLASSIFY_TASK_ACTIVE_STATUSES}
    if task.status in active:
        raise MixcutClassifyTaskState(
            f"任务还是「{_STATUS_LABELS.get(task.status, task.status)}」，"
            "请等分类结束后再审核并应用"
        )


def _blocking_reason(
    *,
    suggestion: MixcutClassificationSuggestion,
    asset: MixcutAsset | None,
    item: _ApplyItem,
    known_categories: set[str],
    tag_category: dict[str, str],
) -> _ApplyBlock | None:
    """这条建议为什么不能应用；None = 可以写。

    顺序就是优先级：建议状态 → 素材是否还在/是否已被人工分类 → 是否明确跳过
    （类别留空）→ 素材版本 → 类别是否存在 → 标签是否属于该类别。素材侧的冲突
    排在「没有选择类别」之前：素材都被删了/早就有类别了，「你没选类别」就不再
    是事实，说了反而误导。所有拒绝都只影响这一条，不抛异常。
    """
    if suggestion.status != str(ClassifySuggestionStatus.SUCCEEDED):
        return _ApplyBlock(
            reason=_NOT_APPLICABLE_REASONS.get(
                suggestion.status,
                f"建议当前是「"
                f"{_SUGGESTION_LABELS.get(suggestion.status, suggestion.status)}」，"
                "不能应用",
            ),
            # 已经应用/已跳过/失败/在跑：状态本身就是事实，这次既不写也不改。
            settles=False,
        )
    if asset is None:
        return _ApplyBlock(reason="素材已被删除，未应用", settles=True)
    if asset.category_id:
        return _ApplyBlock(
            reason="素材已经有类别，可能已被人工处理，未覆盖人工结果",
            settles=True,
        )
    if not item.category_id:
        return _ApplyBlock(reason="没有选择类别，素材保持未分类", settles=True)
    if asset.classification_version != suggestion.asset_version:
        return _ApplyBlock(
            reason="素材分类状态已变化（可能已被人工处理），未应用；请按素材当前状态重新发起分类",
            settles=False,
        )
    if item.category_id not in known_categories:
        return _ApplyBlock(reason="类别不存在，可能已被删除，未应用", settles=False)
    unknown = [tag_id for tag_id in item.tag_ids if tag_id not in tag_category]
    if unknown:
        return _ApplyBlock(reason="有标签不存在，可能已被删除，未应用", settles=False)
    mismatched = [
        tag_id
        for tag_id in item.tag_ids
        if tag_category[tag_id] != item.category_id
    ]
    if mismatched:
        return _ApplyBlock(reason="标签不属于所选类别，未应用", settles=False)
    return None


async def apply_suggestions(
    session: AsyncSession,
    actor: CurrentUser,
    task_id: str,
    payload: MixcutClassifyApplyIn,
) -> MixcutClassifyApplyOut:
    """应用一批人工编辑后的建议：能写的原子写入，不能写的逐条跳过并说明原因。

    ## 何时允许

    只有任务走到终态（完成/取消/失败）才允许应用；排队/运行中直接 422，不写
    任何东西——工作线程正在落结论，此时写入会让两条路径抢同一批素材。

    ## 原子性

    一条建议的「类别 + 标签 + 版本 + 建议状态」在同一个事务里写；批内某条冲突只
    把这一条置为「已跳过」，其余照常提交。整批不回滚：审核弹窗里一条人工刚处理过
    的素材不该让另外九条作废。

    ## 不覆盖人工结果

    应用前锁素材行并重读：只有**仍未分类**且 `classification_version` 与发起快照
    一致时才写。人工改过类别/标签（即使又清空）版本都会前进，因此不会被 AI 覆盖。

    ## 跳过 ≠ 定案

    素材已被人工分类/删除、操作人明确不采纳（类别留空）才是终局：建议置
    `skipped`。类别或标签不存在、素材版本已变但仍未分类属于**这次提交不合法**，
    建议保持 `succeeded`，只在结果与审计里报原因，改对后可再次应用。

    ## 计数

    `applied` 计入任务成功数（与 worker 的 `succeeded` 一样）；结果里的 `skipped`
    是**这次请求**没写成的条数（含校验失败），任务汇总里的 `skipped_count` 是
    建议里真正定案为 `skipped` 的条数，两者口径不同、都要保留。
    """
    wanted = _normalize_apply_items(payload)
    task, suggestion_by_id, asset_by_id = await _load_apply_context(
        session, task_id, wanted
    )
    known_categories, tag_category = await _load_apply_taxonomy(session, wanted)

    applied = 0
    skipped = 0
    results: list[MixcutClassifyApplyResultOut] = []
    #: (suggestion, 结果状态, 实际写入类别, 实际写入标签, 跳过原因, 版本前/后)
    audit_rows: list[
        tuple[
            MixcutClassificationSuggestion,
            str,
            str | None,
            list[str],
            str,
            int | None,
            int | None,
        ]
    ] = []

    for item in wanted:
        suggestion = suggestion_by_id[item.suggestion_id]
        asset = asset_by_id.get(suggestion.asset_id)
        block = _blocking_reason(
            suggestion=suggestion,
            asset=asset,
            item=item,
            known_categories=known_categories,
            tag_category=tag_category,
        )
        if block is not None:
            # 只有「终局判断」才把建议落成 skipped（素材已被人工处理/删除、明确
            # 不采纳）；类别/标签写错、素材版本已变这类校验失败不改建议状态，
            # 建议仍是 succeeded，用户改对之后再应用一次就行。
            if block.settles and suggestion.status == str(
                ClassifySuggestionStatus.SUCCEEDED
            ):
                suggestion.status = str(ClassifySuggestionStatus.SKIPPED)
                suggestion.error = block.reason
            skipped += 1
            results.append(
                MixcutClassifyApplyResultOut(
                    suggestion_id=suggestion.id,
                    asset_id=suggestion.asset_id,
                    status=str(ClassifyApplyOutcome.SKIPPED),
                    reason=block.reason,
                )
            )
            audit_rows.append(
                (
                    suggestion,
                    str(ClassifyApplyOutcome.SKIPPED),
                    None,
                    [],
                    block.reason,
                    None,
                    None,
                )
            )
            continue

        # 走到这里 `_blocking_reason` 已保证：asset 非空、未分类、版本一致、
        # 类别存在、标签都属于该类别。
        assert asset is not None and item.category_id is not None
        previous_version = int(asset.classification_version or 0)
        # 未分类素材本来不该有标签；先清空再写，保证「最终标签 = 本次应用结果」。
        await session.execute(
            delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id == asset.id)
        )
        asset.category_id = item.category_id
        asset.classification_version = previous_version + 1
        for tag_id in item.tag_ids:
            session.add(MixcutAssetTag(mixcut_asset_id=asset.id, tag_id=tag_id))

        suggestion.status = str(ClassifySuggestionStatus.APPLIED)
        suggestion.applied_by = actor.id
        suggestion.applied_at = utcnow()
        suggestion.applied_category_id = item.category_id
        suggestion.applied_tag_ids = list(item.tag_ids)
        suggestion.error = ""
        applied += 1
        written_tags = list(item.tag_ids)
        results.append(
            MixcutClassifyApplyResultOut(
                suggestion_id=suggestion.id,
                asset_id=suggestion.asset_id,
                status=str(ClassifyApplyOutcome.APPLIED),
                category_id=item.category_id,
                tag_ids=written_tags,
            )
        )
        audit_rows.append(
            (
                suggestion,
                str(ClassifyApplyOutcome.APPLIED),
                item.category_id,
                written_tags,
                "",
                previous_version,
                previous_version + 1,
            )
        )

    # 建议状态变了，任务汇总必须同步：`applied` 计入成功，跳过的从成功挪走。
    await refresh_task_counts(session, task.id)
    await session.commit()

    # 汇总是 Core UPDATE 写的，身份映射里那份还是旧值；丢弃后重读一次。
    session.expire(task)
    task_out = await get_task(session, task_id)

    # 审计只记动作与结果（谁、哪条素材、实际写了什么、为什么跳过），不记模型
    # 正文或提示词：它们已经在建议行与任务快照里，长期保留的审计不需要第二份。
    for (
        suggestion,
        outcome,
        written_category,
        written_tags,
        reason,
        version_before,
        version_after,
    ) in audit_rows:
        await audit(
            "mixcut.classification.suggestion.apply",
            actor_id=actor.id,
            target_type="mixcut_classification_suggestion",
            target_id=suggestion.id,
            detail={
                "task_id": task_out.id,
                "asset_id": suggestion.asset_id,
                "library_asset_id": suggestion.library_asset_id,
                "status": outcome,
                "applied_category_id": written_category,
                "applied_tag_ids": written_tags,
                "reason": reason[:300],
                "asset_version_before": version_before,
                "asset_version_after": version_after,
            },
        )
    await audit(
        "mixcut.classification.task.apply",
        actor_id=actor.id,
        target_type="mixcut_classification_task",
        target_id=task_out.id,
        detail={
            "model": task_out.model,
            "applied": applied,
            "skipped": skipped,
            "total_count": task_out.total_count,
        },
    )

    return MixcutClassifyApplyOut(
        applied=applied,
        skipped=skipped,
        results=results,
        task=task_out,
    )


__all__ = [
    "apply_suggestions",
    "audit_suggestion_finish",
    "cancel_task",
    "create_task",
    "get_task",
    "list_tasks",
    "refresh_task_counts",
    "retry_suggestion",
    "suggestion_counts",
]
