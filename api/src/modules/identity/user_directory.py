"""`UserDirectory` 注入口的身份模块实现：只读查询 users / roles / user_roles。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.user_directory import DirectoryRole, DirectoryUser
from modules.identity.models import Role, User, UserRole


def _job_roles_of(user: User) -> tuple[str, ...]:
    return tuple(code for code in (user.job_roles or "").split(",") if code)


class IdentityUserDirectory:
    """给站内信「发布消息」选人用的窄目录（不暴露密码、邮箱等敏感字段）。"""

    async def search_active_users(
        self,
        session: AsyncSession,
        *,
        keyword: str = "",
        role_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[Sequence[DirectoryUser], int]:
        stmt = select(User).where(User.is_active.is_(True))
        kw = keyword.strip()
        if kw:
            like = f"%{kw}%"
            stmt = stmt.where(or_(User.username.ilike(like), User.display_name.ilike(like)))
        if role_id:
            stmt = stmt.where(
                User.id.in_(select(UserRole.user_id).where(UserRole.role_id == role_id))
            )
        total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await session.scalars(
                stmt.order_by(User.display_name.asc(), User.username.asc())
                .offset(max(0, offset))
                .limit(max(1, min(limit, 100)))
            )
        ).all()
        role_names: dict[str, list[str]] = {}
        if rows:
            ids = [row.id for row in rows]
            pairs = (
                await session.execute(
                    select(UserRole.user_id, Role.name)
                    .join(Role, Role.id == UserRole.role_id)
                    .where(UserRole.user_id.in_(ids))
                    .order_by(Role.sort_order.asc(), Role.name.asc())
                )
            ).all()
            for user_id, role_name in pairs:
                role_names.setdefault(user_id, []).append(role_name)
        items = [
            DirectoryUser(
                id=row.id,
                username=row.username,
                name=row.display_name or row.username,
                job_roles=_job_roles_of(row),
                role_names=tuple(role_names.get(row.id, ())),
            )
            for row in rows
        ]
        return items, int(total or 0)

    async def list_roles(self, session: AsyncSession) -> Sequence[DirectoryRole]:
        roles = (
            await session.scalars(
                select(Role).order_by(Role.sort_order.asc(), Role.name.asc())
            )
        ).all()
        return [DirectoryRole(id=role.id, code=role.code, name=role.name) for role in roles]

    async def active_user_ids(
        self, session: AsyncSession, user_ids: Sequence[str]
    ) -> set[str]:
        if not user_ids:
            return set()
        rows = (
            await session.scalars(
                select(User.id).where(User.id.in_(list(user_ids)), User.is_active.is_(True))
            )
        ).all()
        return set(rows)
