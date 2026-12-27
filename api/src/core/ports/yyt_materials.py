"""柚柚兔素材表现只读注入口：按团队 / 小组 / 成员分页拉取投放素材明细。

拆解模块的投放数据底座（`modules/teardown/metrics.py`）需要从柚柚兔素材接口拉取
期间表现，但业务模块之间禁止互相 import（`test_modules_do_not_import_each_other`）。
拥有柚柚兔接口的模块（`modules/yyt`）在 import 期注册实现，拆解模块只认
「按维度 + 区间分页取素材行」这一件事。

行数据是**已按对外别名序列化的普通字典**（`model_dump(mode="json", by_alias=True)`
的结果）：拆解侧直接把它存进快照 `fields`，字段契约与 `/yyt/materials` 出参
保持同一份，不需要在两边各维护一份模型。

未注册时 fail-closed：抛 503。拉取接口没有「空结果」这个安全的中性值——
返回 0 条会让用户以为柚柚兔真的没有数据。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from core.exceptions import Unavailable
from core.ports.host import Port

__all__ = [
    "YytMaterialRow",
    "YytMaterialsPage",
    "YytMaterialsSource",
    "get_yyt_materials_source",
    "has_yyt_materials_source",
    "register_yyt_materials_source",
    "reset_yyt_materials_source",
]

YytMaterialRow = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class YytMaterialsPage:
    """一页素材行（camelCase 字典）与总页数。"""

    rows: Sequence[YytMaterialRow]
    total_pages: int = 0


class YytMaterialsSource(Protocol):
    async def get_materials(
        self,
        *,
        author_type: int,
        author_id: str,
        start_date: str,
        end_date: str,
        page: int = 1,
        page_size: int = 20,
        refresh: bool = False,
    ) -> YytMaterialsPage: ...

    def iter_material_video(self, path: str) -> AsyncIterator[bytes]:
        """按素材相对路径流式读取原片字节（与 /yyt/materials/video 同一上游与鉴权）。

        拆解模块「从柚柚兔素材明细批量拆解」要把原片下载入库，而柚柚兔上游只在
        yyt 模块里；返回字节流而不是取流地址，带登录态的地址不出 yyt 模块。
        """
        ...


_source: Port[YytMaterialsSource] = Port("yyt-materials", multi=False)


def register_yyt_materials_source(impl: YytMaterialsSource) -> None:
    _source.provide(impl, owner="modules.yyt")


def reset_yyt_materials_source() -> None:
    """仅测试使用：验证「没有实现时 fail-closed」。"""
    _source.reset()


def has_yyt_materials_source() -> bool:
    return _source.has()


def get_yyt_materials_source() -> YytMaterialsSource:
    impl = _source.single()
    if impl is None:
        raise Unavailable("柚柚兔数据未装配，暂时无法拉取素材表现")
    return impl
