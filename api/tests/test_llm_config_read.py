"""LLM 读取：环境变量 > 数据库快照 > 默认；供应商从键发现。"""

from __future__ import annotations

from infra.llm.providers.source import (
    discover_provider_names,
    effective,
    provider_config,
)


def test_effective_priority(monkeypatch) -> None:
    monkeypatch.setenv("LLM_X_BASE_URL", "https://env")
    assert effective("LLM_X_BASE_URL", {"LLM_X_BASE_URL": "https://db"}) == (
        "https://env",
        "environment",
    )
    monkeypatch.delenv("LLM_X_BASE_URL")
    assert effective("LLM_X_BASE_URL", {"LLM_X_BASE_URL": "https://db"}) == (
        "https://db",
        "database",
    )
    assert effective("LLM_X_BASE_URL", {}) == ("", "default")


def test_discover_from_values_and_env(monkeypatch) -> None:
    monkeypatch.setenv("LLM_ENVONLY_BASE_URL", "https://env")
    names = discover_provider_names(
        {
            "LLM_PRIMARY_BASE_URL": "https://db",
            "LLM_PRIMARY_API_KEY": "x",
        }
    )
    assert names == ("envonly", "primary")


def test_provider_config_reads_values() -> None:
    config = provider_config(
        "primary",
        {
            "LLM_PRIMARY_BASE_URL": "https://db/v1",
            "LLM_PRIMARY_API_KEY": "sk",
            "LLM_PRIMARY_MODELS": '[{"id":"primary/a","upstream":"a"}]',
        },
    )
    assert config.base_url == "https://db/v1"
    assert config.api_key == "sk"