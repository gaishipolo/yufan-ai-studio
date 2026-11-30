"""混剪出入参。字段 snake_case，序列化自动转 camelCase。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime


class MixcutStatusOut(CamelModel):
    ready: bool


class MixcutCategoryOut(CamelModel):
    id: str
    name: str
    sort_order: int
    asset_count: int


class MixcutTagOut(CamelModel):
    id: str
    name: str
    sort_order: int
    asset_count: int


class MixcutTaxonomyOut(CamelModel):
    categories: list[MixcutCategoryOut] = Field(default_factory=list)
    tags: list[MixcutTagOut] = Field(default_factory=list)


class MixcutAssetOut(CamelModel):
    library_asset_id: str
    name: str
    kind: str
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False
    cover_url: str | None = None
    stream_url: str | None = None
    category_id: str
    tag_ids: list[str] = Field(default_factory=list)
    valid: bool
    created_at: UtcDateTime


class MixcutAssetsIn(CamelModel):
    library_asset_ids: list[str] = Field(min_length=1, max_length=200)
    category_id: str
    tag_ids: list[str] = Field(default_factory=list)


class MixcutAssetsAddedOut(CamelModel):
    added: int
    skipped: int


class MixcutAssetPatchIn(CamelModel):
    category_id: str | None = None
    tag_ids: list[str] | None = None


class MixcutAssetRemovedOut(CamelModel):
    removed: bool


class MixcutTaxonomyNameIn(CamelModel):
    name: str = Field(min_length=1, max_length=40)
    sort_order: int = 0


class MixcutTaxonomyPatchIn(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    sort_order: int | None = None


class MixcutBulkIn(CamelModel):
    library_asset_ids: list[str] = Field(min_length=1, max_length=200)
    action: Literal["setCategory", "addTags", "removeTags", "remove"]
    category_id: str | None = None
    tag_ids: list[str] = Field(default_factory=list)


class MixcutBulkOut(CamelModel):
    affected: int
