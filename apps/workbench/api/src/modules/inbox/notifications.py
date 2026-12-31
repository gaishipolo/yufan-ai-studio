"""站内信通知注入点的本地实现：写云端消息主库（独立会话）。"""

from __future__ import annotations

from collections.abc import Sequence

from db.session import get_session_factory
from modules.inbox.service import InboxService


class LocalNotificationSender:
    """`core.ports.notifications.NotificationSender` 的云端实现。"""

    async def send(
        self,
        *,
        user_ids: Sequence[str],
        title: str,
        body: str = "",
        link_url: str | None = None,
        source: str = "",
        kind: str = "system",
        sender_id: str | None = None,
        sender_name: str = "",
    ) -> int:
        async with get_session_factory()() as session:
            result = await InboxService(session).deliver(
                recipient_ids=user_ids,
                title=title,
                body=body,
                link_url=link_url,
                source=source,
                kind=kind,
                sender_id=sender_id,
                sender_name=sender_name,
            )
            return result.delivered
