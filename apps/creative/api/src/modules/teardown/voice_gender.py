"""按基频粗分片段声线（男声 / 女声），辅助多人对白的说话人归属。

ASR 的说话人分离标签（如 S1 / S2）只能区分「不是同一段标签」，不告诉下游哪个标签是男声、
哪个是女声；部分片段还会把男女声并入同一标签。这里对抽出的 16k 单声道 WAV 做轻量基频
估计，按每个时间片段的中位基频给出男声 / 女声提示（只作提示，阈值区间内留空不硬判）。
numpy 不可用时直接返回空结果，调用方按 ASR 原始 speaker 标签退化为「不标声线」。
"""

from __future__ import annotations

import statistics
import wave
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

#: 基频阈值（Hz）：成年男声样本实测中位 123–156，女声通常 200–340，中间留出 160–195 的
#: 不确定区间（实测有低音女声 163Hz 被 170 阈值误判为男声）；阈值外才判定，区间内留空。
MALE_MAX_HZ = 160.0
FEMALE_MIN_HZ = 195.0
#: 片段内至少需要的有效基频帧数，过短不判定。
MIN_VOICED_FRAMES = 3

Frame = tuple[float, float]


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def f0_frames_from_wav(path: Path, *, max_seconds: float = 0.0) -> list[Frame]:
    """逐帧估计基频，返回 (秒, Hz) 列表；读不了或没有 numpy 时返回 []。"""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001 - 可选依赖缺失时退化为无声音提示
        return []
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            total = wav.getnframes()
            if width != 2 or rate <= 0 or total <= 0:
                return []
            raw = wav.readframes(total)
    except (wave.Error, EOFError, OSError):
        return []
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if max_seconds > 0:
        data = data[: int(rate * max_seconds)]
    frame = int(rate * 0.04)
    hop = int(rate * 0.02)
    if frame <= 0 or len(data) < frame:
        return []
    lo = max(1, int(rate / 400))
    hi = max(lo + 1, int(rate / 60))
    frames: list[Frame] = []
    for offset in range(0, len(data) - frame + 1, hop):
        chunk = data[offset : offset + frame]
        chunk = chunk - chunk.mean()
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        if rms < 0.012:
            continue
        corr = np.correlate(chunk, chunk, mode="full")[frame - 1 :]
        if float(corr[0]) <= 0.0:
            continue
        window = corr[lo:hi]
        if window.size == 0:
            continue
        index = int(np.argmax(window))
        if float(window[index]) / float(corr[0]) < 0.3:
            continue
        hz = rate / float(index + lo)
        if 60.0 <= hz <= 400.0:
            frames.append((round(offset / rate, 3), round(hz, 1)))
    return frames


def classify_voice(median_hz: float | None) -> str:
    if median_hz is None:
        return ""
    if median_hz <= MALE_MAX_HZ:
        return "男声"
    if median_hz >= FEMALE_MIN_HZ:
        return "女声"
    return ""


def voice_for_range(frames: Sequence[Frame], start: float, end: float) -> str:
    """按 [start, end] 内的有效基频帧判定声线；样本不足返回空串。"""
    values = [hz for t, hz in frames if start <= t <= end]
    if len(values) < MIN_VOICED_FRAMES:
        return ""
    return classify_voice(round(statistics.median(values), 1))


def _best_overlap_segment(
    start: float, end: float, provider_segments: Sequence[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    best: Mapping[str, Any] | None = None
    best_overlap = 0.0
    for seg in provider_segments:
        s_start = _safe_float(seg.get("start_sec"))
        s_end = max(s_start, _safe_float(seg.get("end_sec"), s_start))
        overlap = min(end, s_end) - max(start, s_start)
        if overlap > best_overlap + 1e-9:
            best_overlap = overlap
            best = seg
    return best


def annotate_segment_speakers(
    segments: list[dict[str, Any]],
    *,
    frames: Sequence[Frame],
    provider_segments: Sequence[Mapping[str, Any]] | None = None,
) -> None:
    """给逐句分段写入 speaker / voice / speaker_label（原地修改）。

    - provider_segments 是 ASR 原始分段：逐句分段按最大时间重叠继承原始 speaker 标签；
    - voice 按该句时间范围的基频中位数判定（男声 / 女声 / 空）；
    - speaker_label 综合两者：同一 speaker 标签只对应一种声线时写成「S1·男声」，
      标签跨声线时只保留声线（避免误导下游把男女声当成同一人），都没有则留空。
    """
    if provider_segments is not None and provider_segments is not segments:
        for seg in segments:
            start = _safe_float(seg.get("start_sec"))
            end = max(start, _safe_float(seg.get("end_sec"), start))
            source = _best_overlap_segment(start, end, provider_segments)
            if source is not None:
                speaker = str(source.get("speaker") or "").strip()
                if speaker:
                    seg["speaker"] = speaker
    for seg in segments:
        start = _safe_float(seg.get("start_sec"))
        end = max(start, _safe_float(seg.get("end_sec"), start))
        voice = voice_for_range(frames, start, end)
        if voice:
            seg["voice"] = voice
        else:
            seg.pop("voice", None)
        speaker = str(seg.get("speaker") or "").strip()
        if speaker:
            seg["speaker"] = speaker
        else:
            seg.pop("speaker", None)
    voices_by_speaker: dict[str, set[str]] = {}
    for seg in segments:
        speaker = str(seg.get("speaker") or "").strip()
        voice = str(seg.get("voice") or "").strip()
        if speaker and voice:
            voices_by_speaker.setdefault(speaker, set()).add(voice)
    # 过短片段（如「哇」「好」）基频帧不够：沿用同一 speaker 标签其他句已确定的唯一声线
    for seg in segments:
        if str(seg.get("voice") or "").strip():
            continue
        speaker = str(seg.get("speaker") or "").strip()
        known = voices_by_speaker.get(speaker, set())
        if speaker and len(known) == 1:
            seg["voice"] = next(iter(known))
    for seg in segments:
        speaker = str(seg.get("speaker") or "").strip()
        voice = str(seg.get("voice") or "").strip()
        if voice:
            consistent = bool(speaker) and voices_by_speaker.get(speaker) == {voice}
            label = f"{speaker}·{voice}" if consistent else voice
        else:
            label = speaker
        if label:
            seg["speaker_label"] = label
        else:
            seg.pop("speaker_label", None)
