"""审稿台服务（V9.2 11）：Q 通过自动建 P、队列/详情、认领、三关与检查单、批注、通过冻结/退回。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Forbidden, InvalidState, NotFound, StateChanged
from core.ports.org_directory import user_names
from db.base import utcnow
from modules.teardown import notifications
from modules.teardown.content_script_schema import ContentScriptVersionOut
from modules.teardown.content_script_service import framework_code_of, version_out
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownContentScript,
    TeardownContentScriptVersion,
    TeardownReviewComment,
    TeardownReviewEvent,
    TeardownReviewOrder,
)
from modules.teardown.object_code import next_object_code
from modules.teardown.review_order_schema import (
    ReviewChecklistOut,
    ReviewCommentIn,
    ReviewCommentOut,
    ReviewDecisionIn,
    ReviewGatesOut,
    ReviewOrderCountsOut,
    ReviewOrderDetailOut,
    ReviewOrderGatesUpdateIn,
    ReviewOrderListOut,
    ReviewOrderSummaryOut,
)

GATE_KEYS = ("case_video", "framework", "script")
CHECKLIST_KEYS = (
    "case_valid",
    "original_ok",
    "framework_match",
    "audience_match",
    "hook_3s",
    "cta_product",
)
SEGMENT_KEYS = ("A", "B", "C", "D")
SEGMENT_FIELDS = ("voiceover", "visual", "subtitle")
TERMINAL_STATUSES = ("approved", "returned")


def default_gates() -> dict[str, bool]:
    return {key: False for key in GATE_KEYS}


def default_checklist() -> dict[str, bool]:
    return {key: False for key in CHECKLIST_KEYS}


def _normalize_gates(raw: Any) -> dict[str, bool]:
    data = raw if isinstance(raw, dict) else {}
    return {key: bool(data.get(key)) for key in GATE_KEYS}


def _normalize_checklist(raw: Any) -> dict[str, bool]:
    data = raw if isinstance(raw, dict) else {}
    return {key: bool(data.get(key)) for key in CHECKLIST_KEYS}


def _is_super(actor: CurrentUser) -> bool:
    return "*" in actor.permissions


def _add_event(
    session: AsyncSession,
    row: TeardownReviewOrder,
    actor: CurrentUser,
    *,
    action: str,
    from_status: str,
    note: str = "",
) -> None:
    session.add(
        TeardownReviewEvent(
            review_id=row.id,
            action=action,
            round_no=int(row.round_no or 0),
            from_status=from_status,
            to_status=row.status or "",
            actor_id=actor.id,
            note=note[:500],
        )
    )


async def create_review_order_from_q(
    session: AsyncSession,
    actor: CurrentUser,
    submission: TeardownCardSubmission,
) -> TeardownReviewOrder | None:
    """送审单 Q 通过时自动建 P：同一版本只建一张；轮次随脚本递增，第 1 轮待审、后续复审。"""
    if submission.status != "approved":
        return None
    existing = await session.scalar(
        select(TeardownReviewOrder).where(
            TeardownReviewOrder.version_id == submission.version_id
        )
    )
    if existing is not None:
        return existing
    max_round = int(
        await session.scalar(
            select(func.max(TeardownReviewOrder.round_no)).where(
                TeardownReviewOrder.script_id == submission.script_id
            )
        )
        or 0
    )
    round_no = max_round + 1
    status = "recheck" if round_no > 1 else "pending"
    code = await next_object_code(session, "P")
    row = TeardownReviewOrder(
        code=code,
        script_id=submission.script_id,
        version_id=submission.version_id,
        q_id=submission.id,
        round_no=round_no,
        status=status,
        assignee_id="",
        gates=default_gates(),
        checklist=default_checklist(),
        submitted_by=submission.submitted_by or actor.id,
        submitted_at=submission.submitted_at or submission.result_at or utcnow(),
        summary_note="",
    )
    session.add(row)
    await session.flush()
    _add_event(
        session,
        row,
        actor,
        action="created",
        from_status="",
        note=f"送审单 {submission.code} 通过自动建单",
    )
    await session.flush()
    return row


async def _load_order(session: AsyncSession, review_id: str) -> TeardownReviewOrder:
    row = await session.get(TeardownReviewOrder, review_id)
    if row is None:
        raise NotFound("审稿单不存在")
    return row


async def _load_order_for_update(
    session: AsyncSession, review_id: str
) -> TeardownReviewOrder:
    """写操作加载：行锁串行化认领/勾选/批注/结论，避免并发覆盖。"""
    row = await session.get(TeardownReviewOrder, review_id, with_for_update=True)
    if row is None:
        raise NotFound("审稿单不存在")
    return row


async def _enrich_orders(
    session: AsyncSession, rows: list[TeardownReviewOrder]
) -> list[ReviewOrderSummaryOut]:
    if not rows:
        return []
    script_ids = {row.script_id for row in rows if row.script_id}
    version_ids = {row.version_id for row in rows if row.version_id}
    q_ids = {row.q_id for row in rows if row.q_id}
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
    review_ids = [row.id for row in rows]
    count_rows = await session.execute(
        select(TeardownReviewComment.review_id, func.count(TeardownReviewComment.id))
        .where(TeardownReviewComment.review_id.in_(review_ids))
        .group_by(TeardownReviewComment.review_id)
    )
    comment_counts = {str(key): int(value) for key, value in count_rows.all()}
    user_ids = {row.assignee_id for row in rows if row.assignee_id}
    user_ids |= {row.submitted_by for row in rows if row.submitted_by}
    names = await user_names(session, sorted(user_ids)) if user_ids else {}
    out: list[ReviewOrderSummaryOut] = []
    for row in rows:
        script = scripts.get(row.script_id)
        version = versions.get(row.version_id)
        q = submissions.get(row.q_id)
        out.append(
            ReviewOrderSummaryOut(
                id=row.id,
                code=row.code or "",
                script_id=row.script_id or "",
                script_title=script.title if script is not None else "",
                version_id=row.version_id or "",
                version_no=int(version.version_no) if version is not None else 0,
                q_id=row.q_id or "",
                q_code=q.code if q is not None else "",
                framework_code=framework_code_of(version.segments) if version is not None else "",
                round_no=int(row.round_no or 1),
                status=row.status or "pending",
                assignee_id=row.assignee_id or "",
                assignee_name=names.get(row.assignee_id, ""),
                submitted_by=row.submitted_by or "",
                submitted_by_name=names.get(row.submitted_by, ""),
                submitted_at=row.submitted_at,
                first_opened_at=row.first_opened_at,
                finished_at=row.finished_at,
                summary_note=row.summary_note or "",
                comment_count=comment_counts.get(row.id, 0),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
        )
    return out


async def list_review_orders(
    session: AsyncSession,
    *,
    only: str = "all",
    script_id: str = "",
    version_id: str = "",
    page: int = 1,
    page_size: int = 20,
) -> ReviewOrderListOut:
    base_conditions: list[Any] = []
    if script_id:
        base_conditions.append(TeardownReviewOrder.script_id == script_id)
    if version_id:
        base_conditions.append(TeardownReviewOrder.version_id == version_id)
    count_rows = await session.execute(
        select(TeardownReviewOrder.status, func.count(TeardownReviewOrder.id))
        .where(*base_conditions)
        .group_by(TeardownReviewOrder.status)
    )
    status_counts = {str(key): int(value) for key, value in count_rows.all()}
    counts = ReviewOrderCountsOut(
        total=sum(status_counts.values()),
        pending=status_counts.get("pending", 0) + status_counts.get("in_review", 0),
        recheck=status_counts.get("recheck", 0),
        returned=status_counts.get("returned", 0),
        approved=status_counts.get("approved", 0),
    )
    conditions = list(base_conditions)
    if only == "pending":
        conditions.append(TeardownReviewOrder.status.in_(("pending", "in_review")))
    elif only == "recheck":
        conditions.append(TeardownReviewOrder.status == "recheck")
    total = int(
        await session.scalar(
            select(func.count(TeardownReviewOrder.id)).where(*conditions)
        )
        or 0
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        await session.scalars(
            select(TeardownReviewOrder)
            .where(*conditions)
            .order_by(
                TeardownReviewOrder.submitted_at.asc(),
                TeardownReviewOrder.created_at.asc(),
                TeardownReviewOrder.id.asc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return ReviewOrderListOut(
        items=await _enrich_orders(session, rows),
        total=total,
        page=page,
        page_size=page_size,
        counts=counts,
    )


async def get_review_order(session: AsyncSession, review_id: str) -> ReviewOrderDetailOut:
    row = await _load_order(session, review_id)
    summary = (await _enrich_orders(session, [row]))[0]
    version = await session.get(TeardownContentScriptVersion, row.version_id)
    comments = list(
        await session.scalars(
            select(TeardownReviewComment)
            .where(TeardownReviewComment.review_id == row.id)
            .order_by(TeardownReviewComment.created_at.asc(), TeardownReviewComment.id.asc())
        )
    )
    author_ids = {comment.author_id for comment in comments if comment.author_id}
    names = await user_names(session, sorted(author_ids)) if author_ids else {}
    comment_outs = [
        ReviewCommentOut(
            id=comment.id,
            review_id=comment.review_id or "",
            version_id=comment.version_id or "",
            segment_key=comment.segment_key or "",
            field=comment.field or "",
            issue=comment.issue or "",
            suggestion=comment.suggestion or "",
            author_id=comment.author_id or "",
            author_name=names.get(comment.author_id, ""),
            created_at=comment.created_at,
        )
        for comment in comments
    ]
    history_rows = list(
        await session.scalars(
            select(TeardownReviewOrder)
            .where(TeardownReviewOrder.script_id == row.script_id)
            .order_by(TeardownReviewOrder.round_no.desc(), TeardownReviewOrder.created_at.desc())
        )
    )
    history = await _enrich_orders(session, history_rows)
    version_payload: ContentScriptVersionOut | None = (
        version_out(version) if version is not None else None
    )
    return ReviewOrderDetailOut(
        **summary.model_dump(),
        gates=ReviewGatesOut(**_normalize_gates(row.gates)),
        checklist=ReviewChecklistOut(**_normalize_checklist(row.checklist)),
        version=version_payload,
        comments=comment_outs,
        history=history,
    )


def _ensure_active(row: TeardownReviewOrder) -> None:
    if row.status in TERMINAL_STATUSES:
        raise InvalidState("审稿单已结束，不能再操作")


def _ensure_not_other_assignee(row: TeardownReviewOrder, actor: CurrentUser) -> None:
    if row.assignee_id and row.assignee_id != actor.id and not _is_super(actor):
        raise Forbidden("该审稿单已由其他人认领")


async def _update_review_row(
    session: AsyncSession, row: TeardownReviewOrder, values: dict[str, Any]
) -> None:
    """带乐观版本条件更新审稿单；并发冲突回滚并抛 StateChanged(409)。"""
    base = int(row.version or 0)
    now = utcnow()
    result = await session.execute(
        update(TeardownReviewOrder)
        .where(
            TeardownReviewOrder.id == row.id,
            TeardownReviewOrder.version == base,
        )
        .values(**values, version=base + 1, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if int(getattr(result, "rowcount", 0) or 0) != 1:
        await session.rollback()
        raise StateChanged("审稿单已被其他人更新，请刷新后重试")
    row.version = base + 1
    row.updated_at = now


async def _ensure_editor(
    session: AsyncSession, row: TeardownReviewOrder, actor: CurrentUser
) -> None:
    """写操作前置：必须是未结束、没被别人认领；未认领时条件更新原子认领。"""
    _ensure_active(row)
    _ensure_not_other_assignee(row, actor)
    now = utcnow()
    if not row.assignee_id:
        base = int(row.version or 0)
        old_status = row.status or ""
        values: dict[str, Any] = {
            "assignee_id": actor.id,
            "version": base + 1,
            "updated_at": now,
        }
        if row.first_opened_at is None:
            values["first_opened_at"] = now
        if row.status == "pending":
            values["status"] = "in_review"
        result = await session.execute(
            update(TeardownReviewOrder)
            .where(
                TeardownReviewOrder.id == row.id,
                TeardownReviewOrder.assignee_id == "",
                TeardownReviewOrder.version == base,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if int(getattr(result, "rowcount", 0) or 0) != 1:
            review_pk = row.id
            await session.rollback()
            fresh = await session.get(TeardownReviewOrder, review_pk)
            if (
                fresh is not None
                and fresh.assignee_id
                and fresh.assignee_id != actor.id
                and not _is_super(actor)
            ):
                raise Forbidden("该审稿单已由其他人认领")
            raise StateChanged("审稿单已被更新，请刷新后重试")
        row.assignee_id = actor.id
        row.version = base + 1
        row.updated_at = now
        if row.first_opened_at is None:
            row.first_opened_at = now
        if row.status == "pending":
            row.status = "in_review"
        _add_event(session, row, actor, action="claimed", from_status=old_status)
    elif row.first_opened_at is None:
        row.first_opened_at = now


async def claim_review_order(
    session: AsyncSession, actor: CurrentUser, review_id: str
) -> ReviewOrderDetailOut:
    row = await _load_order_for_update(session, review_id)
    _ensure_active(row)
    _ensure_not_other_assignee(row, actor)
    now = utcnow()
    if row.assignee_id != actor.id:
        base = int(row.version or 0)
        expected = row.assignee_id
        old_status = row.status or ""
        values: dict[str, Any] = {
            "assignee_id": actor.id,
            "version": base + 1,
            "updated_at": now,
        }
        if row.first_opened_at is None:
            values["first_opened_at"] = now
        if row.status == "pending":
            values["status"] = "in_review"
        result = await session.execute(
            update(TeardownReviewOrder)
            .where(
                TeardownReviewOrder.id == row.id,
                TeardownReviewOrder.assignee_id == expected,
                TeardownReviewOrder.version == base,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if int(getattr(result, "rowcount", 0) or 0) != 1:
            review_pk = row.id
            await session.rollback()
            fresh = await session.get(TeardownReviewOrder, review_pk)
            if (
                fresh is not None
                and fresh.assignee_id
                and fresh.assignee_id != actor.id
                and not _is_super(actor)
            ):
                raise Forbidden("该审稿单已由其他人认领")
            raise StateChanged("审稿单已被更新，请刷新后重试")
        row.assignee_id = actor.id
        row.version = base + 1
        row.updated_at = now
        if row.first_opened_at is None:
            row.first_opened_at = now
        if row.status == "pending":
            row.status = "in_review"
        _add_event(session, row, actor, action="claimed", from_status=old_status)
    elif row.first_opened_at is None:
        row.first_opened_at = now
        row.updated_at = now
    else:
        row.updated_at = now
    await session.commit()
    return await get_review_order(session, row.id)


async def update_gates(
    session: AsyncSession,
    actor: CurrentUser,
    review_id: str,
    payload: ReviewOrderGatesUpdateIn,
) -> ReviewOrderDetailOut:
    row = await _load_order_for_update(session, review_id)
    await _ensure_editor(session, row, actor)
    gates = _normalize_gates(row.gates)
    checklist = _normalize_checklist(row.checklist)
    if payload.gates is not None:
        patch = payload.gates.model_dump(exclude_unset=True)
        for key in GATE_KEYS:
            if key in patch and patch[key] is not None:
                gates[key] = bool(patch[key])
    if payload.checklist is not None:
        patch = payload.checklist.model_dump(exclude_unset=True)
        for key in CHECKLIST_KEYS:
            if key in patch and patch[key] is not None:
                checklist[key] = bool(patch[key])
    await _update_review_row(
        session, row, {"gates": gates, "checklist": checklist}
    )
    row.gates = gates
    row.checklist = checklist
    await session.commit()
    return await get_review_order(session, row.id)


async def add_comment(
    session: AsyncSession,
    actor: CurrentUser,
    review_id: str,
    payload: ReviewCommentIn,
) -> ReviewOrderDetailOut:
    row = await _load_order_for_update(session, review_id)
    await _ensure_editor(session, row, actor)
    field = payload.field
    segment = (payload.segment_key or "").strip()
    if field in SEGMENT_FIELDS:
        if segment not in SEGMENT_KEYS:
            raise BadRequest("段+字段批注必须选择 A/B/C/D 段位")
    else:
        segment = ""
    issue = (payload.issue or "").strip()
    if not issue:
        raise BadRequest("请填写批注问题")
    suggestion = (payload.suggestion or "").strip()
    session.add(
        TeardownReviewComment(
            review_id=row.id,
            version_id=row.version_id,
            segment_key=segment,
            field=field,
            issue=issue[:1000],
            suggestion=suggestion[:1000],
            author_id=actor.id,
        )
    )
    await _update_review_row(session, row, {})
    await session.commit()
    return await get_review_order(session, row.id)


async def delete_comment(
    session: AsyncSession,
    actor: CurrentUser,
    review_id: str,
    comment_id: str,
) -> ReviewOrderDetailOut:
    row = await _load_order_for_update(session, review_id)
    await _ensure_editor(session, row, actor)
    comment = await session.get(TeardownReviewComment, comment_id)
    if comment is None or comment.review_id != row.id:
        raise NotFound("批注不存在")
    if comment.author_id != actor.id and not _is_super(actor):
        raise Forbidden("只能删除自己的批注")
    await session.delete(comment)
    await _update_review_row(session, row, {})
    await session.commit()
    return await get_review_order(session, row.id)


async def decide_review(
    session: AsyncSession,
    actor: CurrentUser,
    review_id: str,
    payload: ReviewDecisionIn,
) -> ReviewOrderDetailOut:
    row = await _load_order_for_update(session, review_id)
    await _ensure_editor(session, row, actor)
    old_status = row.status or ""
    note = (payload.summary_note or "").strip()[:1000]
    if payload.decision == "approved":
        gates = _normalize_gates(row.gates)
        checklist = _normalize_checklist(row.checklist)
        if not all(gates.values()) or not all(checklist.values()):
            raise InvalidState("三关和 6 项检查单全部通过后才能通过")
        new_status = "approved"
    else:
        annotation_count = int(
            await session.scalar(
                select(func.count(TeardownReviewComment.id)).where(
                    TeardownReviewComment.review_id == row.id,
                    TeardownReviewComment.field.in_(SEGMENT_FIELDS),
                    TeardownReviewComment.segment_key.in_(SEGMENT_KEYS),
                )
            )
            or 0
        )
        if annotation_count == 0:
            raise InvalidState("退回修改前至少添加一条段+字段批注")
        new_status = "returned"
    finished_at = utcnow()
    await _update_review_row(
        session,
        row,
        {
            "status": new_status,
            "finished_at": finished_at,
            "summary_note": note,
        },
    )
    row.status = new_status
    row.finished_at = finished_at
    row.summary_note = note
    _add_event(
        session,
        row,
        actor,
        action=payload.decision,
        from_status=old_status,
        note=note,
    )
    await session.commit()
    script = await session.get(TeardownContentScript, row.script_id)
    version = await session.get(TeardownContentScriptVersion, row.version_id)
    if script is not None and version is not None:
        await notifications.notify_review_decided(
            row, script, version, row.status, note
        )
    return await get_review_order(session, row.id)
