"""审片人目录实现：遍历启用账号，用同一套 effective_permissions 判定。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.reviewer_directory import ReviewerRef
from modules.identity.models import User
from modules.identity.service import IdentityService


class SqlReviewerDirectory:
    async def reviewers(self, session: AsyncSession, permission: str) -> Sequence[ReviewerRef]:
        users = (
            await session.scalars(
                select(User).where(User.is_active.is_(True)).order_by(User.username)
            )
        ).all()
        service = IdentityService(session)
        result: list[ReviewerRef] = []
        for user in users:
            permissions = await service.effective_permissions(user.id)
            if "*" in permissions.effective or permission in permissions.effective:
                result.append(ReviewerRef(id=user.id, name=user.display_name or user.username))
        return result
