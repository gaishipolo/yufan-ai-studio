"""站内信通知注入点的本地实现：写云端消息主库（独立会话）。"""

from __future__ import annotations

from collections.abc import Sequence

from db.session import get_session_factory
from modules.inbox.service import InboxService


class LocalTodoWriter:
    """`core.ports.todos.TodoWriter` 的云端实现：写 inbox_todos（独立会话）。"""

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
    ) -> str | None:
        async with get_session_factory()() as session:
            return await InboxService(session).open_todo(
                user_id=user_id,
                title=title,
                body=body,
                link_url=link_url,
                source=source,
                task_order_id=task_order_id,
                step_id=step_id,
                ref_key=ref_key,
            )

    async def close_step_todos(self, step_id: str, *, cancelled: bool = False) -> int:
        async with get_session_factory()() as session:
            return await InboxService(session).close_step_todos(
                step_id, cancelled=cancelled
            )

    async def close_order_todos(
        self, task_order_id: str, *, cancelled: bool = False
    ) -> int:
        async with get_session_factory()() as session:
            return await InboxService(session).close_order_todos(
                task_order_id, cancelled=cancelled
            )

    async def close_ref_todos(
        self,
        source: str,
        ref_key: str,
        *,
        user_id: str | None = None,
        cancelled: bool = False,
    ) -> int:
        async with get_session_factory()() as session:
            return await InboxService(session).close_ref_todos(
                source, ref_key, user_id=user_id, cancelled=cancelled
            )

    async def close_todo(self, todo_id: str, *, cancelled: bool = False) -> int:
        async with get_session_factory()() as session:
            return await InboxService(session).close_todo(todo_id, cancelled=cancelled)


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
