"""拆解自动选模型继承全局降级链：视觉只选同能力模型，手动固定不走链。"""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

from infra.llm.providers.source import resolve_model_profile
from infra.runtime_settings.resolve import reset_resolver
from modules.teardown.llm_settings import (
    FeatureState,
    defaults_for,
    runtime_config,
)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("LLM_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(
        "LLM_MODEL_CHAIN",
        '["minimax/vision","qwen/vision","qwen/text"]',
    )
    monkeypatch.setenv("LLM_MINIMAX_BASE_URL", "https://minimax.example/v1")
    monkeypatch.setenv("LLM_MINIMAX_API_KEY", "sk-test")
    monkeypatch.setenv(
        "LLM_MINIMAX_MODELS",
        '[{"id":"minimax/vision","upstream":"V","capabilities":["text","image"]}]',
    )
    monkeypatch.setenv("LLM_QWEN_BASE_URL", "https://qwen.example/v1")
    monkeypatch.setenv("LLM_QWEN_API_KEY", "sk-test")
    monkeypatch.setenv(
        "LLM_QWEN_MODELS",
        '[{"id":"qwen/vision","upstream":"QV","capabilities":["text","image"]},'
        '{"id":"qwen/text","upstream":"QT","capabilities":["text"]}]',
    )
    reset_resolver()


def test_自动模式的文本功能降级到链里后续具备文本能力的模型() -> None:
    cfg = runtime_config("translate", {}, auto_model="minimax/vision")
    assert cfg.fallbacks == ("qwen/vision", "qwen/text")


def test_自动模式的视觉功能只降级到具备文本和图片能力的模型() -> None:
    cfg = runtime_config("visual", {}, auto_model="minimax/vision")
    assert cfg.fallbacks == ("qwen/vision",)


def test_手动固定模型时不生成链式降级候选() -> None:
    settings = replace(defaults_for("visual"), model="minimax/vision")
    states = {"visual": FeatureState(settings=settings, customized=True)}
    cfg = runtime_config("visual", states, auto_model="")
    assert cfg.model == "minimax/vision"
    assert cfg.fallbacks == ()
    assert resolve_model_profile(cfg.model, {}).model_id == "minimax/vision"
