"""站内信（消息中心）模块：云端唯一的消息主库（工作台产品模块）。

- 主库在云端 RDS；创意服（局域网）不加载本模块，通过 `/api/v1/inbox/*`
  远端代理读写云端（见 api/remote_proxy.py）。
- import 期把 `LocalNotificationSender` 注册进 `core.ports.notifications`：
  业务模块调 `notify_users()` 即可发站内信，不用 import 本模块。
"""

from api.module import ModuleSpec
from core.ports.notifications import register_notification_sender
from modules.inbox.notifications import LocalNotificationSender
from modules.inbox.permissions import SPECS
from modules.inbox.router import router

register_notification_sender(LocalNotificationSender())

module = ModuleSpec(
    name="inbox",
    router=router,
    tags=["消息中心"],
    description="站内信：收件箱、未读数、已读与服务间通知投递",
    permissions=SPECS,
)

__all__ = ["module"]
