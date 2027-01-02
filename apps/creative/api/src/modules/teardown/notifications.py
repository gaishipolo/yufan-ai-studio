"""创意拆解业务事件 → 站内信/待办（V9.2 P0 WP3）。

- 事件统一 `source = "teardown"`，`ref_key` 标识业务对象：
  `q:{Q id}` / `p:{P id}` / `rework:{script id}` / `w:{W id}:dispatch`；
- 只通过 `core.ports.notifications` / `core.ports.todos` 调用，不 import inbox / identity；
- 收件人：配置了 `INBOX_REMOTE_BASE_URL` 时由云端按权限码/姓名解析（云端权限是唯一来源），
  本地开发/全量测试回退现有 `reviewer_directory` / `user_directory` 端口；
- 公共函数全部吞掉异常只记日志：事件通知失败不能影响已提交的业务事务。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.ports.notifications import notify_users
from core.ports.reviewer_directory import get_reviewer_directory
from core.ports.todos import close_ref_todos, open_todo
from core.ports.user_directory import search_active_users
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownContentScript,
    TeardownContentScriptVersion,
    TeardownReviewOrder,
    TeardownWorkOrder,
    TeardownWorkOrderSegment,
)
from modules.teardown.remote_inbox import remote_recipients

logger = get_logger(__name__)

SOURCE = "teardown"

COMPLIANCE_PERMISSION = "teardown:compliance_manage"
REVIEW_PERMISSION = "teardown:review"


def _q_ref(submission_id: str) -> str:
    return f"q:{submission_id}"


def _p_ref(review_id: str) -> str:
    return f"p:{review_id}"


def _rework_ref(script_id: str) -> str:
    return f"rework:{script_id}"


def _dispatch_ref(work_order_id: str) -> str:
    return f"w:{work_order_id}:dispatch"


def _script_label(script: TeardownContentScript, version: TeardownContentScriptVersion) -> str:
    return f"{script.title or '未命名脚本'} · v{int(version.version_no or 0)}"


async def _recipients_by_permissions(
    session: AsyncSession,
    permission_codes: Sequence[str],
    *,
    exclude_ids: Sequence[str] = (),
) -> list[str]:
    excluded = {uid for uid in exclude_ids if uid}
    remote = await remote_recipients(
        permission_codes=permission_codes,
        exclude_user_ids=sorted(excluded),
    )
    if remote is not None:
        return [item.id for item in remote if item.id and item.id not in excluded]
    directory = get_reviewer_directory()
    if directory is None:
        return []
    found: dict[str, None] = {}
    for code in permission_codes:
        for ref in await directory.reviewers(session, code):
            if ref.id and ref.id not in excluded:
                found.setdefault(ref.id, None)
    return list(found)


async def _recipients_by_names(
    session: AsyncSession,
    names: Sequence[str],
    *,
    exclude_ids: Sequence[str] = (),
) -> list[str]:
    excluded = {uid for uid in exclude_ids if uid}
    clean = list(dict.fromkeys(name.strip() for name in names if name and name.strip()))
    if not clean:
        return []
    remote = await remote_recipients(
        names=clean,
        exclude_user_ids=sorted(excluded),
    )
    if remote is not None:
        return [item.id for item in remote if item.id and item.id not in excluded]
    found: dict[str, None] = {}
    for name in clean:
        rows, _ = await search_active_users(session, keyword=name, offset=0, limit=50)
        needle = name.casefold()
        for row in rows:
            if row.id in excluded:
                continue
            if row.username.casefold() != needle and (row.name or "").casefold() != needle:
                continue
            found.setdefault(row.id, None)
    return list(found)


async def _open_todos_and_notify(
    *,
    user_ids: Sequence[str],
    title: str,
    body: str,
    link_url: str,
    ref_key: str,
) -> None:
    ids = list(dict.fromkeys(uid for uid in user_ids if uid))
    if not ids:
        return
    for uid in ids:
        await open_todo(
            user_id=uid,
            title=title,
            body=body,
            link_url=link_url,
            source=SOURCE,
            ref_key=ref_key,
        )
    await notify_users(
        user_ids=ids,
        title=title,
        body=body,
        link_url=link_url,
        source=SOURCE,
    )


async def _notify_owner_rework(
    *,
    script: TeardownContentScript,
    title: str,
    body: str,
) -> None:
    owner = (script.owner_id or "").strip()
    if not owner:
        return
    await _open_todos_and_notify(
        user_ids=[owner],
        title=title,
        body=body,
        link_url=f"/teardown/scripts/{script.id}",
        ref_key=_rework_ref(script.id),
    )


async def notify_submission_created(
    session: AsyncSession,
    actor_id: str,
    submission: TeardownCardSubmission,
    script: TeardownContentScript,
    version: TeardownContentScriptVersion,
) -> None:
    """提交 Q：关闭该脚本的返工待办；给卡审管理员开待办并发站内信（排除操作人）。"""
    try:
        await close_ref_todos(SOURCE, _rework_ref(script.id))
        ids = await _recipients_by_permissions(
            session,
            [COMPLIANCE_PERMISSION],
            exclude_ids=[actor_id],
        )
        label = _script_label(script, version)
        platform = submission.platform or "未填"
        body = f"送审单 {submission.code} 已提交，请录入卡审结果（平台：{platform}）。"
        await _open_todos_and_notify(
            user_ids=ids,
            title=f"卡审待处理 · {label}",
            body=body,
            link_url="/teardown/compliance",
            ref_key=_q_ref(submission.id),
        )
    except Exception as exc:  # noqa: BLE001 - 通知失败不能影响业务
        logger.warning("提交 Q 通知失败（submission=%s）：%s", submission.id, exc)


async def notify_submission_result(
    session: AsyncSession,
    actor_id: str,
    submission: TeardownCardSubmission,
    script: TeardownContentScript,
    version: TeardownContentScriptVersion,
    review: TeardownReviewOrder | None = None,
) -> None:
    """录入 Q 结果：关闭 Q 待办；驳回通知 owner 返工；通过给审稿人开 P 待办。"""
    try:
        await close_ref_todos(SOURCE, _q_ref(submission.id))
        label = _script_label(script, version)
        if submission.status == "rejected":
            await _notify_owner_rework(
                script=script,
                title=f"送审驳回，需修改 · {label}",
                body=f"送审单 {submission.code} 被驳回：{submission.reject_text}",
            )
            return
        if submission.status != "approved" or review is None:
            return
        if review.status not in ("pending", "recheck"):
            return
        ids = await _recipients_by_permissions(
            session,
            [REVIEW_PERMISSION],
            exclude_ids=[actor_id],
        )
        await _open_todos_and_notify(
            user_ids=ids,
            title=f"待审稿 · {review.code} · {label}",
            body=f"送审单 {submission.code} 卡审通过，请审稿。",
            link_url=f"/teardown/reviews/{review.id}",
            ref_key=_p_ref(review.id),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Q 结果通知失败（submission=%s）：%s", submission.id, exc)


async def notify_review_decided(
    session: AsyncSession,
    actor_id: str,
    review: TeardownReviewOrder,
    script: TeardownContentScript,
    version: TeardownContentScriptVersion,
    decision: str,
    summary_note: str = "",
) -> None:
    """P 通过/退回：关闭 P 待办；退回通知 owner 返工，通过发站内信通知 owner。"""
    try:
        await close_ref_todos(SOURCE, _p_ref(review.id))
        owner = (script.owner_id or "").strip()
        if not owner:
            return
        label = _script_label(script, version)
        if decision == "returned":
            note = f"审稿单 {review.code} 已退回。{summary_note.strip()}".strip()
            await _notify_owner_rework(
                script=script,
                title=f"审稿退回，需修改 · {label}",
                body=note,
            )
            return
        if decision != "approved":
            return
        await notify_users(
            user_ids=[owner],
            title=f"审稿通过，可建制作单 · {label}",
            body=f"审稿单 {review.code} 已通过，可前往制作单建单。",
            link_url="/teardown/work-orders",
            source=SOURCE,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("P 决定通知失败（review=%s）：%s", review.id, exc)


async def notify_work_order_created(
    session: AsyncSession,
    actor_id: str,
    work_order: TeardownWorkOrder,
    script: TeardownContentScript,
    version: TeardownContentScriptVersion,
    segments: Sequence[TeardownWorkOrderSegment],
) -> None:
    """建 W：站内信通知脚本 owner（非本人操作时）；按名字匹配段执行人开派发待办。"""
    try:
        label = _script_label(script, version)
        link = f"/teardown/work-orders/{work_order.id}"
        owner = (script.owner_id or "").strip()
        if owner and owner != actor_id:
            await notify_users(
                user_ids=[owner],
                title=f"已生成制作单 {work_order.code} · {label}",
                body="制作单已创建，请查看派发与交付进度。",
                link_url=link,
                source=SOURCE,
            )
        names = sorted(
            {
                (seg.assignee_id or "").strip()
                for seg in segments
                if (seg.assignee_id or "").strip()
            }
        )
        if not names:
            return
        matched = await _recipients_by_names(session, names)
        await _open_todos_and_notify(
            user_ids=matched,
            title=f"制作单派发 · {work_order.code} · {label}",
            body="你被指定为制作单段位执行人，请查看制作单并交付。",
            link_url=link,
            ref_key=_dispatch_ref(work_order.id),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("建 W 通知失败（work_order=%s）：%s", work_order.id, exc)


async def notify_segments_dispatched(
    session: AsyncSession,
    work_order: TeardownWorkOrder,
    script: TeardownContentScript,
    version: TeardownContentScriptVersion,
    *,
    added_names: Sequence[str],
    removed_names: Sequence[str],
) -> None:
    """段位派发变更：新增执行人开待办+站内信；被移除的执行人关闭其派发待办。"""
    try:
        label = _script_label(script, version)
        link = f"/teardown/work-orders/{work_order.id}"
        ref_key = _dispatch_ref(work_order.id)
        added = [name.strip() for name in added_names if name and name.strip()]
        if added:
            matched = await _recipients_by_names(session, added)
            await _open_todos_and_notify(
                user_ids=matched,
                title=f"制作单派发 · {work_order.code} · {label}",
                body="你被指定为制作单段位执行人，请查看制作单并交付。",
                link_url=link,
                ref_key=ref_key,
            )
        removed = [name.strip() for name in removed_names if name and name.strip()]
        if removed:
            matched_removed = await _recipients_by_names(session, removed)
            for uid in matched_removed:
                await close_ref_todos(SOURCE, ref_key, user_id=uid)
    except Exception as exc:  # noqa: BLE001
        logger.warning("W 派发通知失败（work_order=%s）：%s", work_order.id, exc)


async def close_work_order_dispatch(work_order_id: str) -> None:
    """W 已交片/取消：关闭该制作单的全部派发待办。"""
    try:
        await close_ref_todos(SOURCE, _dispatch_ref(work_order_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("关闭 W 派发待办失败（work_order=%s）：%s", work_order_id, exc)
