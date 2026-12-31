"""用户飞书账号绑定注入点：按 user_id 查绑定的飞书 open_id。

- 实现方：modules/identity（读 users.feishu_open_id）。
- 未注册时返回空映射：飞书加急通道把所有人按「未绑定」跳过，站内信照常投递。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from core.ports.host import Port

__all__ = [
    "UserFeishuDirectory",
    "feishu_open_ids",
    "has_user_feishu_directory",
    "register_user_feishu_directory",
    "reset_user_feishu_directory",
]


class UserFeishuDirectory(Protocol):
    """按用户 id 批量查飞书 open_id。没有绑定的人不出现在返回字典里。"""

    async def open_ids_for(self, user_ids: Sequence[str]) -> dict[str, str]: ...


#: 用户飞书绑定注入口。单例：账号绑定只有一份权威来源。
_directory: Port[UserFeishuDirectory] = Port("user-feishu", multi=False)


def register_user_feishu_directory(directory: UserFeishuDirectory) -> None:
    """注册实现（由拥有账号体系的模块在 import 期调用）。"""
    _directory.provide(directory)


def reset_user_feishu_directory() -> None:
    """仅测试使用：清掉注册，验证「无实现时按未绑定跳过」。"""
    _directory.reset()


def has_user_feishu_directory() -> bool:
    return _directory.has()


async def feishu_open_ids(user_ids: Sequence[str]) -> dict[str, str]:
    """批量查 user_id → 飞书 open_id；没有注册实现时返回空映射。"""
    directory = _directory.single()
    if directory is None:
        return {}
    return await directory.open_ids_for(user_ids)
