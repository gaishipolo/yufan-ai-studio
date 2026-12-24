"""faster-whisper 本地实现：懒 import、进程内模型单例、线程安全。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from infra.asr.base import Transcript, TranscriptSegment, TranscriptWord

_model_lock = threading.Lock()
_model: Any = None
_model_key: tuple[str, str, str, str, int] | None = None


def reset_model_cache() -> None:
    """测试/配置切换用：清掉进程内模型引用。"""
    global _model, _model_key
    with _model_lock:
        _model = None
        _model_key = None


def _load_model(
    *,
    model: str,
    device: str,
    compute_type: str,
    model_root: str,
    cpu_threads: int,
) -> Any:
    global _model, _model_key
    key = (model, device, compute_type, model_root, cpu_threads)
    with _model_lock:
        if _model is not None and _model_key == key:
            return _model
        from faster_whisper import WhisperModel  # 懒 import：未安装时模块仍可导入

        _model = WhisperModel(
            model,
            device=device,
            compute_type=compute_type,
            download_root=model_root or None,
            cpu_threads=cpu_threads,
        )
        _model_key = key
        return _model


class FasterWhisperTranscriber:
    def __init__(
        self,
        *,
        model: str,
        device: str,
        compute_type: str,
        model_root: str,
        cpu_threads: int,
        beam_size: int,
        vad_filter: bool,
        model_version: str,
    ) -> None:
        self.model = model
        self.device = device
        self.compute_type = compute_type
        self.model_root = model_root
        self.cpu_threads = cpu_threads
        self.beam_size = beam_size
        self.vad_filter = vad_filter
        self.model_version = model_version

    def transcribe(self, path: Path, language: str) -> Transcript:
        model = _load_model(
            model=self.model,
            device=self.device,
            compute_type=self.compute_type,
            model_root=self.model_root,
            cpu_threads=self.cpu_threads,
        )
        # 空字符串 = 自动识别语言（faster-whisper 约定 language=None）
        language_arg: str | None = language if (language or "").strip() else None
        segments_iter, info = model.transcribe(
            str(path),
            language=language_arg,
            beam_size=self.beam_size,
            vad_filter=self.vad_filter,
            condition_on_previous_text=False,
            word_timestamps=True,
        )
        segments: list[TranscriptSegment] = []
        all_words: list[TranscriptWord] = []
        for segment in segments_iter:
            seg_text = str(segment.text).strip()
            if not seg_text:
                continue
            seg_words: list[TranscriptWord] = []
            for word in getattr(segment, "words", None) or []:
                word_text = str(getattr(word, "word", "") or "").strip()
                if not word_text:
                    continue
                try:
                    start = float(word.start)
                    end = float(word.end)
                except (TypeError, ValueError):
                    continue
                if end < start:
                    end = start
                item = TranscriptWord(start=round(start, 3), end=round(end, 3), text=word_text)
                seg_words.append(item)
                all_words.append(item)
            segments.append(
                TranscriptSegment(
                    start=float(segment.start),
                    end=float(segment.end),
                    text=seg_text,
                    words=tuple(seg_words),
                )
            )
        text = "".join(segment.text for segment in segments).strip()
        return Transcript(
            text=text,
            segments=tuple(segments),
            language=str(getattr(info, "language", "") or language),
            model="faster-whisper",
            model_version=self.model_version,
            provider="local",
            upstream_model=self.model,
            words=tuple(all_words),
        )
