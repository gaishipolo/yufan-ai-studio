"""权限目录注入口：按用户 id 取**当前**权限快照。

后台任务（导出 worker）受理时判过一次权限，构建时用户可能已经被撤权
（离职流程、误授权回收）。它没有请求上下文，不能 import 身份模块，所以通过
这个注入口拿「这个人现在还有什么权限」。

未注册时调用方应保持旧行为（受理时已判过）：这是可选的组织能力，
抛异常会让「删掉身份模块」变成「导出全挂」。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from core.ports.host import Port

__all__ = [
    "PermissionDirectory",
    "get_permission_directory",
    "has_permission_directory",
    "register_permission_directory",
    "reset_permission_directory",
]


@runtime_checkable
class PermissionDirectory(Protocol):
    async def permissions_of(self, user_id: str) -> frozenset[str] | None:
        """返回该用户**现在**的有效权限；账号不存在或已停用返回 `None`。"""
        ...


_port: Port[PermissionDirectory] = Port("permission-directory", multi=False)


def register_permission_directory(impl: PermissionDirectory) -> PermissionDirectory:
    return _port.provide(impl)


def has_permission_directory() -> bool:
    return _port.has()


def get_permission_directory() -> PermissionDirectory:
    return _port.require()


def reset_permission_directory() -> None:
    _port.reset()
