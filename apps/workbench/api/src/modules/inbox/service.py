"""站内信服务：收件箱查询、未读计数、标记已读与投递。

收件箱方法只操作「收件人本人」的记录（接口层用 `actor.id` 传入），
不提供查别人收件箱的入口。投递（`deliver`）供服务间接口与本地通知发送器使用。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, NotFound
from core.logging import get_logger
from core.response import Page, PageParams
from db.base import utcnow
from modules.inbox.models import InboxMessage, InboxReceipt, InboxTodo
from modules.inbox.schema import (
    InboxFeishuUrgentOut,
    InboxMessageOut,
    InboxNotificationOut,
    InboxReadAllOut,
    InboxRecentItemOut,
    InboxRecipientOut,
    InboxRecipientRefOut,
    InboxRecipientRoleOut,
    InboxSendIn,
    InboxTodoOut,
)

logger = get_logger(__name__)


class InboxService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for(
        self, user_id: str, page: PageParams, *, unread_only: bool = False
    ) -> Page[InboxMessageOut]:
        stmt = (
            select(InboxMessage, InboxReceipt.read_at)
            .join(InboxReceipt, InboxReceipt.message_id == InboxMessage.id)
            .where(InboxReceipt.recipient_id == user_id)
        )
        if unread_only:
            stmt = stmt.where(InboxReceipt.read_at.is_(None))
        # 排序键以主键收尾：同一时间戳的行翻页边界上顺序才稳定
        stmt = stmt.order_by(InboxMessage.created_at.desc(), InboxMessage.id.desc())
        total = await self.session.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await self.session.execute(stmt.offset(page.offset).limit(page.limit))).all()
        items = [self._to_out(message, read_at) for message, read_at in rows]
        return Page.create(items, int(total or 0), page)

    async def unread_message_count(self, user_id: str) -> int:
        total = await self.session.scalar(
            select(func.count())
            .select_from(InboxReceipt)
            .where(
                InboxReceipt.recipient_id == user_id,
                InboxReceipt.read_at.is_(None),
            )
        )
        return int(total or 0)

    async def pending_todo_count(self, user_id: str) -> int:
        total = await self.session.scalar(
            select(func.count())
            .select_from(InboxTodo)
            .where(
                InboxTodo.user_id == user_id,
                InboxTodo.status == "pending",
            )
        )
        return int(total or 0)

    async def recent_unread(self, user_id: str, limit: int = 3) -> list[InboxRecentItemOut]:
        """最近未读：未读消息 + 待处理待办，按创建时间倒序取前 limit 条。"""
        message_stmt = (
            select(InboxMessage)
            .join(InboxReceipt, InboxReceipt.message_id == InboxMessage.id)
            .where(
                InboxReceipt.recipient_id == user_id,
                InboxReceipt.read_at.is_(None),
            )
            .order_by(InboxMessage.created_at.desc(), InboxMessage.id.desc())
            .limit(limit)
        )
        messages = (await self.session.scalars(message_stmt)).all()
        todo_stmt = (
            select(InboxTodo)
            .where(InboxTodo.user_id == user_id, InboxTodo.status == "pending")
            .order_by(InboxTodo.created_at.desc(), InboxTodo.id.desc())
            .limit(limit)
        )
        todos = (await self.session.scalars(todo_stmt)).all()
        items: list[InboxRecentItemOut] = [
            InboxRecentItemOut(
                kind="message",
                id=item.id,
                title=item.title,
                source=item.source,
                created_at=item.created_at,
                link_url=item.link_url,
            )
            for item in messages
        ] + [
            InboxRecentItemOut(
                kind="todo",
                id=item.id,
                title=item.title,
                source=item.source,
                created_at=item.created_at,
                link_url=item.link_url,
            )
            for item in todos
        ]
        items.sort(key=lambda entry: entry.created_at, reverse=True)
        return items[:limit]

    async def list_todos(
        self, user_id: str, page: PageParams, *, status: str | None = None
    ) -> Page[InboxTodoOut]:
        stmt = select(InboxTodo).where(InboxTodo.user_id == user_id)
        if status in ("pending", "done"):
            stmt = stmt.where(InboxTodo.status == status)
        else:
            stmt = stmt.where(InboxTodo.status != "cancelled")
        stmt = stmt.order_by(InboxTodo.created_at.desc(), InboxTodo.id.desc())
        total = await self.session.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await self.session.scalars(stmt.offset(page.offset).limit(page.limit))
        ).all()
        return Page.create([self._todo_out(item) for item in rows], int(total or 0), page)

    async def set_todo_status(
        self, user_id: str, todo_id: str, *, done: bool
    ) -> InboxTodoOut:
        todo = await self.session.scalar(
            select(InboxTodo).where(
                InboxTodo.id == todo_id,
                InboxTodo.user_id == user_id,
            )
        )
        if todo is None or todo.status == "cancelled":
            raise NotFound("待办不存在")
        if done and todo.status != "done":
            todo.status = "done"
            todo.done_at = utcnow()
        elif not done and todo.status == "done":
            todo.status = "pending"
            todo.done_at = None
        out = self._todo_out(todo)
        await self.session.commit()
        return out

    async def open_todo(
        self,
        *,
        user_id: str,
        title: str,
        body: str = "",
        link_url: str | None = None,
        source: str = "",
        task_order_id: str | None = None,
        step_id: str | None = None,
        ref_key: str | None = None,
    ) -> str:
        key = (ref_key or "").strip()[:80] or None
        src = source[:32]
        if key:
            existing = await self.session.scalar(
                select(InboxTodo)
                .where(
                    InboxTodo.source == src,
                    InboxTodo.ref_key == key,
                    InboxTodo.user_id == user_id,
                )
                .order_by(InboxTodo.created_at.desc(), InboxTodo.id.desc())
                .limit(1)
            )
            if existing is not None:
                existing.title = title[:200]
                existing.body = body
                existing.link_url = link_url
                existing.status = "pending"
                existing.done_at = None
                existing.updated_at = utcnow()
                await self.session.commit()
                return existing.id
        todo = InboxTodo(
            user_id=user_id,
            title=title[:200],
            body=body,
            link_url=link_url,
            source=src,
            ref_key=key,
            task_order_id=task_order_id,
            step_id=step_id,
            status="pending",
        )
        self.session.add(todo)
        await self.session.flush()
        todo_id = todo.id
        await self.session.commit()
        return todo_id

    async def close_step_todos(self, step_id: str, *, cancelled: bool = False) -> int:
        result = await self.session.execute(
            update(InboxTodo)
            .where(InboxTodo.step_id == step_id, InboxTodo.status == "pending")
            .values(
                status="cancelled" if cancelled else "done",
                done_at=utcnow(),
            )
        )
        await self.session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    async def close_order_todos(
        self, task_order_id: str, *, cancelled: bool = False
    ) -> int:
        result = await self.session.execute(
            update(InboxTodo)
            .where(
                InboxTodo.task_order_id == task_order_id,
                InboxTodo.status == "pending",
            )
            .values(
                status="cancelled" if cancelled else "done",
                done_at=utcnow(),
            )
        )
        await self.session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    async def close_ref_todos(
        self,
        source: str,
        ref_key: str,
        *,
        user_id: str | None = None,
        cancelled: bool = False,
    ) -> int:
        key = (ref_key or "").strip()[:80]
        if not key:
            return 0
        stmt = update(InboxTodo).where(
            InboxTodo.source == source[:32],
            InboxTodo.ref_key == key,
            InboxTodo.status == "pending",
        )
        uid = (user_id or "").strip()
        if uid:
            stmt = stmt.where(InboxTodo.user_id == uid)
        result = await self.session.execute(
            stmt.values(
                status="cancelled" if cancelled else "done",
                done_at=utcnow(),
            )
        )
        await self.session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    async def close_todo(self, todo_id: str, *, cancelled: bool = False) -> int:
        todo = await self.session.get(InboxTodo, todo_id)
        if todo is None or todo.status != "pending":
            return 0
        todo.status = "cancelled" if cancelled else "done"
        todo.done_at = utcnow()
        todo.updated_at = utcnow()
        await self.session.commit()
        return 1

    async def service_recipients(
        self,
        *,
        permission_codes: Sequence[str],
        names: Sequence[str],
        exclude_user_ids: Sequence[str] = (),
    ) -> list[InboxRecipientRefOut]:
        """服务间取人：按权限码（任一命中）与姓名/账号精确匹配启用用户并去重。"""
        from core.ports.reviewer_directory import get_reviewer_directory
        from core.ports.user_directory import search_active_users

        codes = list(
            dict.fromkeys(
                code.strip() for code in permission_codes if code and code.strip()
            )
        )
        wanted_names = list(
            dict.fromkeys(name.strip() for name in names if name and name.strip())
        )
        if not codes and not wanted_names:
            raise BadRequest("至少提供权限码或名字")
        excluded = {
            uid.strip() for uid in exclude_user_ids if uid and uid.strip()
        }
        found: dict[str, InboxRecipientRefOut] = {}

        directory = get_reviewer_directory()
        if directory is not None and codes:
            for code in codes:
                for ref in await directory.reviewers(self.session, code):
                    if ref.id in excluded:
                        continue
                    found.setdefault(
                        ref.id,
                        InboxRecipientRefOut(id=ref.id, name=ref.name, username=""),
                    )

        for name in wanted_names:
            needle = name.casefold()
            offset = 0
            while True:
                rows, total = await search_active_users(
                    self.session, keyword=name, offset=offset, limit=100
                )
                if not rows:
                    break
                for row in rows:
                    if row.id in excluded:
                        continue
                    if row.username.casefold() != needle and row.name.casefold() != needle:
                        continue
                    found[row.id] = InboxRecipientRefOut(
                        id=row.id,
                        name=row.name or row.username,
                        username=row.username,
                    )
                offset += len(rows)
                if offset >= total:
                    break
        return sorted(found.values(), key=lambda item: (item.name, item.id))

    @staticmethod
    def _todo_out(todo: InboxTodo) -> InboxTodoOut:
        return InboxTodoOut(
            id=todo.id,
            title=todo.title,
            body=todo.body,
            link_url=todo.link_url,
            source=todo.source,
            task_order_id=todo.task_order_id,
            step_id=todo.step_id,
            status=todo.status,  # type: ignore[arg-type]
            created_at=todo.created_at,
            done_at=todo.done_at,
        )

    async def mark_read(self, user_id: str, message_id: str) -> InboxMessageOut:
        receipt = await self.session.scalar(
            select(InboxReceipt).where(
                InboxReceipt.message_id == message_id,
                InboxReceipt.recipient_id == user_id,
            )
        )
        if receipt is None:
            raise NotFound("消息不存在")
        message = await self.session.get(InboxMessage, message_id)
        if message is None:
            raise NotFound("消息不存在")
        if receipt.read_at is None:
            receipt.read_at = utcnow()
            # commit 前先构造出参：提交后 ORM 属性会过期，异步会话里再读会炸
            out = self._to_out(message, receipt.read_at)
            await self.session.commit()
            return out
        return self._to_out(message, receipt.read_at)

    async def mark_all_read(self, user_id: str) -> InboxReadAllOut:
        result = await self.session.execute(
            update(InboxReceipt)
            .where(
                InboxReceipt.recipient_id == user_id,
                InboxReceipt.read_at.is_(None),
            )
            .values(read_at=utcnow())
        )
        await self.session.commit()
        updated = int(getattr(result, "rowcount", 0) or 0)
        return InboxReadAllOut(updated=updated)

    async def send_message(self, payload: InboxSendIn, actor: CurrentUser) -> InboxNotificationOut:
        """管理员/授权人发布消息通知：校验收件人仍为启用用户后按站内信投递。"""
        from core.ports.user_directory import active_user_ids

        ids = list(
            dict.fromkeys(
                rid.strip() for rid in payload.recipient_ids if rid and rid.strip()
            )
        )
        if not ids:
            raise BadRequest("至少选择一名接收人")
        active = await active_user_ids(self.session, ids)
        if active is not None and any(rid not in active for rid in ids):
            raise BadRequest("部分接收人不存在或已停用，请刷新后重试")
        channels = ["inbox", "feishu_urgent"] if payload.feishu_urgent else ["inbox"]
        return await self.deliver(
            recipient_ids=ids,
            title=payload.title,
            body=payload.body,
            source="workbench",
            kind="direct",
            sender_id=actor.id,
            sender_name=actor.name,
            channels=channels,
        )

    async def list_recipients(
        self,
        page: PageParams,
        *,
        keyword: str = "",
        role_id: str | None = None,
    ) -> Page[InboxRecipientOut]:
        from core.ports.user_directory import search_active_users

        rows, total = await search_active_users(
            self.session,
            keyword=keyword,
            role_id=role_id,
            offset=page.offset,
            limit=page.limit,
        )
        items = [
            InboxRecipientOut(
                id=row.id,
                username=row.username,
                display_name=row.name,
                job_roles=list(row.job_roles),
                role_names=list(row.role_names),
            )
            for row in rows
        ]
        return Page.create(items, total, page)

    async def list_recipient_roles(self) -> list[InboxRecipientRoleOut]:
        from core.ports.user_directory import list_roles

        return [
            InboxRecipientRoleOut(id=role.id, code=role.code, name=role.name)
            for role in await list_roles(self.session)
        ]

    async def deliver(
        self,
        *,
        recipient_ids: Sequence[str],
        title: str,
        body: str = "",
        link_url: str | None = None,
        source: str = "",
        kind: str = "system",
        sender_id: str | None = None,
        sender_name: str = "",
        channels: Sequence[str] | None = None,
    ) -> InboxNotificationOut:
        ids = list(dict.fromkeys(rid.strip() for rid in recipient_ids if rid and rid.strip()))
        message = InboxMessage(
            kind=kind,
            sender_id=sender_id,
            sender_name=sender_name,
            title=title,
            body=body,
            source=source,
            link_url=link_url,
        )
        self.session.add(message)
        await self.session.flush()
        for recipient_id in ids:
            self.session.add(InboxReceipt(message_id=message.id, recipient_id=recipient_id))
        message_id = message.id
        await self.session.commit()
        # 站内信已落库（权威记录）；飞书加急是额外渠道，失败不影响上面这条
        urgent: InboxFeishuUrgentOut | None = None
        if channels and "feishu_urgent" in set(channels):
            urgent = await self._push_feishu_urgent(ids, title=title, body=body)
        return InboxNotificationOut(
            message_id=message_id, delivered=len(ids), feishu_urgent=urgent
        )

    async def _push_feishu_urgent(
        self, recipient_ids: Sequence[str], *, title: str, body: str
    ) -> InboxFeishuUrgentOut:
        """给已绑定飞书的收件人发一条应用消息并做应用内加急。

        未绑定飞书的收件人记入 `skipped`；单个人的发送/加急失败只记入 `failed`，
        不能把已落库的站内信拖成 500。
        """
        from core.ports.user_feishu import feishu_open_ids
        from infra import feishu

        open_ids = await feishu_open_ids(recipient_ids)
        text = f"【站内信】{title}" + (f"\n{body}" if body else "")
        delivered = skipped = failed = 0
        errors: list[str] = []
        for user_id in recipient_ids:
            open_id = open_ids.get(user_id) or ""
            if not open_id:
                skipped += 1
                continue
            try:
                message_id = await feishu.send_text(receive_id=open_id, text=text)
                await feishu.urgent_app(message_id=message_id, user_id=open_id)
                delivered += 1
            except Exception as exc:  # noqa: BLE001 - 飞书失败不能拖垮站内信
                failed += 1
                if len(errors) < 5:
                    errors.append(f"{user_id}: {exc}")
                logger.warning("飞书加急通知失败（user=%s）：%s", user_id, exc)
        return InboxFeishuUrgentOut(
            requested=len(recipient_ids),
            delivered=delivered,
            skipped=skipped,
            failed=failed,
            errors=errors,
        )

    @staticmethod
    def _to_out(message: InboxMessage, read_at: datetime | None) -> InboxMessageOut:
        return InboxMessageOut(
            id=message.id,
            kind=message.kind,  # type: ignore[arg-type]
            sender_id=message.sender_id,
            sender_name=message.sender_name,
            title=message.title,
            body=message.body,
            source=message.source,
            link_url=message.link_url,
            created_at=message.created_at,
            read_at=read_at,
        )
