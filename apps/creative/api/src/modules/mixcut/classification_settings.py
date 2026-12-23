"""素材分类的**生产配置**：存在 `app_meta`，配置页显式保存，生产任务读取。

与随机改写配置同一套写入语义（`modules.template_pack.random_settings`）：

- 读：`app_meta` 里没有键就是代码默认值（`customized=False`）；
- 写：读到的 `version` 作为 CAS 凭据，两个会话同时保存只有一方成功，输的一方
  409 并回滚，不能让「回执是自己的、库里是别人的」静默发生；
- 审计：`set_json` 同事务写 `app_meta_history`（谁、第几版、一句摘要）。

测试页的临时运行**不经过这里**：只有显式点「覆盖生产配置」调用保存接口才会写。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest, Conflict
from core.model_references import CLASSIFICATION_SETTINGS_META_KEY
from db.app_meta import get_json, read_entry, set_json
from modules.mixcut.classification_config import (
    DEFAULT_BUDGET_SEC,
    DEFAULT_MAX_TOKENS,
    DEFAULT_SYSTEM_PROMPT,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SEC,
    DEFAULT_USER_PROMPT_TEMPLATE,
    MAX_MODEL_ID_LENGTH,
    MAX_SYSTEM_PROMPT,
    MAX_TOKENS_LIMIT,
    TIMEOUT_LIMIT_SEC,
    ClassificationSettings,
    check_extra_params,
    defaults,
    normalize_settings,
    require_video_model,
    validate_user_prompt_template,
)

#: 键与字段名归 core 管：`llm_config` 的改名/迁移要改这里的模型 id，而业务模块之间
#: 不许互相 import。仍按域名前缀命名，与 `llm.random_rewrite` / `permissions.catalog`
#: 同一约定。
CLASSIFICATION_SETTINGS_KEY = CLASSIFICATION_SETTINGS_META_KEY


@dataclass(frozen=True, slots=True)
class ClassificationSettingsState:
    settings: ClassificationSettings
    #: 是否有保存过的覆盖配置（没有就是代码默认值）。
    customized: bool


def _positive_float(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _temperature(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_TEMPERATURE
    return value if 0 <= value <= 2 else DEFAULT_TEMPERATURE


def _max_tokens(raw: Any) -> int:
    if (
        isinstance(raw, int)
        and not isinstance(raw, bool)
        and 1 <= raw <= MAX_TOKENS_LIMIT
    ):
        return raw
    return DEFAULT_MAX_TOKENS


def _parse(raw: Any) -> ClassificationSettingsState:
    if not isinstance(raw, dict):
        return ClassificationSettingsState(defaults(), customized=False)
    model = raw.get("model")
    fallback = raw.get("fallback_model")
    prompt = raw.get("system_prompt")
    template = raw.get("user_prompt_template")
    extra = raw.get("extra_params")
    settings = normalize_settings(
        ClassificationSettings(
            model=model.strip() if isinstance(model, str) else "",
            fallback_model=(
                fallback.strip()[:MAX_MODEL_ID_LENGTH]
                if isinstance(fallback, str)
                else ""
            ),
            system_prompt=(
                prompt
                if isinstance(prompt, str) and prompt.strip()
                else DEFAULT_SYSTEM_PROMPT
            ),
            user_prompt_template=(
                template
                if isinstance(template, str) and template.strip()
                else DEFAULT_USER_PROMPT_TEMPLATE
            ),
            temperature=_temperature(raw.get("temperature", DEFAULT_TEMPERATURE)),
            max_tokens=_max_tokens(raw.get("max_tokens", DEFAULT_MAX_TOKENS)),
            timeout_sec=_positive_float(
                raw.get("timeout_sec"), DEFAULT_TIMEOUT_SEC
            ),
            budget_sec=_positive_float(raw.get("budget_sec"), DEFAULT_BUDGET_SEC),
            extra_params=dict(extra) if isinstance(extra, dict) else {},
        )
    )
    return ClassificationSettingsState(settings, customized=True)


async def read_classification_settings(
    session: AsyncSession,
) -> ClassificationSettingsState:
    """读生产配置；没保存过返回代码默认值（`customized=False`）。"""
    return _parse(await get_json(session, CLASSIFICATION_SETTINGS_KEY))


async def save_classification_settings(
    session: AsyncSession,
    *,
    model: str,
    fallback_model: str = "",
    system_prompt: str,
    user_prompt_template: str,
    temperature: float,
    max_tokens: int,
    timeout_sec: float,
    budget_sec: float,
    extra_params: Mapping[str, Any],
    actor: str,
) -> ClassificationSettingsState:
    """校验并保存生产配置；CAS 落败 409，成功返回保存后的生效值。"""
    if not system_prompt.strip():
        raise BadRequest("system prompt 不能为空或只有空白")
    if len(system_prompt) > MAX_SYSTEM_PROMPT:
        raise BadRequest(f"system prompt 不能超过 {MAX_SYSTEM_PROMPT} 字")
    template = (
        user_prompt_template
        if user_prompt_template.strip()
        else DEFAULT_USER_PROMPT_TEMPLATE
    )
    try:
        validate_user_prompt_template(template)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    if not 0 <= temperature <= 2:
        raise BadRequest("temperature 必须在 0 到 2 之间")
    if not 1 <= max_tokens <= MAX_TOKENS_LIMIT:
        raise BadRequest(f"max tokens 必须在 1 到 {MAX_TOKENS_LIMIT} 之间")
    if timeout_sec <= 0:
        raise BadRequest("单次超时必须大于 0 秒")
    if budget_sec <= 0:
        raise BadRequest("总预算必须大于 0 秒")
    if timeout_sec > TIMEOUT_LIMIT_SEC or budget_sec > TIMEOUT_LIMIT_SEC:
        raise BadRequest(f"单次超时和总预算都不能超过 {TIMEOUT_LIMIT_SEC:.0f} 秒")
    if budget_sec < timeout_sec:
        raise BadRequest("总预算不能小于单次超时：否则生产任务没有时间完成一次调用")
    if not isinstance(extra_params, dict):
        raise BadRequest("额外参数必须是 JSON 对象")
    try:
        canonical_model = require_video_model(model, purpose="素材分类")
        canonical_fallback = (
            require_video_model(fallback_model, purpose="素材分类备用模型")
            if (fallback_model or "").strip()
            else ""
        )
        check_extra_params(extra_params)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    if canonical_fallback and canonical_fallback == canonical_model:
        raise BadRequest("备用模型不能与主模型相同")

    settings = normalize_settings(
        ClassificationSettings(
            model=canonical_model,
            fallback_model=canonical_fallback,
            system_prompt=system_prompt,
            user_prompt_template=template,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_sec=timeout_sec,
            budget_sec=budget_sec,
            extra_params=dict(extra_params),
        )
    )
    entry = await read_entry(session, CLASSIFICATION_SETTINGS_KEY)
    stored: dict[str, Any] = {
        "model": settings.model,
        "system_prompt": settings.system_prompt,
        "user_prompt_template": settings.user_prompt_template,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "timeout_sec": settings.timeout_sec,
        "budget_sec": settings.budget_sec,
        "extra_params": dict(settings.extra_params),
    }
    if settings.fallback_model:
        stored["fallback_model"] = settings.fallback_model
    written = await set_json(
        session,
        CLASSIFICATION_SETTINGS_KEY,
        stored,
        # 带上读到的版本：并发保存只有一方能写成功；输的一方必须报 409，
        # 不能让「回执是自己的、库里是别人的」静默发生。
        expected_version=0 if entry is None else entry.version,
        actor=actor,
        detail="素材分类生产配置",
    )
    if not written:
        await session.rollback()
        raise Conflict("素材分类生产配置已被其他会话修改，请刷新后重试")
    await session.commit()
    return ClassificationSettingsState(settings, customized=True)


__all__ = [
    "CLASSIFICATION_SETTINGS_KEY",
    "ClassificationSettingsState",
    "read_classification_settings",
    "save_classification_settings",
]
