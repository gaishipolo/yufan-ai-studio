"""小组删除后的跨模块清理注入口（2026-12-27 审查 P2-14）。

身份模块删组时，其他模块可能还持有以 group_id 为键的数据：素材库的小组共享
（library_asset_groups）与负责人记录（library_group_leaders）。业务模块之间不能
互相 import，identity 经本端口通知，持有数据的模块（素材库）注册实现，在同一个
session / 事务里清理，组删除与共享清理一起提交。

未注册（例如只部署了公共后端 / 身份模块）时返回 0，删组照常进行。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.host import Port

__all__ = [
    "GroupCleanup",
    "cleanup_deleted_group",
    "has_group_cleanup",
    "register_group_cleanup",
    "reset_group_cleanup",
]


@runtime_checkable
class GroupCleanup(Protocol):
    async def cleanup_deleted_group(self, session: AsyncSession, group_id: str) -> int:
        """清理该小组在其他模块留下的引用与权限；返回被修正的素材数。"""
        ...


_cleanup: Port[GroupCleanup] = Port("group-cleanup", multi=False)


def register_group_cleanup(impl: GroupCleanup) -> GroupCleanup:
    return _cleanup.provide(impl, owner="modules.library")


def reset_group_cleanup() -> None:
    """仅测试使用。"""
    _cleanup.reset()


def has_group_cleanup() -> bool:
    return _cleanup.has()


async def cleanup_deleted_group(session: AsyncSession, group_id: str) -> int:
    """删组时调用；未注册实现时返回 0（中性值）。"""
    impl = _cleanup.single()
    if impl is None or not group_id:
        return 0
    return int(await impl.cleanup_deleted_group(session, group_id))
