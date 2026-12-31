"""站内信（消息中心）模块：云端唯一的消息主库（工作台产品模块）。

- 主库在云端 RDS；创意服（局域网）不加载本模块，通过 `/api/v1/inbox/*`
  远端代理读写云端（见 api/remote_proxy.py）。
- import 期把 `LocalNotificationSender` 注册进 `core.ports.notifications`：
  业务模块调 `notify_users()` 即可发站内信，不用 import 本模块。
"""

from api.module import ModuleSpec
from core.pages import PageSpec
from core.ports.notifications import register_notification_sender
from core.ports.todos import register_todo_writer
from modules.inbox.notifications import LocalNotificationSender, LocalTodoWriter
from modules.inbox.permissions import SPECS
from modules.inbox.router import router

register_notification_sender(LocalNotificationSender())
register_todo_writer(LocalTodoWriter())

module = ModuleSpec(
    name="inbox",
    router=router,
    tags=["消息中心"],
    description="站内信与待办：收件箱、合并未读数、待办与通知投递",
    permissions=SPECS,
    # 消息与待办页（前端 /messages，shared 模块 inbox）：入口页面码与接口码 inbox:read 分开。
    pages=(
        PageSpec(
            code="page:inbox",
            name="消息与待办",
            route="/messages",
        ),
    ),
)

__all__ = ["module"]
