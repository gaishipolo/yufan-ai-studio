"""站内信服务：收件箱查询、未读计数、标记已读与投递。

收件箱方法只操作「收件人本人」的记录（接口层用 `actor.id` 传入），
不提供查别人收件箱的入口。投递（`deliver`）供服务间接口与本地通知发送器使用。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from core.logging import get_logger
from core.response import Page, PageParams
from db.base import utcnow
from modules.inbox.models import InboxMessage, InboxReceipt
from modules.inbox.schema import (
    InboxFeishuUrgentOut,
    InboxMessageOut,
    InboxNotificationOut,
    InboxReadAllOut,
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

    async def unread_count(self, user_id: str) -> int:
        total = await self.session.scalar(
            select(func.count())
            .select_from(InboxReceipt)
            .where(
                InboxReceipt.recipient_id == user_id,
                InboxReceipt.read_at.is_(None),
            )
        )
        return int(total or 0)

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
