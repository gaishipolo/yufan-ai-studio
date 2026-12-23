"""随机改写的运行配置：存在 `app_meta`，编译时读，LLM 调试台保存。

为什么不放 `.env`：system prompt 是多行文本，而 `.env` 写入器明确拒绝换行；
它也不是供应商配置，放 `app_meta` 能顺带拿到版本 CAS 与写入历史。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest, Conflict
from core.model_references import RANDOM_REWRITE_META_KEY
from db.app_meta import get_json, read_entry, set_json
from modules.template_pack.random_config import (
    DEFAULT_LLM_MODEL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_SYSTEM_PROMPT,
    DEFAULT_TEMPERATURE,
    RandomRewriteSettings,
    default_budgets,
    effective_settings,
    parse_max_tokens,
)

#: 键带域名前缀，与 `permissions.catalog` 同一约定。
RANDOM_REWRITE_KEY = RANDOM_REWRITE_META_KEY


@dataclass(frozen=True, slots=True)
class RandomSettingsState:
    settings: RandomRewriteSettings
    #: 是否有保存过的覆盖配置（没有就是代码默认值）。
    customized: bool


def _positive_float(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _parse(raw: Any) -> RandomSettingsState:
    if not isinstance(raw, dict):
        call_timeout, total_budget = default_budgets()
        return RandomSettingsState(
            RandomRewriteSettings(
                call_timeout_sec=call_timeout,
                total_budget_sec=total_budget,
            ),
            customized=False,
        )
    try:
        temperature = float(raw.get("temperature", DEFAULT_TEMPERATURE))
    except (TypeError, ValueError):
        temperature = DEFAULT_TEMPERATURE
    # 显式 null = 按原文长度动态算；缺失/非法才回落到生产默认上限。
    max_tokens = parse_max_tokens(raw.get("max_tokens", DEFAULT_MAX_TOKENS))
    extra = raw.get("extra_params")
    system_prompt = raw.get("system_prompt")
    model = raw.get("model")
    fallback = raw.get("fallback_model")
    # 没保存过就用 .env 的全局默认；保存过就以页面为准（改动不必重启）。
    call_timeout = _positive_float(raw.get("call_timeout_sec"), 0)
    total_budget = _positive_float(raw.get("total_budget_sec"), 0)
    settings = effective_settings(
        RandomRewriteSettings(
            model=model.strip() if isinstance(model, str) and model.strip() else DEFAULT_LLM_MODEL,
            fallback_model=(
                fallback.strip()[:80] if isinstance(fallback, str) else ""
            ),
            system_prompt=(
                system_prompt
                if isinstance(system_prompt, str) and system_prompt.strip()
                else DEFAULT_SYSTEM_PROMPT
            ),
            temperature=temperature,
            max_tokens=max_tokens,
            extra_params=dict(extra) if isinstance(extra, dict) else {},
            call_timeout_sec=call_timeout or None,
            total_budget_sec=total_budget or None,
        )
    )
    return RandomSettingsState(settings, customized=True)


async def read_random_settings(session: AsyncSession) -> RandomSettingsState:
    return _parse(await get_json(session, RANDOM_REWRITE_KEY))


async def save_random_settings(
    session: AsyncSession,
    *,
    model: str,
    fallback_model: str = "",
    system_prompt: str,
    temperature: float,
    max_tokens: int | None,
    extra_params: dict[str, Any],
    call_timeout_sec: float,
    total_budget_sec: float,
    actor: str,
) -> RandomSettingsState:
    if call_timeout_sec < 1:
        raise BadRequest("单次超时必须至少 1 秒")
    if total_budget_sec < 1:
        raise BadRequest("总预算必须至少 1 秒")
    if total_budget_sec < call_timeout_sec:
        raise BadRequest("总预算不能小于单次超时：否则降级链的下一项没有时间可用")
    canonical_model = model.strip() or DEFAULT_LLM_MODEL
    canonical_fallback = (fallback_model or "").strip()
    if canonical_fallback and canonical_fallback == canonical_model:
        raise BadRequest("备用模型不能与主模型相同")
    settings = effective_settings(
        RandomRewriteSettings(
            model=canonical_model,
            fallback_model=canonical_fallback,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_params=dict(extra_params),
            call_timeout_sec=call_timeout_sec,
            total_budget_sec=total_budget_sec,
        )
    )
    entry = await read_entry(session, RANDOM_REWRITE_KEY)
    stored: dict[str, Any] = {
        "model": settings.model,
        "system_prompt": settings.system_prompt,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "extra_params": dict(settings.extra_params),
        "call_timeout_sec": settings.call_timeout_sec,
        "total_budget_sec": settings.total_budget_sec,
    }
    if settings.fallback_model:
        stored["fallback_model"] = settings.fallback_model
    written = await set_json(
        session,
        RANDOM_REWRITE_KEY,
        stored,
        # 带上读到的版本：并发保存（两个运维同时改、滚动发布两个实例）
        # 只有一方能写成功；输的一方必须报 409，不能让「回执是自己的、
        # 库里是别人的」静默发生。
        expected_version=0 if entry is None else entry.version,
        actor=actor,
        detail="随机改写配置",
    )
    if not written:
        await session.rollback()
        raise Conflict("随机改写配置已被其他会话修改，请刷新后重试")
    await session.commit()
    return RandomSettingsState(settings, customized=True)


__all__ = [
    "RANDOM_REWRITE_KEY",
    "RandomSettingsState",
    "read_random_settings",
    "save_random_settings",
]