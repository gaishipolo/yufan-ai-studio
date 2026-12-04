"""AI 分类任务：发起、读取、取消。

这一层**不调用模型**，也**不写素材**：它把「一次批量分类运行」这件事本身落库
（任务 + 逐条建议占位），真正的串行调用在后面那张工单（worker）里做，审核与
应用在更后面。分开的理由是**钱**：发起一次错误的批量 = 立刻产生 N 次付费调用，
而这几条校验（未分类、1–10 条、视频、50MB / 30 秒、视频模型）必须比任何一次
请求都早失败。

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

from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.context import CurrentUser
from core.ports.library_lookup import get_library_lookup
from db.base import utcnow
from modules.mixcut.classification import (
    CLASSIFICATION_PROMPT_VERSION,
    check_video_limits,
    material_duration_sec,
    require_video_asset,
)
from modules.mixcut.classification_config import (
    MAX_CLASSIFY_BATCH_SIZE,
    require_video_model,
)
from modules.mixcut.classification_settings import (
    ClassificationSettingsState,
    read_classification_settings,
)
from modules.mixcut.errors import (
    MixcutAssetNotFound,
    MixcutAssetUnreadable,
    MixcutClassifyRejected,
    MixcutClassifyTaskInvalid,
    MixcutClassifyTaskNotFound,
    MixcutClassifyTaskState,
)
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
)
from modules.mixcut.schema import (
    MixcutClassifySuggestionOut,
    MixcutClassifyTaskOut,
    MixcutClassifyTaskSettingsOut,
)
from modules.mixcut.status import (
    CLASSIFY_SUGGESTION_ACTIVE_STATUSES,
    CLASSIFY_TASK_ACTIVE_STATUSES,
    ClassifySuggestionStatus,
    ClassifyTaskStatus,
)

#: 报错里最多列几条素材名：一次 10 条全列出来会把 message 撑成一堵墙，
#: 前端弹窗只显示 message，排在后面的用户也看不到。
_MAX_PROBLEM_ITEMS = 3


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
    if len(requested) > MAX_CLASSIFY_BATCH_SIZE:
        raise MixcutClassifyTaskInvalid(
            f"一次最多分类 {MAX_CLASSIFY_BATCH_SIZE} 条素材，当前选了 {len(requested)} 条；"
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
            "请把它们从选中里去掉，或在素材库里清空类别后再发起",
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


async def _supersede_stale_suggestions(
    session: AsyncSession, asset_ids: Sequence[str]
) -> None:
    """新任务接管素材：旧的、已有结论但从未应用的 `succeeded` 建议置为「已跳过」。

    为什么不留着当候选：审核视图里一条素材出现两条候选建议，操作人无从选择，
    也分不清哪条的素材版本还对得上。历史仍然保留（状态改为 `skipped`、写清原因），
    「谁在什么时候用哪个模型判过什么」照样查得到。

    `failed` 不动：失败建议的正路是手动重试（ticket 03），把它一并跳过会让「重试」
    在发起新任务后失去对象；`applied` 更不能动（那是已经写进素材的事实）。
    """
    if not asset_ids:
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
    return model, {
        "model": model,
        "system_prompt": settings.system_prompt,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "timeout_sec": settings.timeout_sec,
        "budget_sec": settings.budget_sec,
        "extra_params": dict(settings.extra_params),
    }


async def _check_media(
    session: AsyncSession, actor: CurrentUser, rows: Sequence[MixcutAsset]
) -> None:
    """原片可读、是视频、50MB / 30 秒内。

    与配置页测试共用 `classification` 里的同一组判断；这里只多做一件事：
    把「哪一条不满足」拼进文案，因为一次最多 10 条，用户需要知道去掉哪一条。
    """
    lookup = get_library_lookup()
    library_ids = [row.library_asset_id for row in rows]
    readable = await lookup.readable_ids(session, actor, library_ids)
    unreadable = [row.id for row in rows if row.library_asset_id not in readable]
    if unreadable:
        raise MixcutAssetUnreadable(details={"assetIds": unreadable})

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
        temperature=float(snapshot.get("temperature") or 0),
        max_tokens=int(snapshot.get("max_tokens") or 0),
        timeout_sec=float(snapshot.get("timeout_sec") or 0),
        budget_sec=float(snapshot.get("budget_sec") or 0),
        extra_params=dict(snapshot.get("extra_params") or {}),
    )


def _suggestion_out(
    row: MixcutClassificationSuggestion, *, include_raw: bool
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
) -> MixcutClassifyTaskOut:
    return MixcutClassifyTaskOut(
        id=row.id,
        status=row.status,
        created_by=row.created_by,
        model=row.model,
        prompt_version=row.prompt_version,
        settings=_settings_out(row.settings or {}),
        total_count=row.total_count,
        succeeded_count=row.succeeded_count,
        failed_count=row.failed_count,
        error=row.error,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        suggestions=[
            _suggestion_out(item, include_raw=include_raw) for item in suggestions
        ],
    )


async def create_task(
    session: AsyncSession,
    actor: CurrentUser,
    asset_ids: Sequence[str],
) -> MixcutClassifyTaskOut:
    """建任务 + 逐条建议占位；状态 `queued`，等执行方接手。"""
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

    # TODO(3b): 入队 `mixcut.classify`——`payload={"taskId": task.id}`，
    # `idempotency_key=f"mixcut.classify:{task.id}"`，`max_attempts=1`（与
    # `mixcut.render` 同一套 `infra.queue`）。这张工单只落到 `queued`：handler 还没
    # 注册，先入队只会让任务在队列里重试到 `failed`，比「没有队列」更难排查。
    # 执行方接手时先按 id 重读任务状态（取消与重复入队都在那里判断）。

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
    return _task_out(task, suggestions, include_raw=False)


async def get_task(
    session: AsyncSession, task_id: str, *, include_raw: bool = False
) -> MixcutClassifyTaskOut:
    """任务 + 逐条建议。

    `include_raw=False` 时不返回模型原始回复：一屏 10 条、每条几百到几千字，
    常态读取不需要它；要定位解析问题时再带 `includeRaw=true` 读一次。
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
    return _task_out(task, suggestions, include_raw=include_raw)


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
                error="任务已取消，这条素材没有开始处理",
            )
        ),
    )
    await session.commit()

    await audit(
        "mixcut.classification.task.cancel",
        actor_id=actor.id,
        target_type="mixcut_classification_task",
        target_id=task.id,
        detail={
            "model": task.model,
            "skipped": int(skipped.rowcount or 0),
            "total_count": task.total_count,
        },
    )
    return await get_task(session, task.id)


__all__ = ["cancel_task", "create_task", "get_task"]