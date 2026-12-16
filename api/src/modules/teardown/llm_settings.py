"""创意拆解工作台的 LLM 功能配置：每项功能独立配置模型、system prompt 与参数。

配置本体存在 `app_meta`，每项功能一个键（`teardown.llm.<feature>`）：

- 多行 system prompt 不适合塞进 .env / runtime_settings；
- 每项一个键，供应商改名时 `core.model_references.MODEL_REFERENCE_FIELDS` 可以按
  各键的 `model` 字段逐个迁移。

语义（与素材分类生产配置同一套「显式保存才生效」）：

- 没保存过 → 代码默认值（`customized=False`）：模型留空 = 自动（沿用全局模型链按
  能力挑选）、system prompt 为内置文案、temperature=0.2、max_tokens 为原调用点默认值；
- 显式保存 → 下一次生产任务调用生效；`model=""` 表示继续自动挑选，非空必须是
  已存在且具备该功能所需能力的模型；
- 调试台的临时运行不经过这里，只有显式保存才写库。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest, Conflict
from core.model_references import TEARDOWN_LLM_META_KEYS
from db.app_meta import AppMeta, read_entry, set_json
from infra.llm.providers.source import (
    CAPABILITY_IMAGE,
    CAPABILITY_TEXT,
    resolve_model_profile,
)
from infra.runtime_settings.resolve import get_resolver

#: system prompt 上限：与模板规格 / 素材分类一致，多行提示词不是无限文本。
MAX_SYSTEM_PROMPT = 20_000
MAX_TOKENS_LIMIT = 128_000
#: 模型 id 长度上限（与素材分类一致）。
MAX_MODEL_ID_LENGTH = 120
DEFAULT_TEMPERATURE = 0.2


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    """一项 LLM 功能的静态元数据与代码默认值。"""

    key: str
    label: str
    group: str
    description: str
    #: 该功能的消息里带图片，模型必须同时声明 text + image 能力
    requires_image: bool
    default_system_prompt: str
    default_max_tokens: int
    default_temperature: float = DEFAULT_TEMPERATURE


FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        key="translate",
        label="外文翻译",
        group="拆解流水线",
        description="把外文口播逐句翻译成中文（仅非中文口播时调用）",
        requires_image=False,
        default_system_prompt="你是翻译助手。把每句口播翻译成自然、准确的中文；只输出 JSON 对象。",
        default_max_tokens=3000,
    ),
    FeatureSpec(
        key="visual",
        label="逐镜头视觉分析",
        group="拆解流水线",
        description="看每个镜头的关键帧与台词，提取逐镜头字段、卖点举证、画面文字与功能标签",
        requires_image=True,
        default_system_prompt=(
            "你是短视频拆解助手，只根据这一镜头的关键帧画面与给定台词做判断。"
            "不要编造画面里看不到的品牌、销量、功效或价格。只输出 JSON。"
        ),
        default_max_tokens=2400,
    ),
    FeatureSpec(
        key="macro",
        label="整条综合",
        group="拆解流水线",
        description="根据逐镜头结果归纳结构段落、整条字段与视频标签",
        requires_image=False,
        default_system_prompt=(
            "你是短视频创意拆解助手。只根据逐镜头分析结果归纳整条视频的结构、打法与标签；"
            "推断内容要标明是推测，不要编造数据。只输出 JSON。"
        ),
        default_max_tokens=4000,
    ),
    FeatureSpec(
        key="compare",
        label="拆片对比",
        group="拆片对比",
        description="对比两份拆解报告，生成阶段差异、可借鉴点与建议",
        requires_image=False,
        default_system_prompt=(
            "你是短视频拆解对比助手。只根据给定的两条拆解报告做对照分析，"
            "不要编造报告里没有的信息。只输出 JSON。"
        ),
        default_max_tokens=5000,
    ),
    FeatureSpec(
        key="insight",
        label="AI 洞察归纳",
        group="AI 洞察",
        description="根据已拆解视频的统计与要点归纳常见打法和建议",
        requires_image=False,
        default_system_prompt=(
            "你是短视频创意拆解顾问。只根据给定的拆解统计与视频要点归纳常见打法、可提炼建议；"
            "不要编造未出现的数据、价格、功效或销量。只输出 JSON。"
        ),
        default_max_tokens=4000,
    ),
    FeatureSpec(
        key="script",
        label="同款脚本 · 脚本正文",
        group="同款脚本",
        description="根据参考拆解报告与产品 brief 生成同款分镜脚本正文",
        requires_image=False,
        default_system_prompt=(
            "你是短视频脚本策划。根据参考视频的拆解报告，为用户的产品写一条同款结构的新视频脚本；"
            "忠实沿用参考视频的场景、机位、人物与镜头设计，只替换产品、卖点、人群与口播文案；"
            "不要编造未提供的价格、销量或功效数据。只输出 JSON。"
        ),
        default_max_tokens=8000,
    ),
    FeatureSpec(
        key="prompt",
        label="同款脚本 · 分镜提示词",
        group="同款脚本",
        description="根据参考报告、脚本与产品 brief 生成详细视频生成提示词与参考图清单",
        requires_image=False,
        default_system_prompt=(
            "你是视频生成提示词策划。根据给定的产品需求、分镜脚本与参考视频拆解报告，"
            "产出可直接给视频生成模型使用的中文详细提示词与参考图清单；"
            "画面必须忠实复刻参考视频，只替换产品、卖点与口播文案；"
            "不要编造未提供的价格、销量、功效数据或具体品牌。只输出 JSON。"
        ),
        default_max_tokens=8000,
    ),
)

_FEATURE_BY_KEY: dict[str, FeatureSpec] = {spec.key: spec for spec in FEATURES}
#: 与 core.model_references.TEARDOWN_LLM_META_KEYS 一一对应（同序）。
_META_KEY_BY_FEATURE: dict[str, str] = {
    spec.key: meta for spec, meta in zip(FEATURES, TEARDOWN_LLM_META_KEYS, strict=True)
}


def feature_keys() -> tuple[str, ...]:
    return tuple(spec.key for spec in FEATURES)


def feature_spec(key: str) -> FeatureSpec:
    spec = _FEATURE_BY_KEY.get(key)
    if spec is None:
        raise BadRequest(f"未知的创意拆解 LLM 功能：{key}")
    return spec


def feature_meta_key(key: str) -> str:
    feature_spec(key)
    return _META_KEY_BY_FEATURE[key]


@dataclass(frozen=True, slots=True)
class FeatureSettings:
    """一项功能的生效配置；`model=""` 表示自动（全局模型链按能力挑）。"""

    model: str = ""
    system_prompt: str = ""
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = 0


@dataclass(frozen=True, slots=True)
class FeatureState:
    settings: FeatureSettings
    #: 库里是否保存过覆盖配置；False = 代码默认值。
    customized: bool
    version: int | None = None


@dataclass(frozen=True, slots=True)
class FeatureRuntime:
    """调用模型时用的最终参数：模型、system prompt、temperature 与 max_tokens。"""

    key: str
    model: str
    system_prompt: str
    temperature: float
    max_tokens: int


def defaults_for(key: str) -> FeatureSettings:
    spec = feature_spec(key)
    return FeatureSettings(
        model="",
        system_prompt=spec.default_system_prompt,
        temperature=spec.default_temperature,
        max_tokens=spec.default_max_tokens,
    )


def _temperature(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if 0 <= value <= 2 else default


def _max_tokens(raw: Any, default: int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= MAX_TOKENS_LIMIT:
        return raw
    return default


def _parse_state(key: str, raw: Any, version: int | None = None) -> FeatureState:
    spec = feature_spec(key)
    if not isinstance(raw, dict):
        return FeatureState(defaults_for(key), False, version)
    model = raw.get("model")
    prompt = raw.get("system_prompt")
    settings = FeatureSettings(
        model=model.strip() if isinstance(model, str) else "",
        system_prompt=(
            prompt[:MAX_SYSTEM_PROMPT]
            if isinstance(prompt, str) and prompt.strip()
            else spec.default_system_prompt
        ),
        temperature=_temperature(
            raw.get("temperature", spec.default_temperature),
            spec.default_temperature,
        ),
        max_tokens=_max_tokens(
            raw.get("max_tokens", spec.default_max_tokens),
            spec.default_max_tokens,
        ),
    )
    return FeatureState(settings, True, version)


async def read_feature_state(session: AsyncSession, key: str) -> FeatureState:
    entry = await read_entry(session, feature_meta_key(key))
    if entry is None:
        return FeatureState(defaults_for(key), False, None)
    return _parse_state(key, entry.value, entry.version)


async def read_all_feature_states(session: AsyncSession) -> dict[str, FeatureState]:
    """一次取回全部功能配置（app_meta 主键 IN 查询）；缺键 = 代码默认。"""
    keys = [_META_KEY_BY_FEATURE[spec.key] for spec in FEATURES]
    rows = (
        await session.execute(
            select(AppMeta.key, AppMeta.value, AppMeta.version).where(AppMeta.key.in_(keys))
        )
    ).all()
    stored: dict[str, tuple[Any, int]] = {}
    for key, raw, version in rows:
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            value = None
        stored[str(key)] = (value, int(version))
    states: dict[str, FeatureState] = {}
    for spec in FEATURES:
        value, version = stored.get(_META_KEY_BY_FEATURE[spec.key], (None, None))
        if version is None:
            states[spec.key] = FeatureState(defaults_for(spec.key), False, None)
        else:
            states[spec.key] = _parse_state(spec.key, value, version)
    return states


def validate_model_for_feature(key: str, model: str) -> str:
    """校验模型存在且具备该功能所需能力；空串表示自动（允许），返回规范化 id。"""
    spec = feature_spec(key)
    wanted = (model or "").strip()
    if not wanted:
        return ""
    if len(wanted) > MAX_MODEL_ID_LENGTH:
        raise ValueError("模型 id 过长")
    try:
        profile = resolve_model_profile(wanted, get_resolver().values())
    except ValueError as exc:
        raise ValueError(f"模型不可用：{exc}") from exc
    caps = profile.spec.capabilities
    if CAPABILITY_TEXT not in caps or (
        spec.requires_image and CAPABILITY_IMAGE not in caps
    ):
        need = "文本 + 图片" if spec.requires_image else "文本"
        raise ValueError(f"模型 {profile.model_id} 缺少「{spec.label}」所需的{need}能力")
    return profile.model_id


async def save_feature_state(
    session: AsyncSession,
    key: str,
    *,
    model: str,
    system_prompt: str,
    temperature: float,
    max_tokens: int,
    actor: str,
) -> FeatureState:
    """校验并保存一项功能的生产配置；CAS 落败 409，成功返回保存后的生效值。"""
    spec = feature_spec(key)
    if not system_prompt.strip():
        raise BadRequest("system prompt 不能为空或只有空白")
    if len(system_prompt) > MAX_SYSTEM_PROMPT:
        raise BadRequest(f"system prompt 不能超过 {MAX_SYSTEM_PROMPT} 字")
    if not 0 <= temperature <= 2:
        raise BadRequest("temperature 必须在 0 到 2 之间")
    if not 1 <= max_tokens <= MAX_TOKENS_LIMIT:
        raise BadRequest(f"max tokens 必须在 1 到 {MAX_TOKENS_LIMIT} 之间")
    try:
        canonical = validate_model_for_feature(key, model)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    settings = FeatureSettings(
        model=canonical,
        system_prompt=system_prompt,
        temperature=float(temperature),
        max_tokens=int(max_tokens),
    )
    meta_key = feature_meta_key(key)
    entry = await read_entry(session, meta_key)
    written = await set_json(
        session,
        meta_key,
        {
            "model": canonical,
            "system_prompt": system_prompt,
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens,
        },
        expected_version=0 if entry is None else entry.version,
        actor=actor,
        detail=f"创意拆解 LLM 配置：{spec.label}",
    )
    if not written:
        await session.rollback()
        raise Conflict(f"「{spec.label}」配置已被其他会话修改，请刷新后重试")
    await session.commit()
    return FeatureState(settings, True, None)


def saved_model(states: Mapping[str, FeatureState] | None, key: str) -> str:
    state = (states or {}).get(key)
    return state.settings.model if state is not None else ""


def runtime_config(
    key: str,
    states: Mapping[str, FeatureState] | None,
    *,
    auto_model: str,
) -> FeatureRuntime:
    """把功能配置解析成实际调用参数；配置的模型不可用时抛 ValueError（文案可展示）。"""
    spec = feature_spec(key)
    state = (states or {}).get(key)
    settings = state.settings if state is not None else defaults_for(key)
    model = validate_model_for_feature(key, settings.model) if settings.model else auto_model
    if not model:
        raise ValueError(f"没有可用于「{spec.label}」的模型，请先在 LLM 配置中选择模型")
    return FeatureRuntime(
        key=key,
        model=model,
        system_prompt=settings.system_prompt or spec.default_system_prompt,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens or spec.default_max_tokens,
    )


__all__ = [
    "DEFAULT_TEMPERATURE",
    "FEATURES",
    "MAX_MODEL_ID_LENGTH",
    "MAX_SYSTEM_PROMPT",
    "MAX_TOKENS_LIMIT",
    "FeatureRuntime",
    "FeatureSettings",
    "FeatureSpec",
    "FeatureState",
    "defaults_for",
    "feature_keys",
    "feature_meta_key",
    "feature_spec",
    "read_all_feature_states",
    "read_feature_state",
    "runtime_config",
    "save_feature_state",
    "saved_model",
    "validate_model_for_feature",
]
