"""混剪框架：段顺序 + 每段类别/标签/手动素材 + 批次上限。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

SegmentMode = Literal["auto", "manual"]


class MixcutSegment(CamelModel):
    key: str = Field(min_length=1, max_length=40)
    category_id: str
    mode: SegmentMode = "auto"
    tag_ids: list[str] = Field(default_factory=list)
    asset_ids: list[str] = Field(default_factory=list)


class MixcutFrameworkLimits(CamelModel):
    asset_max_uses_per_order: int = Field(default=1, ge=1, le=50)


class MixcutFrameworkConfig(CamelModel):
    schema_version: int = 1
    segments: list[MixcutSegment] = Field(min_length=1, max_length=20)
    limits: MixcutFrameworkLimits = Field(default_factory=MixcutFrameworkLimits)
    settings: dict[str, object] = Field(default_factory=dict)


class MixcutFrameworkIn(CamelModel):
    name: str = Field(min_length=1, max_length=80)
    config: MixcutFrameworkConfig


class MixcutFrameworkPatchIn(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    config: MixcutFrameworkConfig | None = None


class MixcutFrameworkOut(CamelModel):
    id: str
    name: str
    owner_id: str
    config: MixcutFrameworkConfig
    created_at: UtcDateTime
    updated_at: UtcDateTime
    last_used_at: UtcDateTime | None = None


def validate_segment_keys(segments: Sequence[MixcutSegment]) -> None:
    keys = [segment.key for segment in segments]
    if len(set(keys)) != len(keys):
        raise ValueError("段的 key 不能重复")
