"""个人 AI 工作台账号的只读注入口：当前用户在「个人资料」里配的账号 / 明文密码。

拆解模块（`modules.teardown`）封装模板时要调 AI 工作台 HTTP 接口（跨服务器部署，
工作台在云端；工作台地址是全局运维配置），但账号存在 `users` 表里、归 `modules.identity` 管；
业务模块之间不许互相 import，所以由 identity 注册一份只读查询，拆解模块只问
「这个用户配置的工作台账号、明文密码是什么」。

未注册时 `user_workbench_config()` 返回 None（中性值）：调用方按「没有配置」处理。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from core.ports.host import Port

__all__ = [
    "UserWorkbenchConfig",
    "UserWorkbenchDirectory",
    "get_user_workbench",
    "has_user_workbench",
    "register_user_workbench",
    "reset_user_workbench",
    "user_workbench_config",
]


@dataclass(frozen=True, slots=True)
class UserWorkbenchConfig:
    """一个用户在个人资料里配置的 AI 工作台账号信息（密码已解密）。"""

    username: str
    password: str


@runtime_checkable
class UserWorkbenchDirectory(Protocol):
    async def get_config(self, session: AsyncSession, user_id: str) -> UserWorkbenchConfig | None:
        """用户已完整配置（账号 + 密码）时返回配置；否则 None。密码解密失败可抛异常。"""
        ...


_directory: Port[UserWorkbenchDirectory] = Port("user-workbench", multi=False)


def register_user_workbench(impl: UserWorkbenchDirectory) -> UserWorkbenchDirectory:
    """注册实现（由拥有 users 表的模块在 import 期调用）。"""
    return _directory.provide(impl, owner="modules.identity")


def reset_user_workbench() -> None:
    """仅测试使用。"""
    _directory.reset()


def has_user_workbench() -> bool:
    return _directory.has()


def get_user_workbench() -> UserWorkbenchDirectory:
    impl = _directory.single()
    if impl is None:  # 调用方必须先 has_*；这里给出明确错误而不是差类型
        raise RuntimeError("user-workbench 未注册")
    return impl


async def user_workbench_config(
    session: AsyncSession, user_id: str
) -> UserWorkbenchConfig | None:
    """未注册实现时返回 None（中性值）。"""
    impl = _directory.single()
    if impl is None:
        return None
    return await impl.get_config(session, user_id)
