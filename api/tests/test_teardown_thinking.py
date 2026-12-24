"""思考开关：功能配置解析、默认并发 6 与 _call_json 请求参数。"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest

from infra.llm import LlmMessage, LlmResponse, LlmUsage
from modules.teardown import llm_settings, pipeline


def _response() -> LlmResponse:
    return LlmResponse(
        text=json.dumps({"ok": True}),
        model="upstream",
        finish_reason="stop",
        usage=LlmUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        platform_model="m",
    )


def test_call_json_thinking_off_sends_enable_thinking_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[Any] = []

    async def fake_complete(request: Any, **kwargs: Any) -> LlmResponse:
        captured.append(request)
        return _response()

    monkeypatch.setattr(pipeline, "llm_complete", fake_complete)
    monkeypatch.setattr(pipeline, "_messages_have_image", lambda _messages: True)
    parsed, _tokens = asyncio.run(
        pipeline._call_json(
            "m",
            [LlmMessage(role="user", content="hi")],
            max_tokens=100,
            deadline=time.monotonic() + 30,
            temperature=0.2,
            thinking=False,
        )
    )
    assert parsed == {"ok": True}
    # 关闭思考：带 enable_thinking=false，不再附带 reasoning_effort
    assert captured[-1].params == {
        "temperature": 0.2,
        "max_tokens": 100,
        "enable_thinking": False,
    }


def test_call_json_thinking_on_keeps_reasoning_effort_for_images(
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


def test_parse_state_thinking_persistence_and_visual_concurrency_default() -> None:
    base: dict[str, Any] = {
        "model": "",
        "system_prompt": "s",
        "user_prompt_template": "t",
        "temperature": 0.2,
        "max_tokens": 100,
    }
    assert llm_settings._parse_state("translate", base).settings.thinking is True  # noqa: SLF001
    assert (  # noqa: SLF001
        llm_settings._parse_state("translate", {**base, "thinking": False}).settings.thinking
        is False
    )
    assert (  # noqa: SLF001
        llm_settings._parse_state("translate", {**base, "thinking": "no"}).settings.thinking
        is True
    )
    assert llm_settings.feature_spec("visual").default_concurrency == 6
    assert llm_settings.defaults_for("visual").concurrency == 6
