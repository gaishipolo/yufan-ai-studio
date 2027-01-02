"""站内信通知注入点：业务模块发站内信时不 import inbox 模块。

- 注册方：`apps/workbench/api/src/modules/inbox`（工作台产品模块，import 期注册
  本地实现，直接落云端 RDS）；创意服 `apps/creative/api/src/modules/teardown`
  在配置 `INBOX_REMOTE_BASE_URL` 时注册远端发送器，调云端 `/inbox/notifications`。
- 未注册时 `notify_users()` 返回 0（中性值）：只影响「有没有发出通知」，不影响
  业务动作本身；远端失败也只记日志、返回 0。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from core.ports.host import Port

__all__ = [
    "NotificationSender",
    "has_notification_sender",
    "notify_users",
    "register_notification_sender",
    "reset_notification_sender",
]


class NotificationSender(Protocol):
    """投递站内信。返回实际投递的收件人数（收件人去重后计数）。"""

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
    ) -> int: ...


#: 站内信发送注入口。单例：消息主库只能有一个。
_sender: Port[NotificationSender] = Port("notification-sender", multi=False)


def register_notification_sender(sender: NotificationSender) -> None:
    """注册站内信发送实现（由拥有消息主库的模块在 import 期调用）。"""
    _sender.provide(sender)


def reset_notification_sender() -> None:
    """仅测试使用：清掉注册，验证「无实现时返回 0」。"""
    _sender.reset()


def has_notification_sender() -> bool:
    return _sender.has()


async def notify_users(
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
    """给一组用户发站内信；没有注册实现时返回 0（中性值，不抛异常）。"""
    sender = _sender.single()
    if sender is None:
        return 0
    return await sender.send(
        user_ids=user_ids,
        title=title,
        body=body,
        link_url=link_url,
        source=source,
        kind=kind,
        sender_id=sender_id,
        sender_name=sender_name,
    )
