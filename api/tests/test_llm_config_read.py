"""LLM 读取：环境变量 > 数据库快照 > 默认；供应商从键发现。"""

from __future__ import annotations

import pytest

from infra.llm.providers.source import (
    discover_provider_names,
    effective,
    provider_config,
)
from modules.llm_config.store import list_providers, read_model_chain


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


def test_页面读取走同一份快照(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置页与运行时读同一个 dict：不给 values 的地方会去摸进程状态。"""
    monkeypatch.delenv("LLM_PRIMARY_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_PRIMARY_API_KEY", raising=False)
    result = list_providers(
        {
            "LLM_PRIMARY_BASE_URL": "https://db/v1",
            "LLM_PRIMARY_API_KEY": "sk-1234",
            "LLM_PRIMARY_MODELS": '[{"id":"primary/a","upstream":"a"}]',
        }
    )
    (provider,) = result.providers
    assert provider.base_url == "https://db/v1"
    assert provider.source == "database"
    assert [model.id for model in provider.models] == ["primary/a"]


def test_模型链也从快照读且环境变量优先(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = {"LLM_MODEL_CHAIN": '["primary/a"]'}
    monkeypatch.delenv("LLM_MODEL_CHAIN", raising=False)
    assert read_model_chain(snapshot) == ("primary/a",)
    monkeypatch.setenv("LLM_MODEL_CHAIN", '["primary/b"]')
    assert read_model_chain(snapshot) == ("primary/b",)