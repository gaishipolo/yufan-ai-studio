"""LLM 读取：环境变量 > 数据库快照 > 默认；供应商从键发现。"""

from __future__ import annotations

import pytest

from infra.llm.providers.source import (
    DEFAULT_CAPABILITIES,
    discover_provider_names,
    effective,
    parse_model_specs,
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


# --------------------------------------------------------------------------- #
# 模型能力：默认文本；历史配置（没有 capabilities 字段）不被拒绝
# --------------------------------------------------------------------------- #
def test_历史模型配置没有能力字段时按文本读() -> None:
    (spec,) = parse_model_specs('[{"id":"primary/a","upstream":"a"}]')
    assert spec.capabilities == DEFAULT_CAPABILITIES == ("text",)


def test_模型能力小写去重并按规范顺序输出() -> None:
    (spec,) = parse_model_specs(
        '[{"id":"primary/v","upstream":"v",'
        '"capabilities":["Video","TEXT","video","Image"]}]'
    )
    assert spec.capabilities == ("text", "image", "video")


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ('[{"id":"p/a","upstream":"a","capabilities":["audio"]}]', "可选"),
        ('[{"id":"p/a","upstream":"a","capabilities":[]}]', "不能为空"),
        ('[{"id":"p/a","upstream":"a","capabilities":"text"}]', "必须是数组"),
    ],
    ids=["unknown", "empty", "not-array"],
)
def test_非法模型能力明确报错(raw: str, match: str) -> None:
    """写错能力不能静默当成文本：读配置时就报错，页面按 configError 展示。"""
    with pytest.raises(ValueError, match=match):
        parse_model_specs(raw)


def test_页面读取带出每个模型的能力(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRIMARY_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_PRIMARY_MODELS", raising=False)
    result = list_providers(
        {
            "LLM_PRIMARY_BASE_URL": "https://db/v1",
            "LLM_PRIMARY_MODELS": (
                '[{"id":"primary/a","upstream":"a"},'
                '{"id":"primary/v","upstream":"v","capabilities":["text","video"]}]'
            ),
        }
    )
    (provider,) = result.providers
    assert {model.id: model.capabilities for model in provider.models} == {
        "primary/a": ("text",),
        "primary/v": ("text", "video"),
    }


# --------------------------------------------------------------------------- #
# 模型单价：每百万 token 的输入/输出单价，缺省表示未配置
# --------------------------------------------------------------------------- #
def test_模型单价可解析且缺省为空() -> None:
    (plain,) = parse_model_specs('[{"id":"primary/a","upstream":"a"}]')
    assert plain.input_price_per_mtok is None and plain.output_price_per_mtok is None

    (priced,) = parse_model_specs(
        '[{"id":"primary/a","upstream":"a","input_price_per_mtok":2,'
        '"output_price_per_mtok":8.5}]'
    )
    assert priced.input_price_per_mtok == 2.0
    assert priced.output_price_per_mtok == 8.5
    assert priced.cost_of(1_000_000, 1_000_000) == 10.5
    assert priced.cost_of(1_000, 500) == (1000 * 2 + 500 * 8.5) / 1_000_000
    assert plain.cost_of(1000, 500) is None


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ('[{"id":"p/a","upstream":"a","input_price_per_mtok":-1}]', "不小于 0"),
        ('[{"id":"p/a","upstream":"a","output_price_per_mtok":"2"}]', "必须是数字"),
        ('[{"id":"p/a","upstream":"a","input_price_per_mtok":true}]', "必须是数字"),
    ],
    ids=["negative", "string", "bool"],
)
def test_非法模型单价明确报错(raw: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        parse_model_specs(raw)


def test_按平台模型id算调用费用() -> None:
    from infra.llm.providers.source import model_call_cost

    values = {
        "LLM_PRIMARY_BASE_URL": "https://db/v1",
        "LLM_PRIMARY_MODELS": (
            '[{"id":"primary/a","upstream":"a",'
            '"input_price_per_mtok":1,"output_price_per_mtok":2}]'
        ),
    }
    assert model_call_cost("primary/a", 1_000_000, 500_000, values) == 2.0
    assert model_call_cost("primary/missing", 100, 100, values) is None
