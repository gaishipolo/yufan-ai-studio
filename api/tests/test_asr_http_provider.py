"""通用 HTTP ASR 转写器：同步/异步、模板占位符、字段映射、切段与合并。"""

from __future__ import annotations

import asyncio
import base64
import json
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest

from core.config import get_settings
from infra.asr.http_provider import HttpAsrTranscriber
from infra.asr.registry import parse_http_config


def _wav(path: Path, seconds: float, rate: int = 16000) -> Path:
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * frames)
    return path


def _run(cfg: dict[str, Any], path: Path, handler: Any, api_key: str = "sk-test") -> Any:
    parsed = parse_http_config("demo", cfg)
    transcriber = HttpAsrTranscriber(
        parsed, api_key, get_settings(), transport=httpx.MockTransport(handler)
    )
    return asyncio.run(transcriber.atranscribe(path, "zh"))


def test_minimax_multipart上传与秒级句段映射(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 1.0)
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["content_type"] = request.headers.get("content-type", "")
        seen["body"] = request.content
        return httpx.Response(
            200,
            json={
                "text": "你好世界",
                "segments": [
                    {"start": 0.0, "end": 1.2, "text": "你好"},
                    {"start": 1.2, "end": 2.0, "text": "世界"},
                ],
            },
        )

    cfg = {
        "model": "asr-1.0",
        "url": "https://api.minimax.example/v1/speech_to_text",
        "content_type": "multipart",
        "form_fields": {"model": "{{model}}", "response_format": "verbose_json"},
        "file_field": "file",
        "text_path": "text",
        "segments_path": "segments",
    }
    result = _run(cfg, audio, handler)
    assert seen["auth"] == "Bearer sk-test"
    assert "multipart/form-data" in seen["content_type"]
    assert b'name="file"' in seen["body"]
    assert b'name="model"' in seen["body"] and b"asr-1.0" in seen["body"]
    assert result.text == "你好世界"
    assert [(s.start, s.end, s.text) for s in result.segments] == [
        (0.0, 1.2, "你好"),
        (1.2, 2.0, "世界"),
    ]
    assert result.model == "demo"
    assert result.model_version.startswith("http-demo-asr-1.0-")


def test_minimax_verbose_json_maps_speaker_and_n_speakers(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 1.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "text": "我的女人我来宠。佳怡你变啦。",
                "n_speakers": 2,
                "segments": [
                    {"start": 0.0, "end": 1.2, "speaker": "S1", "text": "我的女人我来宠。"},
                    {"start": 1.2, "end": 2.0, "speaker": "S2", "text": "佳怡你变啦。"},
                ],
            },
        )

    cfg = {
        "model": "asr-1.0",
        "url": "https://api.minimax.example/v1/speech_to_text",
        "content_type": "multipart",
        "form_fields": {"model": "{{model}}", "response_format": "verbose_json"},
        "file_field": "file",
        "text_path": "text",
        "segments_path": "segments",
    }
    result = _run(cfg, audio, handler)
    assert result.n_speakers == 2
    assert [(s.speaker, s.text) for s in result.segments] == [
        ("S1", "我的女人我来宠。"),
        ("S2", "佳怡你变啦。"),
    ]
    assert result.segments[0].start == 0.0 and result.segments[1].end == 2.0


def test_鉴权前缀不带空格也按Bearer加空格发送(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 0.5)
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"text": "ok"})

    cfg = {
        "model": "asr-1.0",
        "url": "https://api.minimax.example/v1/speech_to_text",
        "content_type": "multipart",
        "form_fields": {"model": "{{model}}"},
        "file_field": "file",
        "auth_prefix": "Bearer",
        "text_path": "text",
    }
    _run(cfg, audio, handler, api_key="sk-abc")
    assert seen["auth"] == "Bearer sk-abc"


