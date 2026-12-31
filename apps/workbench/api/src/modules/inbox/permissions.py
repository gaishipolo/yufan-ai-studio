"""站内信模块的权限点。"""

from __future__ import annotations

from typing import Final

from core.permissions import PermissionSpec

PERM_READ: Final = "inbox:read"

SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        PERM_READ,
        "查看个人消息",
        group="消息中心",
        description="查看自己的站内信收件箱与未读数、标记已读",
    ),
)
