"""通用 HTTP 语音转写器：按配置拼请求、传音频、解析返回、处理异步任务与切段。

不认识任何具体厂商：同步/异步、multipart/JSON、模板占位符、字段路径、时间单位
都由 `AsrHttpConfig` 决定。业务侧只看到统一的 `Transcript`。
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import tempfile
import time
import uuid
import wave
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from core.config import Settings
from core.redact import redact_text
from infra.asr.base import (
    AsrRetryableError,
    Transcript,
    TranscriptSegment,
    TranscriptWord,
    record_audio_cleanup,
)
from infra.asr.registry import AsrHttpConfig, config_version
from infra.http import validate_public_url

__all__ = ["HttpAsrTranscriber"]

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
_TOKEN_RE = re.compile(r"\[\d+\]|[^.\[\]]+")
_MAX_ERROR_BODY = 200
#: 异步转写结果 JSON 的响应体上限（防止供应商响应异常/被篡改把内存打满，审查 P2-3）
_MAX_RESULT_BYTES = 16 * 1024 * 1024
_MAX_RESULT_REDIRECTS = 5


def _render(text: str, ctx: Mapping[str, str]) -> str:
    return _PLACEHOLDER_RE.sub(lambda m: ctx.get(m.group(1), ""), text)


def _render_json(value: Any, ctx: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        return _render(value, ctx)
    if isinstance(value, list):
        return [_render_json(item, ctx) for item in value]
    if isinstance(value, dict):
        return {key: _render_json(item, ctx) for key, item in value.items()}
    return value


def get_path(data: Any, path: str) -> Any:
    """按 `a.b[0].c` 形式的路径取 JSON 字段；取不到返回 None。"""
    if not path:
        return None
    current: Any = data
    for token in _TOKEN_RE.findall(path):
        if token.startswith("["):
            index = int(token[1:-1])
            if not isinstance(current, list) or index < 0 or index >= len(current):
                return None
            current = current[index]
        else:
            if not isinstance(current, Mapping):
                return None
            current = current.get(token)
        if current is None:
            return None
    return current


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _as_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


@dataclass(frozen=True, slots=True)
class _Chunk:
    path: Path
    start: float
    duration: float


@contextmanager
def _audio_chunks(path: Path, cfg: AsrHttpConfig) -> Iterator[list[_Chunk]]:
    """按供应商上限切段；不超限时直接返回原文件（不复制）。"""
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            frames = wav.getnframes()
    except (wave.Error, EOFError, OSError):
        yield [_Chunk(path, 0.0, 0.0)]
        return
    if rate <= 0 or frames <= 0:
        yield [_Chunk(path, 0.0, 0.0)]
        return
    duration = frames / rate
    bytes_per_frame = channels * width
    limits: list[int] = []
    if cfg.max_duration_sec > 0:
        limits.append(int(cfg.max_duration_sec * rate))
    if cfg.max_bytes > 0 and bytes_per_frame > 0:
        usable = max(bytes_per_frame, cfg.max_bytes - 44)
        limits.append(usable // bytes_per_frame)
    chunk_frames = min(limits) if limits else frames
    if chunk_frames <= 0 or frames <= chunk_frames:
        yield [_Chunk(path, 0.0, duration)]
        return
    with tempfile.TemporaryDirectory(prefix="asr-chunks-") as folder:
        chunks: list[_Chunk] = []
        with wave.open(str(path), "rb") as src:
            offset = 0
            index = 0
            while offset < frames:
                count = min(chunk_frames, frames - offset)
                src.setpos(offset)
                data = src.readframes(count)
                chunk_path = Path(folder) / f"chunk-{index:04d}.wav"
                with wave.open(str(chunk_path), "wb") as dst:
                    dst.setnchannels(channels)
                    dst.setsampwidth(width)
                    dst.setframerate(rate)
                    dst.writeframes(data)
                chunks.append(_Chunk(chunk_path, offset / rate, count / rate))
                offset += count
                index += 1
        yield chunks


def _submit_placeholders(cfg: AsrHttpConfig) -> set[str]:
    """提交请求模板用到哪些占位符（决定是否构造体积很大的音频字段）。"""
    texts = [cfg.url, cfg.body_template]
    texts.extend(value for _, value in cfg.headers)
    texts.extend(value for _, value in cfg.form_fields)
    found: set[str] = set()
    for text in texts:
        found.update(_PLACEHOLDER_RE.findall(text))
    return found


class HttpAsrTranscriber:
    """通用 HTTP 转写器。`transport` 仅供测试注入 httpx.MockTransport。"""

    def __init__(
        self,
        cfg: AsrHttpConfig,
        api_key: str,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cfg = cfg
        self.api_key = api_key
        self.settings = settings
        self._transport = transport

    # ---------- 同步入口（业务侧在线程里调用） ----------

    def transcribe(self, path: Path, language: str) -> Transcript:
        return asyncio.run(self.atranscribe(path, language))

    async def atranscribe(self, path: Path, language: str) -> Transcript:
        lang = (language or "").strip() or self.cfg.language
        with _audio_chunks(path, self.cfg) as chunks:
            texts: list[str] = []
            segments: list[TranscriptSegment] = []
            words: list[TranscriptWord] = []
            n_speakers: list[int] = []
            detected = ""
            for chunk in chunks:
                result = await self._transcribe_chunk(chunk, lang)
                if result.text:
                    texts.append(result.text)
                if result.n_speakers:
                    n_speakers.append(result.n_speakers)
                for seg in result.segments:
                    segments.append(
                        TranscriptSegment(
                            start=round(seg.start + chunk.start, 3),
                            end=round(seg.end + chunk.start, 3),
                            text=seg.text,
                            words=tuple(
                                TranscriptWord(
                                    start=round(w.start + chunk.start, 3),
                                    end=round(w.end + chunk.start, 3),
                                    text=w.text,
                                    speaker=w.speaker,
                                )
                                for w in seg.words
                            ),
                            speaker=seg.speaker,
                        )
                    )
                for word in result.words:
                    words.append(
                        TranscriptWord(
                            start=round(word.start + chunk.start, 3),
                            end=round(word.end + chunk.start, 3),
                            text=word.text,
                            speaker=word.speaker,
                        )
                    )
                if not detected and result.language:
                    detected = result.language
        text = "".join(texts).strip()
        if not text and segments:
            text = "".join(seg.text for seg in segments).strip()
        return Transcript(
            text=text,
            segments=tuple(segments),
            language=detected or lang,
            model=self.cfg.name,
            model_version=config_version(self.cfg),
            provider=self.cfg.name,
            upstream_model=self.cfg.model,
            words=tuple(words),
            n_speakers=max((n for n in n_speakers if n > 0), default=0),
        )

    async def _transcribe_chunk(self, chunk: _Chunk, language: str) -> Transcript:
        data = chunk.path.read_bytes()
        ctx = {
            "model": self.cfg.model,
            "language": language,
            "filename": chunk.path.name,
            "mime": "audio/wav",
            "format": "wav",
        }
        # 只构造模板实际引用到的音频字段；base64 只编码一次（审查 P2-5）。
        placeholders = _submit_placeholders(self.cfg)
        if "audio_base64" in placeholders or "audio_data_uri" in placeholders:
            encoded_audio = base64.b64encode(data).decode("ascii")
            if "audio_base64" in placeholders:
                ctx["audio_base64"] = encoded_audio
            if "audio_data_uri" in placeholders:
                ctx["audio_data_uri"] = f"data:audio/wav;base64,{encoded_audio}"
        uploaded_key = ""
        try:
            if "audio_url" in placeholders:
                ctx["audio_url"], uploaded_key = await self._upload_audio(data)
            if self.cfg.mode == "async":
                payload = await self._run_async(ctx, data)
            else:
                payload = await self._submit(ctx, data)
            return self._map_result(payload, chunk.duration, language)
        finally:
            if uploaded_key:
                await self._delete_audio(uploaded_key)

    # ---------- 请求构造与发送 ----------

    def _client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(self.cfg.timeout_sec, connect=min(10.0, self.cfg.timeout_sec))
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self._transport,
            follow_redirects=False,
        )

    def _auth_value(self) -> str:
        if not self.api_key:
            return ""
        prefix = self.cfg.auth_prefix
        if prefix and not prefix.endswith((" ", "\t")):
            prefix = prefix + " "
        return f"{prefix}{self.api_key}"

    def _headers(
        self, extra: tuple[tuple[str, str], ...], ctx: Mapping[str, str]
    ) -> dict[str, str]:
        headers = {name: _render(value, ctx) for name, value in extra}
        if self.cfg.auth_header.strip():
            value = self._auth_value()
            if value:
                headers[self.cfg.auth_header.strip()] = value
        return headers

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        content: bytes | None = None,
        data: Mapping[str, str] | None = None,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
    ) -> Any:
        try:
            async with self._client() as client:
                response = await client.request(
                    method,
                    url,
                    headers=dict(headers),
                    content=content,
                    data=dict(data) if data is not None else None,
                    files=dict(files) if files is not None else None,
                )
        except httpx.TimeoutException as exc:
            raise AsrRetryableError(f"请求超时：{type(exc).__name__}") from exc
        except httpx.HTTPError as exc:
            if isinstance(exc, httpx.TransportError):
                raise AsrRetryableError(f"请求失败：{type(exc).__name__}") from exc
            raise RuntimeError(f"请求失败：{type(exc).__name__}") from exc
        if response.status_code >= 400:
            body = redact_text((response.text or "").strip().replace("\n", " "), _MAX_ERROR_BODY)
            message = f"HTTP {response.status_code}：{body}"
            if response.status_code == 429 or response.status_code >= 500:
                raise AsrRetryableError(message)
            raise RuntimeError(message)
        try:
            return response.json()
        except ValueError as exc:
            raise RuntimeError(f"响应不是合法 JSON（HTTP {response.status_code}）") from exc

    async def _submit(self, ctx: Mapping[str, str], data: bytes) -> Any:
        url = _render(self.cfg.url, ctx)
        headers = self._headers(self.cfg.headers, ctx)
        method = self.cfg.method
        if self.cfg.content_type == "multipart":
            form = {name: _render(value, ctx) for name, value in self.cfg.form_fields}
            files = {self.cfg.file_field: (ctx["filename"], data, ctx["mime"])}
            return await self._request(method, url, headers=headers, data=form, files=files)
        try:
            template = json.loads(self.cfg.body_template)
        except ValueError as exc:  # 保存时已校验，双保险
            raise RuntimeError("请求体模板不是合法 JSON") from exc
        body = _render_json(template, ctx)
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
        return await self._request(method, url, headers=headers, content=encoded)

    async def _run_async(self, ctx: Mapping[str, str], data: bytes) -> Any:
        payload = await self._submit(ctx, data)
        task_id = _as_text(get_path(payload, self.cfg.task_id_path))
        if not task_id:
            raise RuntimeError("异步任务响应缺少 task_id")
        poll_ctx = dict(ctx)
        poll_ctx["task_id"] = task_id
        deadline = time.monotonic() + self.cfg.poll_timeout_sec
        last_status = ""
        while True:
            url = _render(self.cfg.poll_url, poll_ctx)
            headers = self._headers(self.cfg.poll_headers, poll_ctx)
            payload = await self._request(self.cfg.poll_method, url, headers=headers)
            last_status = _as_text(get_path(payload, self.cfg.status_path))
            if last_status in self.cfg.success_values:
                break
            if last_status in self.cfg.failure_values:
                raise RuntimeError(f"异步任务失败：{last_status}")
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"异步任务超时（{self.cfg.poll_timeout_sec}s）：状态={last_status or '未知'}"
                )
            await asyncio.sleep(self.cfg.poll_interval_sec)
        if not self.cfg.result_url_path:
            return payload
        result_url = _as_text(get_path(payload, self.cfg.result_url_path))
        if not result_url:
            raise RuntimeError("异步结果缺少转写结果地址")
        if not result_url.startswith(("http://", "https://")):
            raise RuntimeError("转写结果地址不是 http(s) URL")
        # 结果文件地址可能是第三方签名链接：不带本次供应商的鉴权头，避免泄露密钥。
        # 地址来自供应商响应：下载前过公网地址校验 + 重定向逐跳校验 + 大小上限。
        return await self._fetch_result(result_url)

    async def _fetch_result(self, result_url: str) -> Any:
        """下载异步转写结果 JSON（审查 P2-3）。

        result_url 来自供应商轮询响应，只判 http(s) 前缀不够：必须过
        `validate_public_url`，重定向手动逐跳跟随并每跳重新校验，响应体流式
        读取并限制大小。使用 `self._client()` 以保留测试注入的 transport。
        """
        current = result_url
        for hop in range(_MAX_RESULT_REDIRECTS + 1):
            try:
                validate_public_url(current, label="转写结果地址")
            except ValueError as exc:
                raise RuntimeError(str(exc)) from exc
            try:
                async with (
                    self._client() as client,
                    client.stream("GET", current) as response,
                ):
                    if response.is_redirect:
                        if hop >= _MAX_RESULT_REDIRECTS:
                            raise RuntimeError(
                                f"下载结果失败：重定向超过 {_MAX_RESULT_REDIRECTS} 次"
                            )
                        location = response.headers.get("location")
                        if not location:
                            raise RuntimeError("下载结果失败：重定向缺少 Location")
                        current = str(response.url.join(location))
                        continue
                    if response.status_code >= 400:
                        raise RuntimeError(f"下载结果失败：HTTP {response.status_code}")
                    declared = response.headers.get("content-length", "")
                    if declared.isdigit() and int(declared) > _MAX_RESULT_BYTES:
                        raise RuntimeError("下载结果失败：响应体超过上限")
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > _MAX_RESULT_BYTES:
                            raise RuntimeError("下载结果失败：响应体超过上限")
                        chunks.append(chunk)
                    try:
                        return json.loads(b"".join(chunks))
                    except ValueError as exc:
                        raise RuntimeError("转写结果不是合法 JSON") from exc
            except httpx.HTTPError as exc:
                raise RuntimeError(f"下载结果失败：{type(exc).__name__}") from exc
        raise RuntimeError("下载结果失败：重定向次数过多")

    # ---------- 返回映射 ----------

    def _map_result(self, payload: Any, duration: float, language: str) -> Transcript:
        cfg = self.cfg
        text = _as_text(get_path(payload, cfg.text_path)) if cfg.text_path else ""
        segments: list[TranscriptSegment] = []
        words: list[TranscriptWord] = []
        raw_segments = get_path(payload, cfg.segments_path) if cfg.segments_path else None
        if isinstance(raw_segments, Mapping):
            raw_segments = [raw_segments]
        if isinstance(raw_segments, list):
            for item in raw_segments:
                if not isinstance(item, Mapping):
                    continue
                seg_text = _as_text(get_path(item, cfg.segment_text))
                if not seg_text:
                    continue
                speaker = _as_text(
                    item.get("speaker")
                    or item.get("speaker_id")
                    or item.get("speaker_label")
                    or ""
                )
                start = _as_float(get_path(item, cfg.segment_start))
                end = _as_float(get_path(item, cfg.segment_end), start)
                if cfg.time_unit == "ms":
                    start /= 1000.0
                    end /= 1000.0
                raw_words = item.get("words")
                parsed_words: list[TranscriptWord] = []
                if isinstance(raw_words, list):
                    for word in raw_words:
                        if not isinstance(word, Mapping):
                            continue
                        word_text = _as_text(word.get("word") or word.get("text"))
                        if not word_text:
                            continue
                        w_start = _as_float(word.get("start", word.get("start_time")), start)
                        w_end = _as_float(word.get("end", word.get("end_time")), w_start)
                        if cfg.time_unit == "ms":
                            w_start /= 1000.0
                            w_end /= 1000.0
                        parsed_words.append(
                            TranscriptWord(
                                start=round(max(0.0, w_start), 3),
                                end=round(max(w_start, w_end), 3),
                                text=word_text,
                                speaker=_as_text(
                                    word.get("speaker")
                                    or word.get("speaker_id")
                                    or word.get("speaker_label")
                                    or ""
                                ),
                            )
                        )
                words.extend(parsed_words)
                segments.append(
                    TranscriptSegment(
                        start=round(max(0.0, start), 3),
                        end=round(max(start, end), 3),
                        text=seg_text,
                        words=tuple(parsed_words),
                        speaker=speaker,
                    )
                )
        if not text:
            text = "".join(seg.text for seg in segments).strip()
        if text and not segments:
            segments = [TranscriptSegment(0.0, round(max(0.0, duration), 3), text)]
        detected = _as_text(get_path(payload, cfg.language_path)) if cfg.language_path else ""
        raw_n = payload.get("n_speakers") if isinstance(payload, Mapping) else None
        n_speakers = max(0, int(_as_float(raw_n, 0.0)))
        return Transcript(
            text=text,
            segments=tuple(segments),
            language=detected or language,
            model=cfg.name,
            model_version=config_version(cfg),
            provider=cfg.name,
            upstream_model=cfg.model,
            words=tuple(words),
            n_speakers=n_speakers,
        )

    # ---------- {{audio_url}}：临时上传对象存储并取可访问地址 ----------

    async def _upload_audio(self, data: bytes) -> tuple[str, str]:
        base = (self.settings.asr_media_url_base or "").strip().rstrip("/")
        if not base:
            raise RuntimeError(
                "该供应商使用 {{audio_url}} 传入音频，需要先配置服务端 "
                "ASR_MEDIA_URL_BASE（公网可访问的基础地址）"
            )
        from infra import get_storage
        from infra.storage.media_url import browser_media_url

        storage = get_storage()
        key = f"tmp/asr/{uuid.uuid4().hex}.wav"
        await storage.put(key, data, "audio/wav")
        try:
            url = await browser_media_url(key, expires_in=3600, storage=storage)
        except Exception:
            await storage.delete(key)
            raise
        if not url.startswith(("http://", "https://")):
            url = f"{base}{url if url.startswith('/') else '/' + url}"
        return url, key

    async def _delete_audio(self, key: str) -> None:
        from infra import get_storage

        try:
            await get_storage().delete(key)
        except Exception as exc:  # noqa: BLE001 - 临时文件清理失败不影响转写结果
            from core.logging import get_logger

            message = redact_text(f"{type(exc).__name__}: {exc}", 200)
            record_audio_cleanup(False, message)
            get_logger(__name__).warning("临时 ASR 音频清理失败：%s", message)
            return
        record_audio_cleanup(True)
