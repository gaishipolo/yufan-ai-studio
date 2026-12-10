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


@runtime_checkable
class Transcriber(Protocol):
    def transcribe(self, path: Path, language: str) -> Transcript: ...