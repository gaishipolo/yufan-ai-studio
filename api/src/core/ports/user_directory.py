"""用户目录注入口：给需要「选择人」的业务模块提供启用用户的窄查询。

站内信发布消息要给有 `inbox:send` 权限的人一个选人列表，但这些人未必有
`identity:read`（用户与权限页的接口码）。业务模块之间又不允许互相 import，
所以由 identity 注册一份只读查询：按姓名/账号搜索启用用户、按角色筛选、
列角色清单、校验收件人是否仍启用。

未注册时返回中性值：搜索返回空页、角色清单为空、active_user_ids 返回 None
（调用方跳过收件人存在性校验，消息照常按传入 ID 投递）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.host import Port

__all__ = [
    "DirectoryRole",
    "DirectoryUser",
    "UserDirectory",
    "active_user_ids",
    "has_user_directory",
    "list_roles",
    "register_user_directory",
    "reset_user_directory",
    "search_active_users",
]


@dataclass(frozen=True, slots=True)
class DirectoryUser:
    """选人列表里的一个启用用户（只暴露选人需要的展示字段）。"""

    id: str
    username: str
    name: str
    job_roles: tuple[str, ...] = ()
    role_names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DirectoryRole:
    """角色筛选选项。"""

    id: str
    code: str
    name: str


@runtime_checkable
class UserDirectory(Protocol):
    async def search_active_users(
        self,
        session: AsyncSession,
        *,
        keyword: str = "",
        role_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[Sequence[DirectoryUser], int]:
        """搜索启用用户：`keyword` 匹配姓名或账号；`role_id` 按角色筛选。"""
        ...

    async def list_roles(self, session: AsyncSession) -> Sequence[DirectoryRole]: ...

    async def active_user_ids(
        self, session: AsyncSession, user_ids: Sequence[str]
    ) -> set[str]:
        """返回入参里仍然存在且启用的用户 id。"""
        ...


_directory: Port[UserDirectory] = Port("user-directory", multi=False)


def register_user_directory(impl: UserDirectory) -> UserDirectory:
    return _directory.provide(impl, owner="modules.identity")


def reset_user_directory() -> None:
    _directory.reset()


def has_user_directory() -> bool:
    return _directory.has()


async def search_active_users(
    session: AsyncSession,
    *,
    keyword: str = "",
    role_id: str | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[list[DirectoryUser], int]:
    impl = _directory.single()
    if impl is None:
        return [], 0
    rows, total = await impl.search_active_users(
        session, keyword=keyword, role_id=role_id, offset=offset, limit=limit
    )
    return list(rows), int(total)


async def list_roles(session: AsyncSession) -> list[DirectoryRole]:
    impl = _directory.single()
    if impl is None:
        return []
    return list(await impl.list_roles(session))


async def active_user_ids(
    session: AsyncSession, user_ids: Sequence[str]
) -> set[str] | None:
    """启用的收件人 id 集合；未注册实现返回 None（调用方跳过校验）。"""
    wanted = [uid for uid in dict.fromkeys(user_ids) if uid]
    if not wanted:
        return set()
    impl = _directory.single()
    if impl is None:
        return None
    return set(await impl.active_user_ids(session, wanted))
