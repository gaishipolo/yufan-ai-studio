"""ASR 供应商配置模型、降级链与状态判断的纯逻辑测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import infra.asr as asr_infra
from core.config import get_settings
from infra.asr import ChainTranscriber, recent_fallbacks
from infra.asr.base import AsrUnavailable, Transcript, TranscriptSegment
from infra.asr.registry import (
    LOCAL_PROVIDER,
    PROVIDER_CHAIN_KEY,
    config_key,
    config_version,
    normalize_provider_name,
    parse_chain,
    parse_http_config,
    resolve_chain,
    status_from_values,
)


def _qwen_config(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "model": "qwen-audio-3.1-asr-flash",
        "mode": "sync",
        "url": "https://dashscope.example/api/v1/services/aigc/multimodal-generation/generation",
        "headers": {"X-DashScope-SSE": "disable"},
        "content_type": "json",
        "body_template": '{"model":"{{model}}","data":"{{audio_data_uri}}"}',
        "text_path": "output.text",
    }
    base.update(overrides)
    return base


def _minimax_config(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "model": "asr-1.0",
        "mode": "sync",
        "url": "https://api.minimax.example/v1/speech_to_text",
        "content_type": "multipart",
        "form_fields": {"model": "{{model}}", "response_format": "verbose_json"},
        "file_field": "file",
        "text_path": "text",
        "segments_path": "segments",
        "time_unit": "sec",
    }
    base.update(overrides)
    return base


def test_minimax_multipart预设可解析() -> None:
    cfg = parse_http_config("minimax", _minimax_config())
    assert cfg.mode == "sync"
    assert cfg.content_type == "multipart"
    assert dict(cfg.form_fields)["model"] == "{{model}}"
    assert cfg.file_field == "file"


def test_qwen_json同步模板可解析() -> None:
    cfg = parse_http_config(
        "qwen",
        _qwen_config(
            body_template=json.dumps(
                {
                    "model": "{{model}}",
                    "input": {
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {
                                        "type": "input_audio",
                                        "input_audio": {"data": "{{audio_data_uri}}"},
                                    }
                                ],
                            }
                        ]
                    },
                    "parameters": {"format": "{{format}}"},
                }
            ),
            text_path="output.text",
            segments_path="output.sentences",
            time_unit="ms",
            segment_start="begin_time",
            segment_end="end_time",
        ),
    )
    assert cfg.time_unit == "ms"
    assert cfg.segment_start == "begin_time"


def test_异步配置需要任务id查询地址与状态字段() -> None:
    with pytest.raises(ValueError, match="task_id_path"):
        parse_http_config("qwen", _qwen_config(mode="async"))
    with pytest.raises(ValueError, match="poll_url"):
        parse_http_config("qwen", _qwen_config(mode="async", task_id_path="output.task_id"))
    with pytest.raises(ValueError, match="status_path"):
        parse_http_config(
            "qwen",
            _qwen_config(
                mode="async",
                task_id_path="output.task_id",
                poll_url="https://poll.example/tasks/{{task_id}}",
                status_path="",
            ),
        )


@pytest.mark.parametrize(
    ("patch", "match"),
    [
        ({"model": ""}, "模型名"),
        ({"url": "ftp://x"}, "http"),
        ({"content_type": "json", "body_template": "not json"}, "合法 JSON"),
        ({"mode": "stream"}, "sync 或 async"),
        ({"time_unit": "min"}, "sec 或 ms"),
        ({"text_path": "", "segments_path": ""}, "text_path"),
        ({"body_template": '{"x": "{{unknown}}"}'}, "不认识的占位符"),
        ({"timeout_sec": 0}, "timeout_sec"),
    ],
)
def test_坏配置明确报错(patch: dict[str, object], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        parse_http_config("x", _qwen_config(**patch))


def test_鉴权前缀缺尾部空格时自动补空格() -> None:
    cfg = parse_http_config("x", _qwen_config(auth_prefix="Bearer"))
    assert cfg.auth_prefix == "Bearer "
    free = parse_http_config("x", _qwen_config(auth_header="", auth_prefix=""))
    assert free.auth_prefix == ""


def test_配置版本随配置变化而变() -> None:
    a = parse_http_config("qwen", _qwen_config(body_template='{"data":"{{audio_data_uri}}"}'))
    b = parse_http_config("qwen", _qwen_config(body_template='{"data":"{{audio_data_uri}}"}'))
    c = parse_http_config(
        "qwen", _qwen_config(body_template='{"data":"{{audio_base64}}"}', text_path="output.text")
    )
    assert config_version(a) == config_version(b)
    assert config_version(a) != config_version(c)
    assert len(config_version(a)) <= 80


def test_降级链解析与校验() -> None:
    assert parse_chain("") == ()
    assert parse_chain('["qwen","local"]') == ("qwen", LOCAL_PROVIDER)
    with pytest.raises(ValueError, match="重复"):
        parse_chain('["qwen","qwen"]')
    with pytest.raises(ValueError, match="保留名"):
        normalize_provider_name("local")
    with pytest.raises(ValueError, match="保留名"):
        parse_chain('["off"]')


def test_未配置链时沿用历史ASR_PROVIDER() -> None:
    settings = get_settings()
    assert resolve_chain({}, settings) == (("local",), "")
    original = settings.asr_provider
    try:
        settings.asr_provider = "off"
        assert resolve_chain({}, settings) == ((), "")
        settings.asr_provider = "something_else"
        chain, error = resolve_chain({}, settings)
        assert chain == () and "暂不支持" in error
    finally:
        settings.asr_provider = original


def test_显式链优先且可覆盖历史off() -> None:
    settings = get_settings()
    original = settings.asr_provider
    try:
        settings.asr_provider = "off"
        chain, error = resolve_chain({PROVIDER_CHAIN_KEY: '["local"]'}, settings)
        assert (chain, error) == (("local",), "")
        bad_chain, bad_error = resolve_chain({PROVIDER_CHAIN_KEY: "not json"}, settings)
        assert bad_chain == () and "配置有误" in bad_error
    finally:
        settings.asr_provider = original


def test_状态取链里第一个可用供应商_缺密钥时跳过() -> None:
    settings = get_settings()
    qwen_cfg = json.dumps(
        _qwen_config(
            body_template='{"model":"{{model}}","data":"{{audio_data_uri}}"}',
            text_path="output.text",
            segments_path="output.sentences",
            time_unit="ms",
        ),
        ensure_ascii=False,
    )
    values = {
        PROVIDER_CHAIN_KEY: '["qwen","minimax"]',
        config_key("qwen"): qwen_cfg,
        config_key("minimax"): json.dumps(_minimax_config(), ensure_ascii=False),
        "ASR_MINIMAX_API_KEY": "sk-123456",
    }
    status = status_from_values(values, settings)
    assert status.available is True
    assert status.provider == "minimax"
    assert status.model == "minimax"
    assert status.model_version.startswith("http-minimax-")
    assert status.chain == ("qwen", "minimax")

    values["ASR_MINIMAX_API_KEY"] = ""
    failed = status_from_values(values, settings)
    assert failed.available is False
    assert "qwen" in failed.reason and "未配置 API Key" in failed.reason


def test_鉴权头留空视为免鉴权() -> None:
    settings = get_settings()
    cfg = json.dumps(
        _minimax_config(auth_header="", text_path="text", segments_path="segments"),
        ensure_ascii=False,
    )
    values = {PROVIDER_CHAIN_KEY: '["selfhost"]', config_key("selfhost"): cfg}
    status = status_from_values(values, settings)
    assert status.available is True
    assert status.provider == "selfhost"


def _provider_values() -> dict[str, str]:
    qwen_cfg = json.dumps(
        _qwen_config(
            body_template='{"model":"{{model}}","data":"{{audio_data_uri}}"}',
            text_path="output.text",
        ),
        ensure_ascii=False,
    )
    return {
        PROVIDER_CHAIN_KEY: '["first","second"]',
        config_key("first"): qwen_cfg,
        "ASR_FIRST_API_KEY": "sk-first",
        config_key("second"): json.dumps(_minimax_config(), ensure_ascii=False),
        "ASR_SECOND_API_KEY": "sk-second",
    }


def test_降级链第一个失败自动切第二个并记录原因(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _provider_values()

    class _Resolver:
        def values(self) -> dict[str, str]:
            return values

    calls: list[str] = []

    class Fake:
        def __init__(self, name: str) -> None:
            self.name = name

        def transcribe(self, path: object, language: str) -> Transcript:
            calls.append(self.name)
            if self.name == "first":
                raise RuntimeError("upstream boom")
            return Transcript(
                text="兜底结果",
                segments=(TranscriptSegment(0.0, 1.0, "兜底结果"),),
                language="zh",
                model=self.name,
                model_version="v",
                provider=self.name,
                upstream_model=f"upstream-{self.name}",
            )

    monkeypatch.setattr(asr_infra, "get_resolver", lambda: _Resolver())
    monkeypatch.setattr(
        asr_infra, "_provider_transcriber", lambda name, _values, _settings: Fake(name)
    )
    result = ChainTranscriber().transcribe(Path("audio.wav"), "zh")
    assert calls == ["first", "second"]
    assert result.text == "兜底结果"
    assert result.provider == "second"
    assert result.upstream_model == "upstream-second"
    assert result.degraded is True
    fallback = recent_fallbacks()[-1]
    assert fallback["provider"] == "first" and "upstream boom" in fallback["error"]


def test_降级链全部失败时明确报错(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _provider_values()

    class _Resolver:
        def values(self) -> dict[str, str]:
            return values

    class AlwaysFail:
        def transcribe(self, path: object, language: str) -> Transcript:
            raise RuntimeError("always fail")

    monkeypatch.setattr(asr_infra, "get_resolver", lambda: _Resolver())
    monkeypatch.setattr(
        asr_infra, "_provider_transcriber", lambda name, _values, _settings: AlwaysFail()
    )
    with pytest.raises(AsrUnavailable, match="全部供应商失败"):
        ChainTranscriber().transcribe(Path("audio.wav"), "zh")


def test_降级链里不可用的供应商会被跳过(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _provider_values()
    values["ASR_FIRST_API_KEY"] = ""

    class _Resolver:
        def values(self) -> dict[str, str]:
            return values

    class Ok:
        def transcribe(self, path: object, language: str) -> Transcript:
            return Transcript(
                text="第二个",
                segments=(),
                language="zh",
                model="second",
                model_version="v",
            )

    monkeypatch.setattr(asr_infra, "get_resolver", lambda: _Resolver())
    monkeypatch.setattr(
        asr_infra, "_provider_transcriber", lambda name, _values, _settings: Ok()
    )
    result = ChainTranscriber().transcribe(Path("audio.wav"), "zh")
    assert result.text == "第二个"
    assert recent_fallbacks()[-1]["provider"] == "first"
