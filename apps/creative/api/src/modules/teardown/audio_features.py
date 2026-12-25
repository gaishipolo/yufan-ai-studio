"""音频特征（拆细 Phase 2.5）：ffmpeg 轻量提取客观音频信号，不臆测 BGM / 情绪。

全片（evidence.audio）：
- meanVolumeDb / maxVolumeDb：ffmpeg volumedetect 的平均 / 峰值音量（dB）；
- silences：ffmpeg silencedetect（阈值 -35dB、最短 0.4s）得到的静音区间（裁剪到 [0, 时长]）；
- silenceCount / silenceSec / silenceRatio；continuousAudio = 静音占比 ≤ 5%
  （可能是背景音乐，也可能是连续人声，不直接声称识别到 BGM）；
- analyzed：是否真的跑过 ffmpeg（无音轨 / 失败为 False，不臆造）。
逐镜头（evidence.shots[i].audio）：与镜头区间重叠的静音时长 / 占比 / 有声时长 / hasSound。

解析与统计是纯函数（单测不依赖 ffmpeg）；extract_audio_features 才真正跑 ffmpeg（每条约 0.06s）。
"""

from __future__ import annotations

import asyncio
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import imageio_ffmpeg

from core.logging import get_logger

logger = get_logger(__name__)

SILENCE_THRESHOLD_DB = -35.0
SILENCE_MIN_SEC = 0.4
CONTINUOUS_AUDIO_MAX_SILENCE_RATIO = 0.05
MAX_SILENCE_ROWS = 60
FFMPEG_TIMEOUT_SEC = 60.0

_MEAN_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_MAX_RE = re.compile(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(
    r"silence_end:\s*(-?\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(-?\d+(?:\.\d+)?)"
)


def parse_volumedetect(text: str) -> tuple[float | None, float | None]:
    mean_m = _MEAN_RE.search(text or "")
    max_m = _MAX_RE.search(text or "")
    mean = round(float(mean_m.group(1)), 2) if mean_m else None
    peak = round(float(max_m.group(1)), 2) if max_m else None
    return mean, peak


def parse_silencedetect(text: str, *, duration_sec: float) -> list[dict[str, float]]:
    """解析 silencedetect 输出为按时间排序、裁剪到 [0, duration] 的静音区间。

    末段只有 silence_start 没有 silence_end（视频在静音里结束）时按 duration 补齐。
    """
    duration = max(0.0, float(duration_sec or 0.0))
    silences: list[dict[str, float]] = []
    open_start: float | None = None

    def add(start: float, end: float) -> None:
        s = max(0.0, min(start, end))
        e = max(start, end)
        if duration > 0:
            e = min(duration, e)
        if e - s > 0.01:
            silences.append(
                {
                    "startSec": round(s, 2),
                    "endSec": round(e, 2),
                    "durationSec": round(e - s, 2),
                }
            )

    for raw_line in (text or "").splitlines():
        start_m = _SILENCE_START_RE.search(raw_line)
        end_m = _SILENCE_END_RE.search(raw_line)
        if start_m and end_m:
            add(float(start_m.group(1)), float(end_m.group(1)))
            open_start = None
            continue
        if start_m:
            open_start = float(start_m.group(1))
            continue
        if end_m:
            end = float(end_m.group(1))
            start = open_start if open_start is not None else end - float(end_m.group(2))
            add(start, end)
            open_start = None
    if open_start is not None:
        add(open_start, duration if duration > 0 else open_start)
    silences.sort(key=lambda item: item["startSec"])
    return silences


def build_audio_features(
    *,
    has_audio: bool,
    duration_sec: float,
    mean_volume_db: float | None = None,
    max_volume_db: float | None = None,
    silences: Sequence[Mapping[str, Any]] | None = None,
    analyzed: bool = True,
) -> dict[str, Any]:
    duration = round(max(0.0, float(duration_sec or 0.0)), 2)
    items: list[dict[str, float]] = []
    for raw in silences or []:
        if not isinstance(raw, Mapping):
            continue
        try:
            start = round(float(raw.get("startSec") or 0.0), 2)
            end = round(float(raw.get("endSec") or 0.0), 2)
        except (TypeError, ValueError):
            continue
        if end - start > 0.01:
            items.append({"startSec": start, "endSec": end, "durationSec": round(end - start, 2)})
    items.sort(key=lambda item: item["startSec"])
    total_silence = round(sum(item["durationSec"] for item in items), 2)
    ratio = round(min(1.0, total_silence / duration), 4) if duration > 0 else 0.0
    ok = bool(has_audio) and bool(analyzed)
    return {
        "hasAudio": bool(has_audio),
        "analyzed": ok,
        "durationSec": duration,
        "meanVolumeDb": mean_volume_db if ok else None,
        "maxVolumeDb": max_volume_db if ok else None,
        "silenceThresholdDb": SILENCE_THRESHOLD_DB,
        "silenceMinSec": SILENCE_MIN_SEC,
        "silenceCount": len(items),
        "silenceSec": total_silence if ok else 0.0,
        "silenceRatio": ratio if ok else 0.0,
        "continuousAudio": ok and duration > 0 and ratio <= CONTINUOUS_AUDIO_MAX_SILENCE_RATIO,
        "silences": items[:MAX_SILENCE_ROWS] if ok else [],
    }


def shot_silence_stats(
    start_sec: float, end_sec: float, silences: Sequence[Mapping[str, Any]] | None
) -> dict[str, Any]:
    """逐镜头音频摘要：与镜头区间重叠的静音时长 / 占比 / 有声时长。"""
    start = float(start_sec or 0.0)
    end = float(end_sec if end_sec is not None else start)
    duration = round(max(0.0, end - start), 2)
    silence_sec = 0.0
    for raw in silences or []:
        if not isinstance(raw, Mapping):
            continue
        try:
            s = float(raw.get("startSec") or 0.0)
            e = float(raw.get("endSec") or 0.0)
        except (TypeError, ValueError):
            continue
        overlap = min(end, e) - max(start, s)
        if overlap > 0:
            silence_sec += overlap
    silence_sec = round(min(duration, silence_sec), 2)
    sound_sec = round(max(0.0, duration - silence_sec), 2)
    return {
        "silenceSec": silence_sec,
        "silenceRatio": round(silence_sec / duration, 4) if duration > 0 else 0.0,
        "soundSec": sound_sec,
        "hasSound": sound_sec > 0.2,
    }


def audio_summary_text(audio: Mapping[str, Any] | None) -> str:
    """给综合提示词的一段客观音频信号描述（不臆测 BGM）。"""
    if not isinstance(audio, Mapping) or not audio.get("hasAudio"):
        return "无音轨"
    if not audio.get("analyzed"):
        return "有音轨（音量/静音检测未完成）"
    mean_db = audio.get("meanVolumeDb")
    max_db = audio.get("maxVolumeDb")
    silence_sec = float(audio.get("silenceSec") or 0.0)
    ratio = float(audio.get("silenceRatio") or 0.0)
    count = int(audio.get("silenceCount") or 0)
    parts = [
        f"平均音量 {float(mean_db):.1f}dB" if isinstance(mean_db, (int, float)) else "平均音量未知",
        f"峰值 {float(max_db):.1f}dB" if isinstance(max_db, (int, float)) else "峰值未知",
        f"静音段 {count} 处共 {silence_sec:.1f}s（占比 {ratio * 100:.0f}%）",
    ]
    if audio.get("continuousAudio"):
        parts.append("全程基本连续有声（可能是背景音乐或连续人声，需结合口播判断）")
    return "；".join(parts)


def _run_ffmpeg(args: list[str]) -> str:
    result = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), *args],
        capture_output=True,
        text=True,
        timeout=FFMPEG_TIMEOUT_SEC,
    )
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-1:] or ["ffmpeg 音频检测失败"]
        raise RuntimeError(tail[0][:200])
    return f"{result.stdout or ''}\n{result.stderr or ''}"


