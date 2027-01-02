"""制作单服务（V9.2 05）：可下单版本、建单锁版本、整单与段位派发更新。"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, InvalidState, NotFound
from core.ports.org_directory import user_names
from db.base import utcnow
from modules.teardown import notifications
from modules.teardown.content_script_service import framework_code_of
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownContentScript,
    TeardownContentScriptVersion,
    TeardownReviewOrder,
    TeardownWorkOrder,
    TeardownWorkOrderSegment,
)
from modules.teardown.object_code import next_object_code
from modules.teardown.search import escape_like
from modules.teardown.work_order_schema import (
    WorkOrderCountsOut,
    WorkOrderCreateIn,
    WorkOrderEligibleVersionOut,
    WorkOrderListOut,
    WorkOrderOut,
    WorkOrderProgressOut,
    WorkOrderSegmentOut,
    WorkOrderSegmentsUpdateIn,
    WorkOrderSummaryOut,
    WorkOrderUpdateIn,
)

VALID_METHODS = ("", "aigc", "live", "edit", "existing")
VALID_SEGMENT_STATUSES = ("pending", "in_progress", "delivered", "accepted")
VALID_ORDER_STATUSES = (
    "pending_dispatch",
    "preparing",
    "waiting_material",
    "rework",
    "delivered",
    "cancelled",
)
SEGMENT_TITLES = {
    "A": "开头钩子",
    "B": "开头补充",
    "C": "卖点口播",
    "D": "活动 CTA",
}


def _clean_due(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise BadRequest("交期格式应为 YYYY-MM-DD") from exc
    return parsed.isoformat()


def _segment_title(key: str) -> str:
    return SEGMENT_TITLES.get(key, f"{key} 段")


def _progress(segments: list[TeardownWorkOrderSegment]) -> WorkOrderProgressOut:
    counts = {status: 0 for status in VALID_SEGMENT_STATUSES}
    for seg in segments:
        if seg.status in counts:
            counts[seg.status] += 1
    return WorkOrderProgressOut(
        total=len(segments),
        pending=counts["pending"],
        in_progress=counts["in_progress"],
        delivered=counts["delivered"],
        accepted=counts["accepted"],
    )


async def list_eligible_versions(session: AsyncSession) -> list[WorkOrderEligibleVersionOut]:
    """可下单版本：当前最新、Q 通过且 P 通过、尚无有效制作单。"""
    approved = list(
        await session.scalars(
            select(TeardownReviewOrder)
            .where(TeardownReviewOrder.status == "approved")
            .order_by(
                TeardownReviewOrder.finished_at.desc(),
                TeardownReviewOrder.created_at.desc(),
                TeardownReviewOrder.id.desc(),
            )
        )
    )
    if not approved:
        return []
    version_ids = {row.version_id for row in approved if row.version_id}
    script_ids = {row.script_id for row in approved if row.script_id}
    q_ids = {row.q_id for row in approved if row.q_id}
    versions = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownContentScriptVersion).where(
                    TeardownContentScriptVersion.id.in_(version_ids)
                )
            )
        }
        if version_ids
        else {}
    )
    scripts = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownContentScript).where(TeardownContentScript.id.in_(script_ids))
            )
        }
        if script_ids
        else {}
    )
    submissions = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownCardSubmission).where(TeardownCardSubmission.id.in_(q_ids))
            )
        }
        if q_ids
        else {}
    )
    active_w = set(
        await session.scalars(
            select(TeardownWorkOrder.version_id).where(
                TeardownWorkOrder.version_id.in_(version_ids),
                TeardownWorkOrder.status != "cancelled",
            )
        )
    )
    owner_ids = {item.owner_id for item in scripts.values() if item.owner_id}
    names = await user_names(session, sorted(owner_ids)) if owner_ids else {}
    out: list[WorkOrderEligibleVersionOut] = []
    for order in approved:
        if order.version_id in active_w:
            continue
        script = scripts.get(order.script_id)
        version = versions.get(order.version_id)
        if script is None or version is None:
            continue
        if script.current_version_id != version.id:
            continue
        submission = submissions.get(order.q_id)
        if submission is None or submission.status != "approved":
            continue
        raw_segments = version.segments if isinstance(version.segments, list) else []
        keys = [
            str(seg.get("key") or "")
            for seg in raw_segments
            if isinstance(seg, dict) and seg.get("key")
        ]
        out.append(
            WorkOrderEligibleVersionOut(
                script_id=script.id,
                script_title=script.title or "",
                version_id=version.id,
                version_no=int(version.version_no or 0),
                category=script.category or "",
                framework_code=framework_code_of(version.segments),
                q_id=submission.id,
                q_code=submission.code or "",
                p_id=order.id,
                p_code=order.code or "",
                owner_id=script.owner_id or "",
                owner_name=names.get(script.owner_id, ""),
                p_finished_at=order.finished_at,
                segment_keys=keys,
            )
        )
    return out


async def _enrich_orders(
    session: AsyncSession, rows: list[TeardownWorkOrder]
) -> list[WorkOrderSummaryOut]:
    if not rows:
        return []
    order_ids = [row.id for row in rows]
    script_ids = {row.script_id for row in rows if row.script_id}
    version_ids = {row.version_id for row in rows if row.version_id}
    q_ids = {row.q_id for row in rows if row.q_id}
    p_ids = {row.p_id for row in rows if row.p_id}
    scripts = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownContentScript).where(TeardownContentScript.id.in_(script_ids))
            )
        }
        if script_ids
        else {}
    )
    versions = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownContentScriptVersion).where(
                    TeardownContentScriptVersion.id.in_(version_ids)
                )
            )
        }
        if version_ids
        else {}
    )
    submissions = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownCardSubmission).where(TeardownCardSubmission.id.in_(q_ids))
            )
        }
        if q_ids
        else {}
    )
    reviews = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownReviewOrder).where(TeardownReviewOrder.id.in_(p_ids))
            )
        }
        if p_ids
        else {}
    )
    seg_rows = await session.execute(
        select(
            TeardownWorkOrderSegment.work_order_id,
            TeardownWorkOrderSegment.status,
            func.count(TeardownWorkOrderSegment.id),
        )
        .where(TeardownWorkOrderSegment.work_order_id.in_(order_ids))
        .group_by(TeardownWorkOrderSegment.work_order_id, TeardownWorkOrderSegment.status)
    )
    seg_counts: dict[str, dict[str, int]] = {}
    for order_id, status, count in seg_rows.all():
        seg_counts.setdefault(str(order_id), {})[str(status)] = int(count)
    owner_ids = {row.owner_id for row in rows if row.owner_id}
    names = await user_names(session, sorted(owner_ids)) if owner_ids else {}
    out: list[WorkOrderSummaryOut] = []
    for row in rows:
        script = scripts.get(row.script_id)
        version = versions.get(row.version_id)
        counts = seg_counts.get(row.id, {})
        progress = WorkOrderProgressOut(
            total=sum(counts.values()),
            pending=counts.get("pending", 0),
            in_progress=counts.get("in_progress", 0),
            delivered=counts.get("delivered", 0),
            accepted=counts.get("accepted", 0),
        )
        q_row = submissions.get(row.q_id)
        p_row = reviews.get(row.p_id)
        out.append(
            WorkOrderSummaryOut(
                id=row.id,
                code=row.code or "",
                script_id=row.script_id or "",
                script_title=script.title if script is not None else "",
                version_id=row.version_id or "",
                version_no=int(version.version_no) if version is not None else 0,
                framework_code=framework_code_of(version.segments) if version is not None else "",
                q_code=q_row.code if q_row is not None else "",
                p_code=p_row.code if p_row is not None else "",
                owner_id=row.owner_id or "",
                owner_name=names.get(row.owner_id, ""),
                due_at=row.due_at or "",
                note=row.note or "",
                status=row.status or "pending_dispatch",
                progress=progress,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
        )
    return out


async def list_work_orders(
    session: AsyncSession,
    *,
    status: str = "all",
    q: str = "",
    page: int = 1,
    page_size: int = 20,
) -> WorkOrderListOut:
    count_rows = await session.execute(
        select(TeardownWorkOrder.status, func.count(TeardownWorkOrder.id)).group_by(
            TeardownWorkOrder.status
        )
    )
    status_counts = {str(key): int(value) for key, value in count_rows.all()}
    counts = WorkOrderCountsOut(
        total=sum(status_counts.values()),
        pending_dispatch=status_counts.get("pending_dispatch", 0),
        preparing=status_counts.get("preparing", 0),
        waiting_material=status_counts.get("waiting_material", 0),
        rework=status_counts.get("rework", 0),
        delivered=status_counts.get("delivered", 0),
        cancelled=status_counts.get("cancelled", 0),
    )
    conditions: list[Any] = []
    if status in VALID_ORDER_STATUSES:
        conditions.append(TeardownWorkOrder.status == status)
    keyword = (q or "").strip()
    if keyword:
        like = f"%{escape_like(keyword)}%"
        script_ids = select(TeardownContentScript.id).where(
            TeardownContentScript.title.ilike(like, escape="\\")
        )
        conditions.append(
            or_(
                TeardownWorkOrder.code.ilike(like, escape="\\"),
                TeardownWorkOrder.script_id.in_(script_ids),
            )
        )
    total = int(
        await session.scalar(
            select(func.count(TeardownWorkOrder.id)).where(*conditions)
        )
        or 0
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        await session.scalars(
            select(TeardownWorkOrder)
            .where(*conditions)
            .order_by(
                TeardownWorkOrder.updated_at.desc(),
                TeardownWorkOrder.created_at.desc(),
                TeardownWorkOrder.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return WorkOrderListOut(
        items=await _enrich_orders(session, rows),
        total=total,
        page=page,
        page_size=page_size,
        counts=counts,
    )


async def _load_order(session: AsyncSession, work_order_id: str) -> TeardownWorkOrder:
    row = await session.get(TeardownWorkOrder, work_order_id)
    if row is None:
        raise NotFound("制作单不存在")
    return row


async def get_work_order(session: AsyncSession, work_order_id: str) -> WorkOrderOut:
    row = await _load_order(session, work_order_id)
    summary = (await _enrich_orders(session, [row]))[0]
    version = await session.get(TeardownContentScriptVersion, row.version_id)
    raw_segments = (
        version.segments
        if version is not None and isinstance(version.segments, list)
        else []
    )
    seg_map: dict[str, dict[str, Any]] = {
        str(item.get("key") or ""): item
        for item in raw_segments
        if isinstance(item, dict) and item.get("key")
    }
    segment_rows = list(
        await session.scalars(
            select(TeardownWorkOrderSegment)
            .where(TeardownWorkOrderSegment.work_order_id == row.id)
            .order_by(TeardownWorkOrderSegment.seq.asc(), TeardownWorkOrderSegment.id.asc())
        )
    )
    segments: list[WorkOrderSegmentOut] = []
    for seg in segment_rows:
        raw = seg_map.get(seg.segment_key or "", {})
        segments.append(
            WorkOrderSegmentOut(
                id=seg.id,
                work_order_id=seg.work_order_id or "",
                segment_key=seg.segment_key or "",
                seq=int(seg.seq or 0),
                title=seg.title or "",
                content=str(raw.get("content") or ""),
                visual=str(raw.get("visual") or ""),
                subtitle=str(raw.get("subtitle") or ""),
                method=seg.method or "",
                assignee_id=seg.assignee_id or "",
                due_at=seg.due_at or "",
                effective_due_at=(seg.due_at or row.due_at or ""),
                status=seg.status or "pending",
                library_asset_id=seg.library_asset_id or "",
                material_id=seg.material_id or "",
                note=seg.note or "",
            )
        )
    return WorkOrderOut(
        **summary.model_dump(),
        q_id=row.q_id or "",
        p_id=row.p_id or "",
        segments=segments,
    )


async def create_work_order(
    session: AsyncSession, actor: CurrentUser, payload: WorkOrderCreateIn
) -> WorkOrderOut:
    version = await session.get(TeardownContentScriptVersion, payload.version_id)
    if version is None:
        raise NotFound("脚本版本不存在")
    # 锁脚本行串行化同版本并发下单：后到的请求会看到先提交的有效 W 并拒绝
    script = await session.scalar(
        select(TeardownContentScript)
        .where(TeardownContentScript.id == version.script_id)
        .with_for_update()
    )
    if script is None:
        raise NotFound("脚本不存在")
    if script.current_version_id != version.id:
        raise InvalidState("只能为脚本当前最新版本下单")
    review = await session.scalar(
        select(TeardownReviewOrder).where(
            TeardownReviewOrder.version_id == version.id,
            TeardownReviewOrder.status == "approved",
        )
    )
    if review is None:
        raise InvalidState("该版本审稿尚未通过，不能下单")
    submission = await session.get(TeardownCardSubmission, review.q_id)
    if submission is None or submission.status != "approved":
        raise InvalidState("该版本卡审尚未通过，不能下单")
    existing = await session.scalar(
        select(TeardownWorkOrder).where(
            TeardownWorkOrder.version_id == version.id,
            TeardownWorkOrder.status != "cancelled",
        )
    )
    if existing is not None:
        raise InvalidState("该版本已有有效的制作单，不能重复下单")
    raw_segments = (
        [
            item
            for item in version.segments
            if isinstance(item, dict) and str(item.get("key") or "").strip()
        ]
        if isinstance(version.segments, list)
        else []
    )
    if not raw_segments:
        raise BadRequest("该版本没有可派发的段")
    due_at = _clean_due(payload.due_at)
    note = (payload.note or "").strip()[:500]
    code = await next_object_code(session, "W")
    row = TeardownWorkOrder(
        code=code,
        script_id=script.id,
        version_id=version.id,
        q_id=submission.id,
        p_id=review.id,
        owner_id=actor.id,
        due_at=due_at,
        note=note,
        status="pending_dispatch",
    )
    session.add(row)
    await session.flush()
    segments: list[TeardownWorkOrderSegment] = []
    for index, item in enumerate(raw_segments, start=1):
        key = str(item.get("key") or "").strip()[:8]
        assign_value = item.get("assign")
        assign: dict[str, Any] = assign_value if isinstance(assign_value, dict) else {}
        mode = str(assign.get("mode") or "")
        if mode not in VALID_METHODS:
            mode = ""
        raw_assignee = assign.get("assigneeId")
        assignee = raw_assignee.strip()[:80] if isinstance(raw_assignee, str) else ""
        segment = TeardownWorkOrderSegment(
            work_order_id=row.id,
            segment_key=key,
            seq=index,
            title=_segment_title(key)[:120],
            method=mode,
            assignee_id=assignee,
            due_at="",
            status="pending",
            library_asset_id="",
            material_id="",
            note="",
        )
        session.add(segment)
        segments.append(segment)
    await session.commit()
    await notifications.notify_work_order_created(
        actor.id, row, script, version, segments
    )
    return await get_work_order(session, row.id)


async def update_work_order(
    session: AsyncSession,
    actor: CurrentUser,
    work_order_id: str,
    payload: WorkOrderUpdateIn,
) -> WorkOrderOut:
    row = await _load_order(session, work_order_id)
    if row.status == "cancelled":
        raise InvalidState("已取消的制作单不能再修改")
    old_status = row.status or ""
    updates = payload.model_dump(exclude_unset=True)
    if "status" in updates and updates["status"] is not None:
        status = str(updates["status"])
        if status not in VALID_ORDER_STATUSES:
            raise BadRequest("不支持的制作单状态")
        row.status = status
    if "due_at" in updates:
        row.due_at = _clean_due(updates["due_at"])
    if "note" in updates:
        row.note = (updates["note"] or "").strip()[:500]
    row.updated_at = utcnow()
    await session.commit()
    if row.status in ("delivered", "cancelled") and old_status != row.status:
        await notifications.close_work_order_dispatch(row.id)
    return await get_work_order(session, row.id)


async def update_segments(
    session: AsyncSession,
    actor: CurrentUser,
    work_order_id: str,
    payload: WorkOrderSegmentsUpdateIn,
) -> WorkOrderOut:
    row = await _load_order(session, work_order_id)
    if row.status == "cancelled":
        raise InvalidState("已取消的制作单不能再修改")
    rows = list(
        await session.scalars(
            select(TeardownWorkOrderSegment).where(
                TeardownWorkOrderSegment.work_order_id == row.id
            )
        )
    )
    by_id = {seg.id: seg for seg in rows}
    before_names = {
        (seg.assignee_id or "").strip() for seg in rows if (seg.assignee_id or "").strip()
    }
    for patch in payload.segments:
        seg = by_id.get(patch.id)
        if seg is None:
            raise NotFound("制作单段位不存在")
        data = patch.model_dump(exclude_unset=True)
        if "method" in data and data["method"] is not None:
            method = str(data["method"])
            if method not in VALID_METHODS:
                raise BadRequest("不支持的做法")
            if method != seg.method:
                seg.method = method
                if method != "existing":
                    seg.library_asset_id = ""
        if "library_asset_id" in data:
            value = (data["library_asset_id"] or "").strip()[:32]
            if value and seg.method != "existing":
                raise BadRequest("只有已有素材段可以引用资产库素材")
            seg.library_asset_id = value
        if seg.method != "existing" and seg.library_asset_id:
            seg.library_asset_id = ""
        if "assignee_id" in data:
            seg.assignee_id = (data["assignee_id"] or "").strip()[:80]
        if "due_at" in data:
            seg.due_at = _clean_due(data["due_at"])
        if "status" in data and data["status"] is not None:
            value = str(data["status"])
            if value not in VALID_SEGMENT_STATUSES:
                raise BadRequest("不支持的段位状态")
            seg.status = value
        if "note" in data:
            seg.note = (data["note"] or "").strip()[:500]
        seg.updated_at = utcnow()
    row.updated_at = utcnow()
    await session.commit()
    after_names = {
        (seg.assignee_id or "").strip() for seg in rows if (seg.assignee_id or "").strip()
    }
    added = sorted(after_names - before_names)
    removed = sorted(before_names - after_names)
    if added or removed:
        script = await session.get(TeardownContentScript, row.script_id)
        version = await session.get(TeardownContentScriptVersion, row.version_id)
        if script is not None and version is not None:
            await notifications.notify_segments_dispatched(
                row,
                script,
                version,
                added_names=added,
                removed_names=removed,
            )
    return await get_work_order(session, row.id)
