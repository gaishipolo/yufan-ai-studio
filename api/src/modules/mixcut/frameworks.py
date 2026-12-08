"""混剪框架：**产品无关**的配方 —— 段顺序 + 每段类别/标签 + 批次上限与设置。

框架不存产品、文件夹和手选例外：产品在下单时选择（工单级），所以同一份配方
可以拿到别的产品上复用。工单配置 = 框架配方快照 + 本单每段的运行范围
（`folderIds` + 补充/取消的原片例外）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

#: 框架与工单配置共用同一个版本号：v2 起只描述「段 + 类别 + 标签 + 上限 + 设置」。
SCHEMA_VERSION: Literal[2] = 2


class MixcutSegment(CamelModel):
    """框架里的段：类别是硬边界，标签是软边界（空 = 不按标签过滤，多选 = 组内 OR）。"""

    key: str = Field(min_length=1, max_length=40)
    category_id: str
    tag_ids: list[str] = Field(default_factory=list)
    #: 这一段每条成片从选中的原片里取多长（秒）。
    #:
    #: 不填 = 取整段原片（一期行为，成片与渲染命令都不变）。填了则从原片
    #: **开头**取这一段；随机/自动入点属于选材策略，留给后续批次。
    #:
    #: 字段挂在框架段上而不是工单段：「每段多长」是配方的一部分（规则 = 选哪些
    #: 素材、每段多长、什么顺序），框架复用时自然带着它，工单段继承同一个字段。
    clip_duration_sec: float | None = Field(default=None, gt=0)


class MixcutOrderSegment(MixcutSegment):
    """工单里的段：在配方上叠加本单的文件夹范围与手选例外。

    例外按**素材库原片 id** 记，不按引用 id：同一原片可能有多条引用（不同目录），
    用户想取消的是「这条素材」，而不是某一条组织关系。
    """

    #: 空 = 不按文件夹过滤；多选 = 所选目录子树的并集
    folder_ids: list[str] = Field(default_factory=list)
    #: 手动补充的原片 id：可越过文件夹/标签，但必须落在当前产品 + 段类别内
    include_asset_ids: list[str] = Field(default_factory=list)
    #: 手动取消的原片 id：取消优先于补充，同时出现在两边会报冲突
    exclude_asset_ids: list[str] = Field(default_factory=list)


class MixcutFrameworkLimits(CamelModel):
    asset_max_uses_per_order: int = Field(default=1, ge=1, le=50)
    #:
    #: 这一单/这份配方的成片时长上限（秒）；不填 = 继承运维全局
    #: （`MIXCUT_CUT_MAX_DURATION_SEC`）。
    #:
    #: **只能收紧，不能放宽**：运维那个键是护栏（运行时配置页写的是「单条成片
    #: 最长时长」），不是默认值。要更长得由运维在 OPS 调全局。
    #:
    #: 片段是完整原片（ADR-0001）时，成片长度由素材决定，用户唯一能自己拧的
    #: 就是这一条 —— 让这一单更短，贴合平台要求。
    cut_max_duration_sec: float | None = Field(default=None, gt=0, le=3600)


class MixcutFrameworkConfig(CamelModel):
    schema_version: Literal[2] = SCHEMA_VERSION
    segments: list[MixcutSegment] = Field(min_length=1, max_length=20)
    limits: MixcutFrameworkLimits = Field(default_factory=MixcutFrameworkLimits)
    settings: dict[str, object] = Field(default_factory=dict)


class MixcutOrderConfig(CamelModel):
    schema_version: Literal[2] = SCHEMA_VERSION
    segments: list[MixcutOrderSegment] = Field(min_length=1, max_length=20)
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


def _stored_version(raw: Mapping[str, Any]) -> Any:
    return raw.get("schemaVersion", raw.get("schema_version"))


def load_framework_config(raw: Mapping[str, Any]) -> MixcutFrameworkConfig:
    """读库里存的框架配置；v1 旧行明确报「版本已停用」，不按 v2 猜。

    旧行的清场归 ticket 07：在那之前留着它们的读路径只会让列表 500，
    而这里把原因说清楚（框架页会显示这条 message）。
    """
    version = _stored_version(raw)
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"框架配置版本 {version!r} 已停用，请重新保存为 schemaVersion {SCHEMA_VERSION}"
        )
    return MixcutFrameworkConfig.model_validate(raw)


def load_order_config(raw: Mapping[str, Any]) -> MixcutOrderConfig:
    """读工单配置：与框架同样的版本口径（工单配置只多出运行范围）。"""
    version = _stored_version(raw)
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"工单配置版本 {version!r} 已停用（旧 scope 语义已删除），请重新下单"
        )
    return MixcutOrderConfig.model_validate(raw)


def as_order_config(config: MixcutFrameworkConfig) -> MixcutOrderConfig:
    """框架配方 → 工单配置：只多出空的运行范围，不改类别/标签/上限。"""
    return MixcutOrderConfig(
        segments=[
            MixcutOrderSegment(
                key=segment.key,
                category_id=segment.category_id,
                tag_ids=list(segment.tag_ids),
                clip_duration_sec=segment.clip_duration_sec,
            )
            for segment in config.segments
        ],
        limits=config.limits,
        settings=dict(config.settings),
    )


def as_framework_config(config: MixcutOrderConfig) -> MixcutFrameworkConfig:
    """工单配置 → 配方：丢掉工单级运行范围（保存为框架时用）。"""
    return MixcutFrameworkConfig(
        segments=[
            MixcutSegment(
                key=segment.key,
                category_id=segment.category_id,
                tag_ids=list(segment.tag_ids),
                clip_duration_sec=segment.clip_duration_sec,
            )
            for segment in config.segments
        ],
        limits=config.limits,
        settings=dict(config.settings),
    )
