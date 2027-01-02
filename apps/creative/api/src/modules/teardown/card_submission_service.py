"""送审单 Q 服务（V9.2 10）：列表 / 基于通过正式预检的版本提交 / 录入通过或驳回结果。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, InvalidState, NotFound
from core.ports.org_directory import user_names
from db.base import utcnow
from modules.teardown import notifications
from modules.teardown.compliance_schema import (
    CardSubmissionCountsOut,
    CardSubmissionCreateIn,
    CardSubmissionListOut,
    CardSubmissionOut,
    CardSubmissionResultIn,
    ComplianceCheckIn,
)
from modules.teardown.compliance_service import run_check
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownContentScript,
    TeardownContentScriptVersion,
)
from modules.teardown.object_code import next_object_code
from modules.teardown.review_order_service import create_review_order_from_q

_STATUSES = ("pending_submit", "submitted", "approved", "rejected")


def _clean_attachments(values: list[Any]) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        if not isinstance(raw, str):
            continue
        item = raw.strip()
        if not item:
            continue
        if len(item) > 500:
            raise BadRequest("截图链接不能超过 500 字")
        if item not in out:
            out.append(item)
    if len(out) > 10:
        raise BadRequest("驳回截图链接最多 10 条")
    return out


def _submission_out(
    row: TeardownCardSubmission,
    *,
    script_title: str = "",
    version_no: int = 0,
    submitted_by_name: str = "",
    result_by_name: str = "",
) -> CardSubmissionOut:
    return CardSubmissionOut(
        id=row.id,
        code=row.code or "",
        script_id=row.script_id or "",
        script_title=script_title,
        version_id=row.version_id or "",
        version_no=version_no,
        platform=row.platform or "",
        account=row.account or "",
        precheck_id=row.precheck_id or "",
        status=row.status or "submitted",
        submitted_by=row.submitted_by or "",
        submitted_by_name=submitted_by_name,
        submitted_at=row.submitted_at,
        result_by=row.result_by or "",
        result_by_name=result_by_name,
        result_at=row.result_at,
        reject_text=row.reject_text or "",
        reject_attachments=[
            str(item) for item in (row.reject_attachments or []) if isinstance(item, str)
        ],
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _enrich(
    session: AsyncSession, rows: list[TeardownCardSubmission]
) -> list[CardSubmissionOut]:
    if not rows:
        return []
    script_ids = {row.script_id for row in rows if row.script_id}
    version_ids = {row.version_id for row in rows if row.version_id}
    scripts = (
        {
            row.id: row
            for row in await session.scalars(
                select(TeardownContentScript).where(TeardownContentScript.id.in_(script_ids))
            )
        }
        if script_ids
        else {}
    )
    versions = (
        {
            row.id: row
            for row in await session.scalars(
                select(TeardownContentScriptVersion).where(
                    TeardownContentScriptVersion.id.in_(version_ids)
                )
            )
        }
        if version_ids
        else {}
    )
    user_ids = {row.submitted_by for row in rows if row.submitted_by}
    user_ids |= {row.result_by for row in rows if row.result_by}
    names = await user_names(session, list(user_ids)) if user_ids else {}
    out: list[CardSubmissionOut] = []
    for row in rows:
        script = scripts.get(row.script_id)
        version = versions.get(row.version_id)
        out.append(
            _submission_out(
                row,
                script_title=script.title if script is not None else "",
                version_no=int(version.version_no) if version is not None else 0,
                submitted_by_name=names.get(row.submitted_by, ""),
                result_by_name=names.get(row.result_by, ""),
            )
        )
    return out


async def get_submission(session: AsyncSession, submission_id: str) -> CardSubmissionOut:
    row = await session.get(TeardownCardSubmission, submission_id)
    if row is None:
        raise NotFound("送审单不存在")
    return (await _enrich(session, [row]))[0]


async def list_submissions(
    session: AsyncSession,
    *,
    status: str = "all",
    script_id: str = "",
    version_id: str = "",
    page: int = 1,
    page_size: int = 20,
) -> CardSubmissionListOut:
    base_conditions: list[Any] = []
    if script_id:
        base_conditions.append(TeardownCardSubmission.script_id == script_id)
    if version_id:
        base_conditions.append(TeardownCardSubmission.version_id == version_id)

    counts_raw = await session.execute(
        select(TeardownCardSubmission.status, func.count(TeardownCardSubmission.id))
        .where(*base_conditions)
        .group_by(TeardownCardSubmission.status)
    )
    counts_map = {str(key): int(value) for key, value in counts_raw.all()}
    counts = CardSubmissionCountsOut(
        total=sum(counts_map.values()),
        pending_submit=counts_map.get("pending_submit", 0),
        submitted=counts_map.get("submitted", 0),
        approved=counts_map.get("approved", 0),
        rejected=counts_map.get("rejected", 0),
    )

    conditions = list(base_conditions)
    if status in _STATUSES:
        conditions.append(TeardownCardSubmission.status == status)
    total = int(
        await session.scalar(
            select(func.count(TeardownCardSubmission.id)).where(*conditions)
        )
        or 0
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        await session.scalars(
            select(TeardownCardSubmission)
            .where(*conditions)
            .order_by(
                TeardownCardSubmission.updated_at.desc(),
                TeardownCardSubmission.created_at.desc(),
                TeardownCardSubmission.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return CardSubmissionListOut(
        items=await _enrich(session, rows),
        total=total,
        page=page,
        page_size=page_size,
        counts=counts,
    )


async def create_submission(
    session: AsyncSession, actor: CurrentUser, payload: CardSubmissionCreateIn
) -> CardSubmissionOut:
    version = await session.get(TeardownContentScriptVersion, payload.version_id)
    if version is None:
        raise NotFound("脚本版本不存在")
    script = await session.get(TeardownContentScript, version.script_id)
    if script is None:
        raise NotFound("脚本不存在")
    platform = (payload.platform or "").strip()
    if not platform:
        raise BadRequest("请填写送审平台")
    account = (payload.account or "").strip()
    # 提交前对目标版本做正式预检并落库；高/中风险未清零直接拒绝
    check = await run_check(
        session, actor, ComplianceCheckIn(version_id=version.id, persist=True)
    )
    if not check.passed:
        raise InvalidState(
            f"预检未通过：高风险 {check.high} 项、中风险 {check.medium} 项未清零，请先修改再提交",
            details={
                "checkId": check.id,
                "high": check.high,
                "medium": check.medium,
                "low": check.low,
            },
        )
    code = await next_object_code(session, "Q")
    row = TeardownCardSubmission(
        code=code,
        script_id=script.id,
        version_id=version.id,
        platform=platform[:60],
        account=account[:60],
        precheck_id=check.id,
        status="submitted",
        submitted_by=actor.id,
        submitted_at=utcnow(),
        reject_text="",
        reject_attachments=[],
    )
    session.add(row)
    await session.commit()
    await notifications.notify_submission_created(actor.id, row, script, version)
    return await get_submission(session, row.id)


async def record_submission_result(
    session: AsyncSession,
    actor: CurrentUser,
    submission_id: str,
    payload: CardSubmissionResultIn,
) -> CardSubmissionOut:
    row = await session.get(TeardownCardSubmission, submission_id)
    if row is None:
        raise NotFound("送审单不存在")
    if row.status != "submitted":
        raise InvalidState("只能给审核中的送审单录入结果")
    if payload.result == "rejected":
        reject_text = (payload.reject_text or "").strip()
        if not reject_text:
            raise BadRequest("驳回必须填写驳回原文")
        new_status = "rejected"
        stored_text = reject_text[:2000]
        stored_attachments = _clean_attachments(list(payload.reject_attachments))
    else:
        new_status = "approved"
        stored_text = ""
        stored_attachments = []
    now = utcnow()
    # 条件 UPDATE 原子占用「审核中」状态：并发请求只有一个 rowcount=1，
    # 避免通过/驳回互相覆盖，也避免驳回后仍生成 P。
    updated = await session.execute(
        update(TeardownCardSubmission)
        .where(
            TeardownCardSubmission.id == submission_id,
            TeardownCardSubmission.status == "submitted",
        )
        .values(
            status=new_status,
            reject_text=stored_text,
            reject_attachments=stored_attachments,
            result_by=actor.id,
            result_at=now,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if int(getattr(updated, "rowcount", 0) or 0) != 1:
        await session.rollback()
        raise InvalidState("只能给审核中的送审单录入结果")
    await session.refresh(row)
    review = None
    if row.status == "approved":
        # 第二道闸门：卡审通过自动为这个版本生成审稿单 P（同一版本只建一张）
        review = await create_review_order_from_q(session, actor, row)
    await session.commit()
    script = await session.get(TeardownContentScript, row.script_id)
    version = await session.get(TeardownContentScriptVersion, row.version_id)
    if script is not None and version is not None:
        await notifications.notify_submission_result(
            actor.id, row, script, version, review
        )
    return await get_submission(session, row.id)
