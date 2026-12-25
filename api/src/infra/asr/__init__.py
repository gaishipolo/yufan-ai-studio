"""ASR 入口：供应商降级链、状态与转写器构造。

顺序由 `ASR_PROVIDER_CHAIN` 决定（可混排云端供应商与内置的 `local`）；
未配置该键时沿用历史 `ASR_PROVIDER`（`off` 关闭、`local` 只走本地）。
调用方拿到的是统一的 `Transcriber`：第一个供应商失败（异常/超时/不可用）
自动切下一个，全部失败才抛 `AsrUnavailable`，不静默产出空文本。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from core.config import Settings, get_settings
from core.logging import get_logger
from core.redact import redact_text
from infra.asr.base import (
    AsrRetryableError,
    AsrStatus,
    AsrUnavailable,
    Transcriber,
    Transcript,
    TranscriptSegment,
    TranscriptWord,
    audio_cleanup_stats,
    record_audio_cleanup,
)
from infra.asr.faster_whisper import FasterWhisperTranscriber
from infra.asr.http_provider import HttpAsrTranscriber
from infra.asr.registry import (
    ASR_MODEL_NAME,
    LOCAL_PROVIDER,
    local_provider_status,
    provider_status,
    read_provider,
    resolve_chain,
    runtime_asr_status,
)
from infra.runtime_settings.resolve import get_resolver

__all__ = [
    "ASR_MODEL_NAME",
    "AsrRetryableError",
    "AsrStatus",
    "AsrUnavailable",
    "ChainTranscriber",
    "Transcript",
    "TranscriptSegment",
    "TranscriptWord",
    "Transcriber",
    "audio_cleanup_stats",
    "record_audio_cleanup",
    "get_local_transcriber",
    "get_status",
    "get_transcriber",
    "recent_fallbacks",
]

logger = get_logger(__name__)

_FALLBACK_LIMIT = 20
_FALLBACKS: deque[dict[str, str]] = deque(maxlen=_FALLBACK_LIMIT)
_FALLBACK_LOCK = threading.Lock()


def _record_fallback(provider: str, error: str) -> None:
    event = {
        "at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "provider": provider,
        "error": redact_text(error, 300),
    }
    with _FALLBACK_LOCK:
        _FALLBACKS.append(event)


def recent_fallbacks() -> list[dict[str, str]]:
    """最近一次转写链路里的降级事件（进程内最近 20 条，供配置页展示）。"""
    with _FALLBACK_LOCK:
        return [dict(item) for item in _FALLBACKS]


def get_status() -> AsrStatus:
    return runtime_asr_status()


def _build_local(settings: Settings) -> Transcriber:
    status = local_provider_status(settings)
    if not status.available:
        raise AsrUnavailable(status.reason)
    return FasterWhisperTranscriber(
        model=settings.asr_model,
        device=settings.asr_device,
        compute_type=settings.asr_compute_type,
        model_root=settings.asr_model_root,
        cpu_threads=settings.asr_cpu_threads,
        beam_size=settings.asr_beam_size,
        vad_filter=settings.asr_vad_filter,
        model_version=settings.asr_model_version,
    )


def get_local_transcriber() -> Transcriber:
    """本地 faster-whisper 转写器（拆解里用于「主供应商无词级时间」时补词级时间证据）。

    不可用时抛 AsrUnavailable（模型目录缺失等），由调用方决定是否降级。
    """
    return _build_local(get_settings())


def _call_with_retry(name: str, transcriber: Transcriber, path: Path, language: str) -> Transcript:
    """云端供应商遇到限流 / 临时错误 / 超时按 +5s 递增退避重试；本地不重试。"""
    if name == LOCAL_PROVIDER:
        return transcriber.transcribe(path, language)
    settings = get_settings()
    attempts = max(1, int(settings.asr_retry_attempts or 1))
    backoff = max(0.0, float(settings.asr_retry_backoff_sec or 0.0))
    for attempt in range(1, attempts + 1):
        try:
            return transcriber.transcribe(path, language)
        except Exception as exc:  # noqa: BLE001 - 区分可重试与不可重试
            retryable = isinstance(exc, (AsrRetryableError, TimeoutError, ConnectionError))
            if not retryable or attempt >= attempts:
                raise
            delay = backoff * attempt
            logger.warning(
                "语音转写供应商 %s 第 %d 次失败（%s），%s 秒后重试",
                name,
                attempt,
                redact_text(str(exc) or type(exc).__name__, 160),
                f"{delay:g}",
            )
            if delay > 0:
                time.sleep(delay)
    raise AsrUnavailable("语音转写重试未返回结果")


def _provider_transcriber(name: str, values: Mapping[str, str], settings: Settings) -> Transcriber:
    if name == LOCAL_PROVIDER:
        return _build_local(settings)
    cfg, api_key = read_provider(name, values)
    return HttpAsrTranscriber(cfg, api_key, settings)


class ChainTranscriber:
    """按降级链依次尝试；每个供应商失败自动切下一个。"""

    def transcribe(self, path: Path, language: str) -> Transcript:
        settings = get_settings()
        values = get_resolver().values()
        chain, chain_error = resolve_chain(values, settings)
        if chain_error:
            raise AsrUnavailable(chain_error)
        if not chain:
            raise AsrUnavailable(runtime_asr_status().reason or "语音转写未配置")
        errors: list[str] = []
        for name in chain:
            status = provider_status(name, values, settings)
            if not status.available:
                message = status.reason or "不可用"
                errors.append(f"{name}: {message}")
                _record_fallback(name, message)
                continue
            try:
                transcriber = _provider_transcriber(name, values, settings)
                transcript = _call_with_retry(name, transcriber, path, language)
                if errors:
                    transcript = replace(transcript, degraded=True)
                return transcript
            except Exception as exc:  # noqa: BLE001 - 失败就降级到下一个供应商
                message = redact_text(str(exc) or type(exc).__name__, 300)
                errors.append(f"{name}: {message}")
                _record_fallback(name, message)
                logger.warning("语音转写供应商 %s 失败，按降级链尝试下一个：%s", name, message)
        raise AsrUnavailable("语音转写全部供应商失败：" + "；".join(errors))


def get_transcriber() -> Transcriber:
    status = get_status()
    if not status.available:
        raise AsrUnavailable(status.reason)
    return ChainTranscriber()
