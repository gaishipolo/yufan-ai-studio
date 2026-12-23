"""混剪框架：**产品无关**的配方 —— 段顺序 + 每段类别/标签 + 批次上限与设置。

框架不存产品、文件夹和手选例外：产品在下单时选择（工单级），所以同一份配方
可以拿到别的产品上复用。工单配置 = 框架配方快照 + 本单每段的运行范围
（`folderIds` + 补充/取消的原片例外）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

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
    #:
    #: `allow_inf_nan=False`：`gt=0` 拦不住 Infinity（`inf > 0` 成立）。放进去会
    #: 原样落库、回显又被 JSON 序列化写成 null，等于「发 Infinity 收 null」。
    clip_duration_sec: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    #: 整段倍速（0.5–2，默认 1）。输出时长 = 源片段时长 / speed（ADR-0005）。
    speed: float = Field(default=1, ge=0.5, le=2)
    #: 整段音量（0–2，默认 1=原声；0=静音）。只影响渲染音频链。
    volume: float = Field(default=1, ge=0, le=2)
    #: 进入本段的转场：none / dissolve（黑场）/ flash（白场）；首段忽略。
    #: 用段内 fade 实现，不重叠、总时长不变。
    transition: Literal["none", "dissolve", "flash"] = "none"
    #: 画面要求（来自拆解报告或人工补充）：只作文本说明，不做自动语义核验。
    visual_requirement: str = Field(default="", max_length=500)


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
    #: 同一素材在整单里最多用几次：0 = 不限（默认）；1–50 为硬上限。
    #: 计数口径是「一条成片里出现的次数」——同一素材可以在不同段出现多次，
    #: 每次出现都占一次额度（与旧“全单最多用 N 次”的自然延伸一致）。
    asset_max_uses_per_order: int = Field(default=0, ge=0, le=50)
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


#: 口播去重档位（ADR-0010）：off 关闭；standard 0.85/6 字；strict 0.80/5 字。
VoiceoverMode = Literal["off", "standard", "strict"]

#: 视觉扰动强度六档（ADR-0014 / D5）：none=关闭；其余按 20/40/60/80/100%
#: 缩放最强档幅度（放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%）。
VisualLevel = Literal["none", "weakest", "weak", "mid", "strong", "strongest"]


class MixcutDedupe(CamelModel):
    """素材去重：视觉扰动强度六档（主）+ 口播去重（C）。

    旧字段 `overlap`（源区间重合率闸门）与 `visual`（画面扰动开关）**已废弃**：
    仅用于解析旧配置，不再参与选材/UI。旧配置里 `visual=true` 且未显式给
    `visualLevel` 时归一为 `strongest`（保留旧全强度扰动）；显式 `visualLevel`
    （包括 `none`）优先，不被旧字段覆盖。
    """

    #: 视觉扰动强度：none / weakest / weak / mid / strong / strongest。
    visual_level: VisualLevel = Field(
        default="none",
        description=(
            "视觉扰动强度六档：none=无 effects、无倍速；"
            "weakest/weak/mid/strong/strongest 按最强档的 20/40/60/80/100% 幅度"
            "缩放（最强=放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%）。"
        ),
    )
    #: 已废弃：旧「源区间重合率上限」配置；不再作为选材闸门，只保留解析兼容。
    overlap: Literal[
        "none", "weakest", "weak", "mid", "strong", "strongest"
    ] = Field(
        default="none",
        deprecated=True,
        description="已废弃：旧源区间重合率闸门，仅保留解析兼容，不再参与选材。",
    )
    #: 已废弃：旧「画面扰动开关」；true → strongest（若未显式给 visualLevel）。
    visual: bool = Field(
        default=False,
        deprecated=True,
        description=(
            "已废弃：旧画面扰动开关，仅保留解析兼容；"
            "visual=true 且未显式给 visualLevel 时归一为 strongest。"
        ),
    )
    #: 口播去重（C）：三档 off/standard/strict，默认关闭，方案见 ADR-0009/0010。
    voiceover: VoiceoverMode = "off"

    @model_validator(mode="after")
    def _normalize_legacy_visual(self) -> MixcutDedupe:
        """旧 `visual=true` → `strongest`；显式给过 `visualLevel` 时不动。"""
        # 注意用 Python 字段名（Pydantic 的 fields_set 统一记 snake_case）。
        if "visual_level" not in self.model_fields_set and self.visual:
            self.visual_level = "strongest"
        return self

    @field_validator("voiceover", mode="before")
    @classmethod
    def _normalize_legacy_voiceover(cls, value: object) -> object:
        """兼容旧配置的 bool：true = 旧标准档（0.85/6 字），false/None = 关闭。

        只做入参兼容；出参始终是三档字符串（公开字段不声明 bool 联合类型）。
        """
        if value is True:
            return "standard"
        if value is False or value is None:
            return "off"
        return value


class MixcutFrameworkConfig(CamelModel):
    schema_version: Literal[2] = SCHEMA_VERSION
    segments: list[MixcutSegment] = Field(min_length=1, max_length=20)
    limits: MixcutFrameworkLimits = Field(default_factory=MixcutFrameworkLimits)
    settings: dict[str, object] = Field(default_factory=dict)
    dedupe: MixcutDedupe = Field(default_factory=MixcutDedupe)
    #: 来源（可选）：从拆解报告生成草稿时写入，旧框架缺省为空。
    source_report_id: str = Field(default="", max_length=32)
    source_title: str = Field(default="", max_length=120)


#: 字幕来源模式（ADR-0016）：manual=旧工单的人工字幕；auto=素材语音自动字幕。
SubtitleMode = Literal["manual", "auto"]


class MixcutSubtitle(CamelModel):
    """工单字幕（ADR-0006 / ADR-0016）：文本随 config 存，渲染时烧录。

    `mode` 缺省 `manual`：旧数据（无 mode 字段）按人工字幕读取，行为不变；
    `mode="auto"` 表示自动字幕（素材语音转写，渲染时生成 SRT）。
    `asr_model_version` / `asr_language` 仅由服务端在 auto 模式固化写入
    （建单 / 改草稿时），请求里的值不被信任。
    `content` 在**列表响应**里会被剥离为 None（保留 format/name），避免每页
    12 条 × 200KB 的体积；详情/审片仍返回完整文本。
    """

    mode: SubtitleMode = "manual"
    format: Literal["srt", "text"] = "srt"
    content: str | None = Field(default=None, max_length=200_000)
    name: str = Field(default="", max_length=200)
    #: 服务端写入（仅 auto）：建单 / 改草稿时固化，worker 按此读转写缓存。
    asr_model_version: str | None = Field(default=None, max_length=80)
    asr_language: str | None = Field(default=None, max_length=16)

    @field_validator("content")
    @classmethod
    def _limit_utf8_bytes(cls, value: str | None) -> str | None:
        """按 **UTF-8 字节** 限制 200KB：中文每字 3 字节，字符 max_length 不够。

        结构校验走 Pydantic（自动 422），create 与 update_draft 都会经过这里。
        """
        if value is None:
            return value
        size = len(value.encode("utf-8"))
        if size > 200_000:
            raise ValueError(f"字幕内容最多 200KB（当前 {size} 字节）")
        return value


class MixcutMusic(CamelModel):
    """工单配乐：引用素材库音频，渲染时循环裁剪后与原声混音。"""

    asset_id: str = Field(min_length=1, max_length=32)
    name: str = Field(default="", max_length=200)
    #: 配乐相对原声的音量（0–1）；默认 0.3。
    volume: float = Field(default=0.3, ge=0, le=1)


class MixcutOrderConfig(CamelModel):
    schema_version: Literal[2] = SCHEMA_VERSION
    segments: list[MixcutOrderSegment] = Field(min_length=1, max_length=20)
    limits: MixcutFrameworkLimits = Field(default_factory=MixcutFrameworkLimits)
    settings: dict[str, object] = Field(default_factory=dict)
    #: 素材去重是配方规则：套框架时随配方一起带过来。
    dedupe: MixcutDedupe = Field(default_factory=MixcutDedupe)
    #: 字幕/配乐是**工单资源**，不进框架配方（套框架时不携带）。
    subtitle: MixcutSubtitle | None = None
    music: MixcutMusic | None = None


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
                speed=segment.speed,
                volume=segment.volume,
                transition=segment.transition,
                visual_requirement=segment.visual_requirement,
            )
            for segment in config.segments
        ],
        limits=config.limits,
        settings=dict(config.settings),
        dedupe=config.dedupe,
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
                speed=segment.speed,
                volume=segment.volume,
                transition=segment.transition,
                visual_requirement=segment.visual_requirement,
            )
            for segment in config.segments
        ],
        limits=config.limits,
        settings=dict(config.settings),
        dedupe=config.dedupe,
    )
