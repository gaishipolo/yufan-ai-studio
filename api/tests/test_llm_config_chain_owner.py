"""模型链语法的单一 owner 守卫 + 运行时链的来源守卫。

- 语法只在 `infra.llm.providers.source` 定义；运行时适配层只做 re-export，
  不再自己实现一份（曾出现保存、迁移、运行时三套上限与非法项口径）。
- 运行时读链与配置页同源：都从 resolver 的运行时快照读 `LLM_MODEL_CHAIN`，
  不再摸 `LLMSettings` 的 `.env` 字段（那样页面写库要重启才生效）。
- `/models` 走 `OpenAICompatibleClient.list_models()`：配置页不直接拼 httpx。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from infra.llm import client as client_module
from infra.llm.base import LlmMessage, LlmRequest, LlmResponse, LlmUsage
from infra.llm.client import OpenAICompatibleClient
from infra.llm.client import complete as complete_via_chain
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


async def test_runtime_chain_reads_the_resolver_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """运行时链来自 resolver 快照，而不是 `LLMSettings.model_chain` 的 `.env` 字段。

    页面把链写进数据库后，下一个请求就该生效；如果这里退回读 pydantic 的
    `.env` 字段，测试会看到空链（env 里没有 `LLM_MODEL_CHAIN`）。
    """
    monkeypatch.delenv("LLM_MODEL_CHAIN", raising=False)

    class _Resolver:
        def values(self) -> dict[str, str]:
            return {"LLM_MODEL_CHAIN": '["primary/a","primary/b"]'}

    seen: list[str] = []

    async def fake_complete_one(
        request: LlmRequest, platform_id: str, *, timeout_sec: float | None = None
    ) -> LlmResponse:
        seen.append(platform_id)
        return LlmResponse(
            text="ok",
            model=platform_id,
            finish_reason="stop",
            usage=LlmUsage(0, 0, 0),
            platform_model=platform_id,
        )

    monkeypatch.setattr(client_module, "get_resolver", lambda: _Resolver())
    monkeypatch.setattr(client_module, "_complete_one", fake_complete_one)

    response = await complete_via_chain(
        LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),))
    )

    assert seen == ["primary/a"]
    assert response.platform_model == "primary/a"


async def test_runtime_rejects_a_broken_chain_from_the_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.exceptions import BadRequest

    monkeypatch.delenv("LLM_MODEL_CHAIN", raising=False)

    class _Resolver:
        def values(self) -> dict[str, str]:
            return {"LLM_MODEL_CHAIN": "not-json"}

    monkeypatch.setattr(client_module, "get_resolver", lambda: _Resolver())
    with pytest.raises(BadRequest, match="模型优先链"):
        await complete_via_chain(
            LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),))
        )


async def test_runtime_chain_has_no_models_is_400(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.exceptions import BadRequest

    monkeypatch.delenv("LLM_MODEL_CHAIN", raising=False)

    class _Resolver:
        def values(self) -> dict[str, str]:
            return {}

    monkeypatch.setattr(client_module, "get_resolver", lambda: _Resolver())
    with pytest.raises(BadRequest, match="没有可用模型"):
        await complete_via_chain(
            LlmRequest(model="llm/default", messages=(LlmMessage("user", "hi"),))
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
