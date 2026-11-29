"""身份模块对 `PermissionDirectory` 的实现。"""

from __future__ import annotations

from db.session import get_session_factory
from modules.identity.service import IdentityService


class IdentityPermissionDirectory:
    async def permissions_of(self, user_id: str) -> frozenset[str] | None:
        async with get_session_factory()() as session:
            identity = await IdentityService(session).resolve_identity(user_id)
            if identity is None or not identity.user.is_active:
                return None
            return frozenset(identity.permissions)
