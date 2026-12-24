"""模型思考开关：模型映射解析、LLM 客户端请求参数与视觉默认并发。"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
import pytest

from infra.llm.base import LlmMessage, LlmRequest, LlmResponse, LlmUsage
from infra.llm.client import OpenAICompatibleClient
from infra.llm.providers.openai_compatible import LLMSettings
from infra.llm.providers.source import ModelSpec, parse_model_specs
from modules.teardown import llm_settings, pipeline


def _response() -> LlmResponse:
    return LlmResponse(
        text=json.dumps({"ok": True}),
        model="upstream",
        finish_reason="stop",
        usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        platform_model="m",
    )


def _recording_client(
    captured: list[dict[str, Any]],
    *,
    models: str,
    model_specs: dict[str, ModelSpec],
) -> OpenAICompatibleClient:
    settings = LLMSettings(base_url="https://llm.example/v1", api_key="sk-test", models=models)

    def record(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "model": "upstream",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "{\"ok\": true}"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    return OpenAICompatibleClient(
        settings,
        transport=httpx.MockTransport(record),
        model_specs=model_specs,
    )


async def test_模型关闭思考时请求带_enable_thinking_false_并去掉_reasoning_effort() -> None:
    captured: list[dict[str, Any]] = []
    models = '[{"id":"qwen/fast","upstream":"qwen3.7-flash","thinking":false}]'
    specs = {spec.id: spec for spec in parse_model_specs(models)}
    client = _recording_client(captured, models=models, model_specs=specs)

    await client.complete(
        LlmRequest(
            model="qwen/fast",
            messages=(LlmMessage("user", "hi"),),
            params={"temperature": 0.2, "max_tokens": 100, "reasoning_effort": "low"},
        )
    )
    body = captured[-1]
    assert body["enable_thinking"] is False
    assert "reasoning_effort" not in body
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == 100


async def test_模型默认开启思考时请求参数保持不变() -> None:
    captured: list[dict[str, Any]] = []
    models = '[{"id":"minimax/vl","upstream":"MiniMax-VL"}]'
    specs = {spec.id: spec for spec in parse_model_specs(models)}
    client = _recording_client(captured, models=models, model_specs=specs)

    await client.complete(
        LlmRequest(
            model="minimax/vl",
            messages=(LlmMessage("user", "hi"),),
            params={"temperature": 0.2, "max_tokens": 100, "reasoning_effort": "low"},
        )
    )
    body = captured[-1]
    assert "enable_thinking" not in body
    assert body["reasoning_effort"] == "low"


def test_load_provider_带出模型思考开关(monkeypatch: pytest.MonkeyPatch) -> None:
    from infra.llm.providers import openai_compatible as oc

    values = {
        "LLM_QWEN_BASE_URL": "https://llm.example/v1",
        "LLM_QWEN_API_KEY": "sk-test",
        "LLM_QWEN_MODELS": '[{"id":"qwen/fast","upstream":"qwen3.7-flash","thinking":false}]',
    }

    class _Resolver:
        def values(self) -> dict[str, str]:
            return values

    monkeypatch.setattr(oc, "get_resolver", lambda: _Resolver())
    runtime = oc.load_provider("qwen")
    assert runtime.model_specs["qwen/fast"].thinking is False


def test_模型思考开关必须是布尔值() -> None:
    with pytest.raises(ValueError, match="思考开关必须是布尔值"):
        parse_model_specs('[{"id":"qwen/fast","upstream":"u","thinking":"false"}]')


def test_call_json_带图默认压低思考强度(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[Any] = []

    async def fake_complete(request: Any, **kwargs: Any) -> LlmResponse:
        captured.append(request)
        return _response()

    monkeypatch.setattr(pipeline, "llm_complete", fake_complete)
    monkeypatch.setattr(pipeline, "_messages_have_image", lambda _messages: True)
    asyncio.run(
        pipeline._call_json(
            "m",
            [LlmMessage(role="user", content="hi")],
            max_tokens=100,
            deadline=time.monotonic() + 30,
            temperature=0.2,
        )
    )
    assert captured[-1].params == {
        "temperature": 0.2,
        "max_tokens": 100,
        "reasoning_effort": "low",
    }


def test_视觉并发默认_6() -> None:
    assert llm_settings.feature_spec("visual").default_concurrency == 6
    assert llm_settings.defaults_for("visual").concurrency == 6
