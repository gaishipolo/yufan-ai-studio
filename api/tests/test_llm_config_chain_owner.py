"""模型链语法的单一 owner 守卫。

- 语法只在 `infra.llm.providers.source` 定义；运行时适配层只做 re-export，
  不再自己实现一份（曾出现保存、迁移、运行时三套上限与非法项口径）。
- `/models` 走 `OpenAICompatibleClient.list_models()`：配置页不直接拼 httpx。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from infra.llm.client import OpenAICompatibleClient
from infra.llm.providers import source
from infra.llm.providers.openai_compatible import LLMSettings


def test_chain_grammar_has_one_owner() -> None:
    adapter = (
        Path(__file__).resolve().parents[1]
        / "src/infra/llm/providers/openai_compatible.py"
    ).read_text(encoding="utf-8")

    assert source.MAX_CHAIN == 20
    assert "MAX_CHAIN = " not in adapter
    assert "def parse_model_chain" not in adapter
    assert "def normalize_model_chain" not in adapter

    with pytest.raises(ValueError, match="llm/default"):
        source.normalize_model_chain(["primary/a", "llm/default"])
    with pytest.raises(ValueError, match="旧 llm/"):
        source.normalize_model_chain(["llm/a"])
    with pytest.raises(ValueError, match="重复"):
        source.normalize_model_chain(["primary/a", "primary/a"])
    with pytest.raises(ValueError, match="最多"):
        source.normalize_model_chain([f"primary/m{i}" for i in range(source.MAX_CHAIN + 1)])


def test_parse_model_chain_rejects_bad_json() -> None:
    with pytest.raises(ValueError, match="JSON"):
        source.parse_model_chain("{")
    assert source.parse_model_chain("") == ()
    assert source.parse_model_chain('["primary/a", "primary/b"]') == (
        "primary/a",
        "primary/b",
    )


def test_client_lists_upstream_models_through_adapter() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})

    client = OpenAICompatibleClient(
        LLMSettings(base_url="https://x.example/v1", api_key="sk"),
        transport=httpx.MockTransport(handle),
    )
    assert asyncio.run(client.list_models()) == ["a", "b"]