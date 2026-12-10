"""ASR 入口：provider 状态与转写器构造。

`ASR_PROVIDER=off`、依赖未安装或模型路径明确不存在时返回不可用；调用方
（prepare）必须报 503，不静默降级成空文本。
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path

from core.config import get_settings
from infra.asr.base import Transcriber, Transcript, TranscriptSegment
from infra.asr.faster_whisper import FasterWhisperTranscriber

__all__ = [
    "ASR_MODEL_NAME",
    "AsrStatus",
    "AsrUnavailable",
    "Transcript",
    "TranscriptSegment",
    "Transcriber",
    "get_status",
    "get_transcriber",
]

#: 缓存键里的实现名；模型/精度等放在 model_version。
ASR_MODEL_NAME = "faster-whisper"


class AsrUnavailable(RuntimeError):
    """provider 被关闭或本地依赖/模型不可用。"""


@dataclass(frozen=True, slots=True)
class AsrStatus:
    provider: str
    available: bool
    reason: str
    model: str
    model_version: str
    language: str


def _model_path_missing(model: str) -> bool:
    """模型名（small）允许下载缓存；显式路径不存在则当场判不可用。"""
    if not model:
        return True
    path = Path(model)
    looks_like_path = path.is_absolute() or "/" in model or "\\" in model
    return looks_like_path and not path.exists()


def get_status() -> AsrStatus:
    settings = get_settings()
    provider = settings.asr_provider.strip().lower()
    version = settings.asr_model_version
    base = dict(
        provider=provider,
        model=ASR_MODEL_NAME,
        model_version=version,
        language=settings.asr_language,
    )
    if provider == "off":
        return AsrStatus(
            **base, available=False, reason="口播转写已关闭（ASR_PROVIDER=off）"
        )
    if provider != "local":
        return AsrStatus(
            **base,
            available=False,
            reason=f"口播转写 provider={provider!r} 暂不支持，请使用 local 或 off",
        )
    missing = [
        name
        for name in ("faster_whisper", "av", "opencc")
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        return AsrStatus(
            **base,
            available=False,
            reason=(
                "未安装 faster-whisper/av/opencc，请安装可选依赖 api[asr]："
                + ", ".join(missing)
            ),
        )
    if _model_path_missing(settings.asr_model):
        return AsrStatus(
            **base,
            available=False,
            reason=f"ASR_MODEL 路径不存在：{settings.asr_model}",
        )
    return AsrStatus(**base, available=True, reason="")


def get_transcriber() -> Transcriber:
    status = get_status()
    if not status.available:
        raise AsrUnavailable(status.reason)
    settings = get_settings()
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