def test_qwen_json同步_DataURI与毫秒映射(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 1.0)
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["json"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "output": {
                    "text": "这是测试。",
                    "sentence": {
                        "sentence_id": 1,
                        "begin_time": 100,
                        "end_time": 900,
                        "text": "这是测试。",
                        "sentence_end": True,
                        "words": [
                            {
                                "begin_time": 100,
                                "end_time": 400,
                                "text": "这是",
                                "punctuation": "",
                            },
                            {
                                "begin_time": 400,
                                "end_time": 900,
                                "text": "测试。",
                                "punctuation": "",
                            },
                        ],
                    },
                }
            },
        )

    cfg = {
        "model": "qwen-audio-3.1-asr-flash",
        "url": "https://dashscope.example/generation",
        "headers": {"X-DashScope-SSE": "disable"},
        "content_type": "json",
        "body_template": json.dumps(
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
        "text_path": "output.text",
        "segments_path": "output.sentence.words",
        "segment_start": "begin_time",
        "segment_end": "end_time",
        "time_unit": "ms",
    }
    result = _run(cfg, audio, handler)
    body = seen["json"]
    assert body["model"] == "qwen-audio-3.1-asr-flash"
    data_uri = body["input"]["messages"][0]["content"][0]["input_audio"]["data"]
    assert data_uri.startswith("data:audio/wav;base64,")
    assert base64.b64decode(data_uri.split(",", 1)[1]).startswith(b"RIFF")
    assert result.text == "这是测试。"
    assert [(s.start, s.end, s.text) for s in result.segments] == [
        (0.1, 0.4, "这是"),
        (0.4, 0.9, "测试。"),
    ]


def test_异步任务提交轮询下载结果且下载不带鉴权头(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 1.0)
    calls: list[tuple[str, str, str]] = []
    polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            (request.method, str(request.url), request.headers.get("authorization", ""))
        )
        if request.url.path == "/submit":
            body = json.loads(request.content)
            audio_url = body["input"]["file_urls"][0]
            assert audio_url.startswith("http://public.example/api/v1/media/tmp/asr/")
            assert audio_url.endswith("?token=t")
            return httpx.Response(200, json={"output": {"task_id": "task-9"}})
        if request.url.path == "/tasks/task-9":
            polls["count"] += 1
            if polls["count"] == 1:
                return httpx.Response(200, json={"output": {"task_status": "RUNNING"}})
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "results": [
                            {"subtask_status": "SUCCEEDED", "transcription_url": "https://cdn.example/r.json"}
                        ],
                    }
                },
            )
        if str(request.url) == "https://cdn.example/r.json":
            return httpx.Response(
                200,
                json={
                    "transcripts": [
                        {
                            "text": "异步结果",
                            "sentences": [
                                {"begin_time": 200, "end_time": 1200, "text": "异步结果"}
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(404, text="not found")

    cfg = {
        "model": "qwen-audio-3.1-asr-flash-filetrans",
        "mode": "async",
        "url": "https://dashscope.example/submit",
        "auth_prefix": "Bearer ",
        "content_type": "json",
        "body_template": json.dumps(
            {"model": "{{model}}", "input": {"file_urls": ["{{audio_url}}"]}}
        ),
        "task_id_path": "output.task_id",
        "poll_url": "https://dashscope.example/tasks/{{task_id}}",
        "status_path": "output.task_status",
        "result_url_path": "output.results[0].transcription_url",
        "poll_interval_sec": 0.01,
        "poll_timeout_sec": 5,
        "text_path": "transcripts[0].text",
        "segments_path": "transcripts[0].sentences",
        "segment_start": "begin_time",
        "segment_end": "end_time",
        "time_unit": "ms",
    }
    settings = get_settings()
    original_base = settings.asr_media_url_base
    uploaded: list[tuple[str, bytes, str]] = []
    deleted: list[str] = []

    class FakeStorage:
        async def put(self, key: str, data: bytes, content_type: str = "") -> str:
            uploaded.append((key, data, content_type))
            return key

        async def delete(self, key: str) -> None:
            deleted.append(key)

    import infra

    original_get_storage = infra.get_storage
    original_media_url = None
    try:
        settings.asr_media_url_base = "http://public.example"
        infra.get_storage = lambda: FakeStorage()  # type: ignore[assignment]
        import infra.storage.media_url as media_url

        original_media_url = media_url.browser_media_url

        async def fake_media_url(key: str, **kwargs: Any) -> str:
            return f"/api/v1/media/{key}?token=t"

        media_url.browser_media_url = fake_media_url  # type: ignore[assignment]
        result = _run(cfg, audio, handler)
    finally:
        settings.asr_media_url_base = original_base
        infra.get_storage = original_get_storage
        if original_media_url is not None:
            import infra.storage.media_url as media_url

            media_url.browser_media_url = original_media_url
    assert len(uploaded) == 1 and uploaded[0][0].startswith("tmp/asr/")
    assert uploaded[0][2] == "audio/wav"
    assert deleted == [uploaded[0][0]]
    assert result.text == "异步结果"
    assert [(s.start, s.end, s.text) for s in result.segments] == [
        (0.2, 1.2, "异步结果")
    ]
    assert polls["count"] == 2
    # 提交与轮询带鉴权头；下载第三方结果地址不带。
    assert calls[0][2] == "Bearer sk-test"
    assert calls[1][2] == "Bearer sk-test"
    result_call = [c for c in calls if c[1] == "https://cdn.example/r.json"]
    assert result_call and result_call[0][2] == ""


def test_超过供应商时长上限自动切段并合并时间轴(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 3.0)
    received_sizes: list[int] = []
    index = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        received_sizes.append(len(base64.b64decode(body["audio"])))
        idx = index["n"]
        index["n"] += 1
        return httpx.Response(
            200,
            json={"text": f"段{idx}", "segments": [{"start": 0.1, "end": 0.9, "text": f"段{idx}"}]},
        )

    cfg = {
        "model": "m",
        "url": "https://x.example/asr",
        "content_type": "json",
        "body_template": json.dumps({"model": "{{model}}", "audio": "{{audio_base64}}"}),
        "text_path": "text",
        "segments_path": "segments",
        "time_unit": "sec",
        "max_duration_sec": 1,
    }
    result = _run(cfg, audio, handler)
    assert index["n"] == 3
    assert len(received_sizes) == 3
    assert result.text == "段0段1段2"
    assert [(s.start, s.end, s.text) for s in result.segments] == [
        (0.1, 0.9, "段0"),
        (1.1, 1.9, "段1"),
        (2.1, 2.9, "段2"),
    ]


def test_只有整段文本时补一条覆盖整段的句段(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 2.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "只有文本"})

    cfg = {
        "model": "m",
        "url": "https://x.example/asr",
        "content_type": "json",
        "body_template": '{"audio":"{{audio_data_uri}}"}',
        "text_path": "text",
    }
    result = _run(cfg, audio, handler)
    assert result.text == "只有文本"
    assert [(s.start, s.end, s.text) for s in result.segments] == [(0.0, 2.0, "只有文本")]


def test_同步HTTP错误抛错并由上层降级(tmp_path: Path) -> None:
    audio = _wav(tmp_path / "audio.wav", 1.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    cfg = {
        "model": "m",
        "url": "https://x.example/asr",
        "content_type": "json",
        "body_template": '{"audio":"{{audio_data_uri}}"}',
        "text_path": "text",
    }
    with pytest.raises(RuntimeError, match="HTTP 500"):
        _run(cfg, audio, handler)


def test_only_one_inline_audio_field_is_base64_encoded_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模板只用 audio_data_uri 时只编码一次（审查 P2-5）。"""
    import infra.asr.http_provider as provider

    audio = _wav(tmp_path / "audio.wav", 1.0)
    calls: list[int] = []
    real_b64 = base64.b64encode

    def counting_b64(data: Any) -> bytes:
        calls.append(len(data))
        return real_b64(data)

    monkeypatch.setattr(provider.base64, "b64encode", counting_b64)
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"text": "ok"})

    cfg = {
        "model": "m",
        "url": "https://x.example/asr",
        "content_type": "json",
        "body_template": json.dumps({"audio": "{{audio_data_uri}}"}),
        "text_path": "text",
    }
    result = _run(cfg, audio, handler)
    assert result.text == "ok"
    assert len(calls) == 1, "同一段音频只应 base64 编码一次"
    data_uri = seen["body"]["audio"]
    assert base64.b64decode(data_uri.split(",", 1)[1]).startswith(b"RIFF")


def test_multipart_does_not_build_base64_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """multipart 直接传原始字节，不应构造 base64（审查 P2-5）。"""
    import infra.asr.http_provider as provider

    audio = _wav(tmp_path / "audio.wav", 1.0)
    calls: list[int] = []
    real_b64 = base64.b64encode

    def counting_b64(data: Any) -> bytes:
        calls.append(len(data))
        return real_b64(data)

    monkeypatch.setattr(provider.base64, "b64encode", counting_b64)

    def handler(request: httpx.Request) -> httpx.Response:
        assert b"RIFF" in request.content
        return httpx.Response(200, json={"text": "ok"})

    cfg = {
        "model": "asr-1.0",
        "url": "https://api.minimax.example/v1/speech_to_text",
        "content_type": "multipart",
        "form_fields": {"model": "{{model}}"},
        "file_field": "file",
        "text_path": "text",
    }
    result = _run(cfg, audio, handler)
    assert result.text == "ok"
    assert calls == [], "multipart 上传不应构造音频 base64"


def _run_async_result_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    transcription_url: str,
    result_handler: Any,
) -> tuple[Any, list[str]]:
    """跑一次异步转写：提交/轮询打桩，结果地址的响应交给 result_handler。"""
    audio = _wav(tmp_path / "audio.wav", 0.5)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path == "/submit":
            return httpx.Response(200, json={"output": {"task_id": "task-1"}})
        if request.url.path == "/tasks/task-1":
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_status": "SUCCEEDED",
                        "results": [{"transcription_url": transcription_url}],
                    }
                },
            )
        return result_handler(request)

    settings = get_settings()
    monkeypatch.setattr(settings, "asr_media_url_base", "http://public.example")

    class FakeStorage:
        async def put(self, key: str, data: bytes, content_type: str = "") -> str:
            return key

        async def delete(self, key: str) -> None:
            return None

    import infra
    import infra.storage.media_url as media_url

    monkeypatch.setattr(infra, "get_storage", lambda: FakeStorage())

    async def fake_media_url(key: str, **kwargs: Any) -> str:
        return f"/api/v1/media/{key}?token=t"

    monkeypatch.setattr(media_url, "browser_media_url", fake_media_url)

    cfg = {
        "model": "qwen-audio-filetrans",
        "mode": "async",
        "url": "https://dashscope.example/submit",
        "auth_prefix": "Bearer ",
        "content_type": "json",
        "body_template": json.dumps(
            {"model": "{{model}}", "input": {"file_urls": ["{{audio_url}}"]}}
        ),
        "task_id_path": "output.task_id",
        "poll_url": "https://dashscope.example/tasks/{{task_id}}",
        "status_path": "output.task_status",
        "result_url_path": "output.results[0].transcription_url",
        "poll_interval_sec": 0.01,
        "poll_timeout_sec": 5,
        "text_path": "text",
    }
    parsed = parse_http_config("demo", cfg)
    transcriber = HttpAsrTranscriber(
        parsed, "sk-test", settings, transport=httpx.MockTransport(handler)
    )
    return asyncio.run(transcriber.atranscribe(audio, "zh")), calls


def test_异步结果地址拒绝内网地址(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """审查 P2-3：result_url 来自供应商响应，GET 前必须过公网地址校验。"""
    fetched: list[str] = []

    def result_handler(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        return httpx.Response(200, json={"text": "不该被访问"})

    with pytest.raises(RuntimeError, match="非公网|内网"):
        _run_async_result_case(
            tmp_path,
            monkeypatch,
            transcription_url="http://127.0.0.1:8080/result.json",
            result_handler=result_handler,
        )
    assert fetched == [], "内网地址在校验阶段就该被拒绝，不能真的发请求"


def test_异步结果重定向到内网被逐跳拒绝(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """审查 P2-3：重定向每一跳都要过校验，不能跳到 127.0.0.1 再取内容。"""
    fetched: list[str] = []

    def result_handler(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        if request.url.host == "cdn.example":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/evil.json"})
        return httpx.Response(200, json={"text": "不该被访问"})

    with pytest.raises(RuntimeError, match="重定向|非公网|内网"):
        _run_async_result_case(
            tmp_path,
            monkeypatch,
            transcription_url="https://cdn.example/r.json",
            result_handler=result_handler,
        )
    assert not any("127.0.0.1" in url for url in fetched), "重定向后的内网地址被真实请求了"


def test_异步结果响应体超过上限被拒绝(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """审查 P2-3：结果 JSON 不能无上限读进内存。"""
    import infra.asr.http_provider as http_provider

    monkeypatch.setattr(http_provider, "_MAX_RESULT_BYTES", 1024)
    big = json.dumps({"text": "x" * 4096}).encode("utf-8")

    def result_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=big, headers={"content-type": "application/json"})

    with pytest.raises(RuntimeError, match="上限"):
        _run_async_result_case(
            tmp_path,
            monkeypatch,
            transcription_url="https://cdn.example/r.json",
            result_handler=result_handler,
        )
