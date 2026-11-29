"""模板目录的只读注入点：任务受理期校验「模板 key/版本是否真实存在」。

任务模块不能 import `template_pack`（依赖方向），但 `template_key` 若原样落库，
使用次数就能被任意字符串刷高。拥有模板表的模块注册一个解析器，任务模块只问
「这个 key 的合法版本是多少、作者名是什么」。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from core.ports.host import Port

__all__ = [
    "TemplateInfo",
    "TemplateCatalog",
    "get_template_catalog",
    "has_template_catalog",
    "register_template_catalog",
    "reset_template_catalog",
]


@dataclass(frozen=True, slots=True)
class TemplateInfo:
    version: int
    name: str


class TemplateCatalog(Protocol):
    async def resolve(self, key: str, version: int | None) -> TemplateInfo | None:
        """`version=None` 表示取当前发布版本；不存在/版本越界返回 None。"""
        ...


_catalog: Port[TemplateCatalog] = Port("template-catalog", multi=False)


def register_template_catalog(provider: TemplateCatalog) -> None:
    _catalog.provide(provider)


def has_template_catalog() -> bool:
    return _catalog.has()


def get_template_catalog() -> TemplateCatalog:
    provider = _catalog.single()
    if provider is None:  # 调用方必须先 has_*；这里给出明确错误而不是差类型
        raise RuntimeError("template-catalog 未注册")
    return provider


def reset_template_catalog() -> None:
    _catalog.reset()