async def extract_audio_features(
    video_path: Path, *, has_audio: bool, duration_sec: float
) -> dict[str, Any]:
    """跑 ffmpeg 提取音量统计与静音段；失败 / 无音轨时 analyzed=False，不阻断拆解。"""
    if not has_audio:
        return build_audio_features(has_audio=False, duration_sec=duration_sec, analyzed=False)
    try:
        vol_text = await asyncio.to_thread(
            _run_ffmpeg,
            [
                "-hide_banner",
                "-nostdin",
                "-i",
                str(video_path),
                "-vn",
                "-af",
                "volumedetect",
                "-f",
                "null",
                "-",
            ],
        )
        mean_db, max_db = parse_volumedetect(vol_text)
        sil_text = await asyncio.to_thread(
            _run_ffmpeg,
            [
                "-hide_banner",
                "-nostdin",
                "-i",
                str(video_path),
                "-vn",
                "-af",
                f"silencedetect=noise={SILENCE_THRESHOLD_DB:g}dB:d={SILENCE_MIN_SEC:g}",
                "-f",
                "null",
                "-",
            ],
        )
        silences = parse_silencedetect(sil_text, duration_sec=duration_sec)
        return build_audio_features(
            has_audio=True,
            duration_sec=duration_sec,
            mean_volume_db=mean_db,
            max_volume_db=max_db,
            silences=silences,
            analyzed=True,
        )
    except Exception as exc:  # noqa: BLE001 - 音频特征失败不影响拆解
        logger.warning("音频特征提取失败: %s", str(exc)[:200])
        return build_audio_features(has_audio=True, duration_sec=duration_sec, analyzed=False)


__all__ = [
    "CONTINUOUS_AUDIO_MAX_SILENCE_RATIO",
    "SILENCE_MIN_SEC",
    "SILENCE_THRESHOLD_DB",
    "audio_summary_text",
    "build_audio_features",
    "extract_audio_features",
    "parse_silencedetect",
    "parse_volumedetect",
    "shot_silence_stats",
]
