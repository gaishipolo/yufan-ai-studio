"""ASR 端口：转写器只返回文本与句段，不认识业务表。"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class TranscriptWord:
    """词级 / 字级时间戳（供每镜台词按字归属）。"""

    start: float
    end: float
    text: str
    #: 供应商返回的说话人标签（如 S1 / S2）；不返回为空
    speaker: str = ""


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    start: float
    end: float
    text: str
    words: tuple[TranscriptWord, ...] = ()
    #: 供应商的说话人分离标签（如 S1 / S2）；不支持或未返回为空
    speaker: str = ""


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    segments: tuple[TranscriptSegment, ...]
    language: str
    model: str
    model_version: str
    #: 实际完成转写的供应商（local / 云端供应商名）与上游模型名，供展示与排查。
    provider: str = ""
    upstream_model: str = ""
    #: 是否经历过降级（主供应商失败/不可用后切到后续供应商）。
    degraded: bool = False
    #: 词级 / 字级时间戳（全局时间轴，秒）。
    words: tuple[TranscriptWord, ...] = ()
    #: 供应商识别出的说话人数（0 = 未返回 / 未知）。
    n_speakers: int = 0


@dataclass(frozen=True, slots=True)
class AsrStatus:
    """当前语音转写的生效状态（降级链里第一个可用的供应商）。"""

    provider: str
    available: bool
    reason: str
    model: str
    model_version: str
    language: str
    #: 生效的供应商顺序；空元组表示没配置（或显式关闭）。
    chain: tuple[str, ...] = ()


class AsrUnavailable(RuntimeError):
    """provider 被关闭、不可用，或降级链全部失败。"""


class AsrRetryableError(RuntimeError):
    """限流 / 临时错误 / 超时：调用方可以按退避重试。"""


@runtime_checkable
class Transcriber(Protocol):
    def transcribe(self, path: Path, language: str) -> Transcript: ...


_CLEANUP_LOCK = threading.Lock()
_CLEANUP_STATS: dict[str, int | str] = {"ok": 0, "failed": 0, "last_error": ""}


def record_audio_cleanup(ok: bool, error: str = "") -> None:
    """临时音频清理记账（成功 / 失败次数与最后一次失败原因）。"""
    with _CLEANUP_LOCK:
        key = "ok" if ok else "failed"
        _CLEANUP_STATS[key] = int(_CLEANUP_STATS.get(key, 0)) + 1
        if not ok:
            _CLEANUP_STATS["last_error"] = str(error or "")[:200]


def audio_cleanup_stats() -> dict[str, int | str]:
    with _CLEANUP_LOCK:
        return dict(_CLEANUP_STATS)
