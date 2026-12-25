"""模板目录的只读注入口：按首次公开发布时间查封装（模板规格）清单（含作者）。

用量看板的「封装」页签要按作者统计「某段时间首次公开发布了多少个封装、每个的
使用数据」。看板（`modules.usage`）不认识 `template_specs`，而业务模块之间不许
互相 import —— 所以由拥有模板表的 `modules.template_pack` 注册一份只读查询。

口径：
- 只含首次公开发布时间（`first_published_at`）落在闭区间 `[start, end]` 的模板；
- 已软删除（`deleted_at` 非空）的不计入；
- 从未公开发布（`first_published_at` 为空）的草稿 / 测试中不计入；
- 首发过、后来被下架（disabled）或转测试（testing）的仍计入，状态如实返回。

未注册时返回空列表（中性值）：封装页签显示为空，不报错、也不假装「没有作者」。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from core.ports.host import Port

__all__ = [
    "PublishedTemplate",
    "TemplateDirectory",
    "get_template_directory",
    "has_template_directory",
    "published_templates_between",
    "register_template_directory",
    "reset_template_directory",
]


@dataclass(frozen=True, slots=True)
class PublishedTemplate:
    """区间内首次公开发布的一份模板规格（作者归属照 `template_specs.owner_id`）。"""

    template_key: str
    name: str
    owner_id: str
    owner_name: str
    status: str
    current_version: int
    first_published_at: datetime


@runtime_checkable
class TemplateDirectory(Protocol):
    async def published_between(
        self, start: datetime, end: datetime
    ) -> Sequence[PublishedTemplate]:
        """首次公开发布时间落在 `[start, end]` 的模板，按首发时间升序。"""
        ...


_directory: Port[TemplateDirectory] = Port("template-directory", multi=False)


def register_template_directory(impl: TemplateDirectory) -> TemplateDirectory:
    """注册实现（由拥有模板表的模块在 import 期调用）。"""
    return _directory.provide(impl, owner="modules.template_pack")


def reset_template_directory() -> None:
    """仅测试使用：验证「没有实现时按空列表处理」。"""
    _directory.reset()


def has_template_directory() -> bool:
    return _directory.has()


def get_template_directory() -> TemplateDirectory:
    impl = _directory.single()
    if impl is None:  # 调用方必须先 has_*；这里给出明确错误而不是差类型
        raise RuntimeError("template-directory 未注册")
    return impl


async def published_templates_between(
    start: datetime, end: datetime
) -> list[PublishedTemplate]:
    """未注册实现时返回空列表（中性值）。"""
    impl = _directory.single()
    if impl is None:
        return []
    return list(await impl.published_between(start, end))
