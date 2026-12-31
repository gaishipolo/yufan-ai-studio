"""站内信模块的权限点。"""

from __future__ import annotations

from typing import Final

from core.permissions import PermissionSpec

PERM_READ: Final = "inbox:read"
PERM_SEND: Final = "inbox:send"

SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        PERM_READ,
        "查看个人消息",
        group="消息中心",
        description="查看自己的站内信与待办、未读数与待办汇总、标记已读、完成/重新打开待办",
        pages=("page:inbox",),
    ),
    PermissionSpec(
        PERM_SEND,
        "发布消息通知",
        group="消息中心",
        description="向所选系统用户发布站内信通知（可选同时发飞书应用内加急）",
        pages=("page:inbox",),
    ),
)
