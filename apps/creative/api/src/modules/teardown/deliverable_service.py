"""成片服务（V9.2 06）：上传成片文件、回填多条成片、修改回填、谱系查询。"""

from __future__ import annotations

import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, InvalidState, NotFound
from core.ports.org_directory import user_names
from db.base import utcnow
from infra.storage.base import ObjectStorage
from modules.teardown import notifications
from modules.teardown.content_script_schema import ContentScriptBenchmarkOut
from modules.teardown.content_script_service import framework_code_of, version_out
from modules.teardown.deliverable_schema import (
    DeliverableCreateIn,
    DeliverableDetailOut,
    DeliverableLineageOut,
    DeliverableListOut,
    DeliverableOut,
    DeliverableUpdateIn,
    DeliverableUploadOut,
    LineageReviewOut,
    LineageScriptOut,
    LineageSubmissionOut,
    LineageVersionOut,
    LineageWorkOrderOut,
    LineageWorkOrderSegmentOut,
)
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownContentScript,
    TeardownContentScriptVersion,
    TeardownDeliverable,
    TeardownReviewComment,
    TeardownReviewOrder,
    TeardownWorkOrder,
    TeardownWorkOrderSegment,
)
from modules.teardown.object_code import next_object_code
from modules.teardown.review_order_schema import ReviewCommentOut

MAX_UPLOAD_BYTES = 512 * 1024 * 1024
STORAGE_PREFIX = "teardown/deliverables/"
VALID_METHODS = ("mixcut", "live", "aigc", "other")


def _safe_file_name(raw: str) -> str:
    name = Path((raw or "").replace("\\", "/")).name.strip()
    cleaned = "".join(
        ch for ch in name if ch.isprintable() and ch not in '/\\:*?"<>|'
    ).strip()
    return (cleaned or "成片文件")[:200]


