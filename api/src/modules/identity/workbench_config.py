"""`user-workbench` 注入口的实现：读取个人资料里的 AI 工作台配置并解密密码。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.user_workbench import UserWorkbenchConfig
from infra.runtime_settings.crypto import decrypt_secret
from modules.identity.models import User


class IdentityUserWorkbench:
    async def get_config(self, session: AsyncSession, user_id: str) -> UserWorkbenchConfig | None:
        user = await session.get(User, user_id)
        if user is None:
            return None
        if not (user.workbench_username and user.workbench_password_enc):
            return None
        password = decrypt_secret(
            "user-workbench:" + user.id, user.workbench_password_enc
        )
        return UserWorkbenchConfig(
            username=user.workbench_username,
            password=password,
        )


USER_WORKBENCH = IdentityUserWorkbench()
