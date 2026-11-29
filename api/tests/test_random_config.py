"""随机改写生效配置：默认预算、覆盖、回执口径的唯一 owner。"""

from __future__ import annotations

from core.config import get_settings
from modules.template_pack.random_config import (
    DEFAULT_MAX_TOKENS,
    RandomRewriteSettings,
    default_budgets,
    effective_budgets,
    effective_settings,
    parse_max_tokens,
    settings_payload,
)
from modules.template_pack.random_settings import _parse


def test_默认预算总预算不小于单次() -> None:
    call, total = default_budgets()

    assert call >= 1
    assert total >= call


def test_页面保存的预算优先() -> None:
    assert effective_budgets(
        RandomRewriteSettings(call_timeout_sec=7.5, total_budget_sec=9.0)
    ) == (7.5, 9.0)


def test_总预算小于单次时抬到单次() -> None:
    assert effective_budgets(
        RandomRewriteSettings(call_timeout_sec=10.0, total_budget_sec=3.0)
    ) == (10.0, 10.0)


def test_缺项回落到环境默认() -> None:
    cfg = get_settings()
    expected = default_budgets()

    assert effective_budgets(RandomRewriteSettings()) == expected
    assert expected[0] >= cfg.llm_rewrite_call_timeout_sec
    assert expected[1] >= cfg.llm_rewrite_total_budget_sec


def test_回执字段补齐为生效值() -> None:
    payload = settings_payload(RandomRewriteSettings())

    assert payload["call_timeout_sec"] == default_budgets()[0]
    assert payload["total_budget_sec"] == default_budgets()[1]
    assert effective_settings(RandomRewriteSettings()).call_timeout_sec == default_budgets()[0]


def test_max_tokens显式null保留为动态预算() -> None:
    assert parse_max_tokens(None) is None
    assert parse_max_tokens(0) == DEFAULT_MAX_TOKENS
    assert parse_max_tokens("bad") == DEFAULT_MAX_TOKENS
    assert parse_max_tokens(321) == 321


def test_app_meta里的null不会被默认上限覆盖() -> None:
    state = _parse({"max_tokens": None})

    assert state.customized is True
    assert state.settings.max_tokens is None


def test_app_meta缺失max_tokens仍用生产默认() -> None:
    state = _parse({})

    assert state.settings.max_tokens == DEFAULT_MAX_TOKENS