async def upload_file(
    storage: ObjectStorage,
    *,
    file_name: str,
    data: bytes,
    content_type: str = "",
) -> DeliverableUploadOut:
    if not data:
        raise BadRequest("上传文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise BadRequest("上传文件超过 500MB 上限")
    name = _safe_file_name(file_name)
    suffix = Path(name).suffix.lower()
    if len(suffix) > 12 or not re.fullmatch(r"\.[a-z0-9]+", suffix):
        suffix = ""
    key = f"{STORAGE_PREFIX}{uuid.uuid4().hex}{suffix}"
    mime = (
        (content_type or "").strip()
        or mimetypes.guess_type(name)[0]
        or "application/octet-stream"
    )
    await storage.put(key, data, mime)
    return DeliverableUploadOut(storage_key=key, file_name=name, size_bytes=len(data))


def _clean_payload(
    *,
    link_url: str | None,
    storage_key: str | None,
    file_name: str | None,
    note: str | None,
) -> tuple[str, str, str, str]:
    link = (link_url or "").strip()[:1000]
    storage = (storage_key or "").strip()[:300]
    name = (file_name or "").strip()[:200]
    clean_note = (note or "").strip()[:500]
    if storage and not storage.startswith(STORAGE_PREFIX):
        raise BadRequest("无效的成片文件")
    if not link and not storage:
        raise BadRequest("成片链接和上传文件至少填一个")
    if storage:
        if not name:
            name = "成片文件"
    else:
        name = ""
    return link, storage, name, clean_note


async def _enrich(
    session: AsyncSession, rows: list[TeardownDeliverable]
) -> list[DeliverableOut]:
    if not rows:
        return []
    work_ids = {row.work_order_id for row in rows if row.work_order_id}
    script_ids = {row.script_id for row in rows if row.script_id}
    version_ids = {row.version_id for row in rows if row.version_id}
    works = (
        {
            item.id: item
            for item in await session.scalars(
                select(TeardownWorkOrder).where(TeardownWorkOrder.id.in_(work_ids))
            )
        }
        if work_ids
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
    user_ids = {row.delivered_by for row in rows if row.delivered_by}
    names = await user_names(session, sorted(user_ids)) if user_ids else {}
    out: list[DeliverableOut] = []
    for row in rows:
        work = works.get(row.work_order_id)
        script = scripts.get(row.script_id)
        version = versions.get(row.version_id)
        out.append(
            DeliverableOut(
                id=row.id,
                code=row.code or "",
                work_order_id=row.work_order_id or "",
                work_order_code=work.code if work is not None else "",
                script_id=row.script_id or "",
                script_title=script.title if script is not None else "",
                version_id=row.version_id or "",
                version_no=int(version.version_no) if version is not None else 0,
                framework_code=framework_code_of(version.segments) if version is not None else "",
                link_url=row.link_url or "",
                storage_key=row.storage_key or "",
                file_name=row.file_name or "",
                actual_method=row.actual_method or "",
                duration_sec=row.duration_sec,
                delivered_by=row.delivered_by or "",
                delivered_by_name=names.get(row.delivered_by, ""),
                delivered_at=row.delivered_at,
                note=row.note or "",
                recheck_status=row.recheck_status,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
        )
    return out


async def list_deliverables(
    session: AsyncSession,
    *,
    work_order_id: str = "",
    script_id: str = "",
    page: int = 1,
    page_size: int = 20,
) -> DeliverableListOut:
    conditions: list[Any] = []
    if work_order_id:
        conditions.append(TeardownDeliverable.work_order_id == work_order_id)
    if script_id:
        conditions.append(TeardownDeliverable.script_id == script_id)
    total = int(
        await session.scalar(
            select(func.count(TeardownDeliverable.id)).where(*conditions)
        )
        or 0
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        await session.scalars(
            select(TeardownDeliverable)
            .where(*conditions)
            .order_by(
                TeardownDeliverable.delivered_at.desc(),
                TeardownDeliverable.created_at.desc(),
                TeardownDeliverable.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return DeliverableListOut(
        items=await _enrich(session, rows),
        total=total,
        page=page,
        page_size=page_size,
    )


async def _load_deliverable(session: AsyncSession, deliverable_id: str) -> TeardownDeliverable:
    row = await session.get(TeardownDeliverable, deliverable_id)
    if row is None:
        raise NotFound("成片不存在")
    return row


async def _lineage(
    session: AsyncSession, row: TeardownDeliverable
) -> DeliverableLineageOut:
    work = await session.get(TeardownWorkOrder, row.work_order_id)
    script = await session.get(TeardownContentScript, row.script_id)
    version = await session.get(TeardownContentScriptVersion, row.version_id)
    review = (
        await session.get(TeardownReviewOrder, work.p_id)
        if work is not None and work.p_id
        else None
    )
    submission = (
        await session.get(TeardownCardSubmission, work.q_id)
        if work is not None and work.q_id
        else (
            await session.get(TeardownCardSubmission, review.q_id)
            if review is not None and review.q_id
            else None
        )
    )
    user_ids: set[str] = set()
    if work is not None and work.owner_id:
        user_ids.add(work.owner_id)
    if script is not None and script.owner_id:
        user_ids.add(script.owner_id)
    if review is not None and review.assignee_id:
        user_ids.add(review.assignee_id)
    names = await user_names(session, sorted(user_ids)) if user_ids else {}

    work_out: LineageWorkOrderOut | None = None
    if work is not None:
        seg_rows = list(
            await session.scalars(
                select(TeardownWorkOrderSegment)
                .where(TeardownWorkOrderSegment.work_order_id == work.id)
                .order_by(TeardownWorkOrderSegment.seq.asc(), TeardownWorkOrderSegment.id.asc())
            )
        )
        work_out = LineageWorkOrderOut(
            id=work.id,
            code=work.code or "",
            status=work.status or "pending_dispatch",
            owner_id=work.owner_id or "",
            owner_name=names.get(work.owner_id, ""),
            due_at=work.due_at or "",
            note=work.note or "",
            segments=[
                LineageWorkOrderSegmentOut(
                    segment_key=seg.segment_key or "",
                    seq=int(seg.seq or 0),
                    title=seg.title or "",
                    method=seg.method or "",
                    assignee_id=seg.assignee_id or "",
                    status=seg.status or "pending",
                    library_asset_id=seg.library_asset_id or "",
                    note=seg.note or "",
                )
                for seg in seg_rows
            ],
        )

    review_out: LineageReviewOut | None = None
    if review is not None:
        comments = list(
            await session.scalars(
                select(TeardownReviewComment)
                .where(TeardownReviewComment.review_id == review.id)
                .order_by(TeardownReviewComment.created_at.asc(), TeardownReviewComment.id.asc())
            )
        )
        author_ids = {c.author_id for c in comments if c.author_id}
        if author_ids:
            comment_names = await user_names(session, sorted(author_ids))
            names.update(comment_names)
        review_out = LineageReviewOut(
            id=review.id,
            code=review.code or "",
            round_no=int(review.round_no or 1),
            status=review.status or "approved",
            assignee_id=review.assignee_id or "",
            assignee_name=names.get(review.assignee_id, ""),
            finished_at=review.finished_at,
            summary_note=review.summary_note or "",
            comments=[
                ReviewCommentOut(
                    id=c.id,
                    review_id=c.review_id or "",
                    version_id=c.version_id or "",
                    segment_key=c.segment_key or "",
                    field=c.field or "",
                    issue=c.issue or "",
                    suggestion=c.suggestion or "",
                    author_id=c.author_id or "",
                    author_name=names.get(c.author_id, ""),
                    created_at=c.created_at,
                )
                for c in comments
            ],
        )

    submission_out: LineageSubmissionOut | None = None
    if submission is not None:
        submission_out = LineageSubmissionOut(
            id=submission.id,
            code=submission.code or "",
            status=submission.status or "approved",
            platform=submission.platform or "",
            account=submission.account or "",
            submitted_at=submission.submitted_at,
            result_at=submission.result_at,
            reject_text=submission.reject_text or "",
        )

    script_out: LineageScriptOut | None = None
    if script is not None:
        script_out = LineageScriptOut(
            id=script.id,
            title=script.title or "",
            category=script.category or "",
            owner_id=script.owner_id or "",
            owner_name=names.get(script.owner_id, ""),
        )

    version_out_model: LineageVersionOut | None = None
    references: list[ContentScriptBenchmarkOut] = []
    if version is not None:
        payload = version_out(version)
        version_out_model = LineageVersionOut(
            id=version.id,
            version_no=int(version.version_no or 0),
            framework_code=framework_code_of(version.segments),
            segments=list(payload.segments),
        )
        seen: set[tuple[Any, ...]] = set()
        for seg in payload.segments:
            for bench in seg.benchmark:
                key = (
                    bench.report_id,
                    bench.item_id,
                    bench.segment_index,
                    bench.shot_id,
                    bench.start_sec,
                    bench.end_sec,
                    bench.excerpt,
                )
                if key not in seen:
                    seen.add(key)
                    references.append(bench)
        for bench in payload.references:
            key = (
                bench.report_id,
                bench.item_id,
                bench.segment_index,
                bench.shot_id,
                bench.start_sec,
                bench.end_sec,
                bench.excerpt,
            )
            if key not in seen:
                seen.add(key)
                references.append(bench)
    return DeliverableLineageOut(
        work_order=work_out,
        review_order=review_out,
        submission=submission_out,
        script=script_out,
        version=version_out_model,
        references=references,
    )


async def get_deliverable(session: AsyncSession, deliverable_id: str) -> DeliverableDetailOut:
    row = await _load_deliverable(session, deliverable_id)
    base = (await _enrich(session, [row]))[0]
    return DeliverableDetailOut(
        **base.model_dump(),
        lineage=await _lineage(session, row),
    )


async def create_deliverable(
    session: AsyncSession, actor: CurrentUser, payload: DeliverableCreateIn
) -> DeliverableDetailOut:
    work = await session.get(TeardownWorkOrder, payload.work_order_id)
    if work is None:
        raise NotFound("制作单不存在")
    if work.status == "cancelled":
        raise InvalidState("已取消的制作单不能回填成片")
    link, storage, name, note = _clean_payload(
        link_url=payload.link_url,
        storage_key=payload.storage_key,
        file_name=payload.file_name,
        note=payload.note,
    )
    if payload.actual_method not in VALID_METHODS:
        raise BadRequest("不支持的实际做法")
    code = await next_object_code(session, "F")
    row = TeardownDeliverable(
        code=code,
        work_order_id=work.id,
        script_id=work.script_id,
        version_id=work.version_id,
        link_url=link,
        storage_key=storage,
        file_name=name,
        actual_method=payload.actual_method,
        duration_sec=payload.duration_sec,
        delivered_by=actor.id,
        delivered_at=utcnow(),
        note=note,
        recheck_status=None,
    )
    session.add(row)
    transitioned = work.status != "delivered"
    if transitioned:
        work.status = "delivered"
        work.updated_at = utcnow()
    await session.commit()
    if transitioned:
        await notifications.close_work_order_dispatch(work.id)
    return await get_deliverable(session, row.id)


async def update_deliverable(
    session: AsyncSession,
    actor: CurrentUser,
    deliverable_id: str,
    payload: DeliverableUpdateIn,
) -> DeliverableDetailOut:
    row = await _load_deliverable(session, deliverable_id)
    updates = payload.model_dump(exclude_unset=True)
    link = updates.get("link_url", row.link_url)
    storage = updates.get("storage_key", row.storage_key)
    name = updates.get("file_name", row.file_name)
    note = updates.get("note", row.note)
    link, storage, name, note = _clean_payload(
        link_url=link, storage_key=storage, file_name=name, note=note
    )
    row.link_url = link
    row.storage_key = storage
    row.file_name = name
    row.note = note
    if "actual_method" in updates and updates["actual_method"] is not None:
        if updates["actual_method"] not in VALID_METHODS:
            raise BadRequest("不支持的实际做法")
        row.actual_method = updates["actual_method"]
    if "duration_sec" in updates:
        row.duration_sec = updates["duration_sec"]
    row.updated_at = utcnow()
    await session.commit()
    return await get_deliverable(session, row.id)


async def get_deliverable_file(
    session: AsyncSession, deliverable_id: str
) -> tuple[str, str]:
    row = await _load_deliverable(session, deliverable_id)
    if not row.storage_key:
        raise NotFound("该成片没有上传文件")
    return row.storage_key, row.file_name or "成片文件"
