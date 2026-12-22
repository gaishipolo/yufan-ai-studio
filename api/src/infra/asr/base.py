"""ASR 端口：转写器只返回文本与句段，不认识业务表。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    start: float
    end: float
    text: str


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


@runtime_checkable
class Transcriber(Protocol):
    def transcribe(self, path: Path, language: str) -> Transcript: ...
