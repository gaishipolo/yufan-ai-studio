"""字幕文本校验与转换（ADR-0006）与自动字幕时间轴生成（ADR-0016）。

- SRT：至少一条 `HH:MM:SS,mmm --> HH:MM:SS,mmm` 时间轴；
- 纯文本：一行一条，渲染时按**倍速后的成片总时长**均分转成 SRT
  （保存时不固化时间轴，因为总时长要等选材/倍速确定）；
- 自动字幕：按段把素材转写的时间段映射到成片时间轴，按标点/字数切行并
  比例分摊时间（纯函数，便于单测）；
- 输出统一 UTF-8、LF 换行。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infra.asr import Transcript

__all__ = [
    "AUTO_CUE_MAX_CHARS",
    "AUTO_CUE_MIN_OVERLAP_SEC",
    "AutoSubtitleSegment",
    "SubtitleCue",
    "auto_subtitle_cues",
    "cues_from_records",
    "cues_to_records",
    "cues_to_srt",
    "is_valid_srt",
    "split_cue_text",
    "text_to_srt",
    "write_srt",
]

_TIMELINE = re.compile(
    r"\d{2}:\d{2}:\d{2},\d{3}\s*-->\s*\d{2}:\d{2}:\d{2},\d{3}"
)

#: 自动字幕一条 cue 的最大字符数（超过按字符硬切；固定样式下 18 字约两行）。
AUTO_CUE_MAX_CHARS = 18
#: 源窗口交集 / 成片输出下短于这个时长（秒）的转写片段丢弃。
AUTO_CUE_MIN_OVERLAP_SEC = 0.2

#: 切行标点（保留标点；切点后的标点归前一片，连续标点并入前一片）。
_CUE_PUNCTUATION = "。！？!?；;，,、…\n"


@dataclass(frozen=True, slots=True)
class AutoSubtitleSegment:
    """自动字幕用的一段：来自 worker 实际渲染参数 `RenderSegment`。"""

    asset_id: str
    start: float  # RenderSegment.start（源入点）
    source_duration: float  # RenderSegment.source_duration（源长度）
    duration: float  # RenderSegment.duration（输出时长）
    speed: float  # RenderSegment.speed
    volume: float  # RenderSegment.volume
    has_audio: bool
    is_image: bool = False


@dataclass(frozen=True, slots=True)
class SubtitleCue:
    start: float
    end: float
    text: str


def is_valid_srt(text: str) -> bool:
    """至少一条时间轴；空文本/纯文本不算合法 SRT。"""
    return bool(_TIMELINE.search(text or ""))


def _timestamp(seconds: float) -> str:
    clamped = max(0.0, seconds)
    millis = int(round(clamped * 1000))
    hours, rem = divmod(millis, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def text_to_srt(text: str, total_duration: float) -> str:
    """一行一条，按总时长均分（最后一条收在 total 上）。"""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        raise ValueError("字幕文本为空")
    total = max(0.1, float(total_duration))
    step = total / len(lines)
    blocks: list[str] = []
    for index, line in enumerate(lines):
        start = index * step
        end = total if index == len(lines) - 1 else (index + 1) * step
        blocks.append(
            f"{index + 1}\n{_timestamp(start)} --> {_timestamp(end)}\n{line}\n"
        )
    return "\n".join(blocks)


def write_srt(path: Path, content: str) -> None:
    """UTF-8 写出；统一 LF，避免 CRLF 在部分 libass 版本里解析异常。"""
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    path.write_text(normalized, encoding="utf-8", newline="\n")


def split_cue_text(text: str, *, max_chars: int = AUTO_CUE_MAX_CHARS) -> list[str]:
    """按标点切行并保留标点；超过 `max_chars` 的片按字符硬切。

    切点后的标点归前一片，连续标点并入前一片；每片 `strip()` 后丢弃空片。
    """
    pieces: list[str] = []
    buffer = ""
    chars = list(text)
    for index, char in enumerate(chars):
        buffer += char
        if char in _CUE_PUNCTUATION:
            next_char = chars[index + 1] if index + 1 < len(chars) else ""
            if not next_char or next_char not in _CUE_PUNCTUATION:
                piece = buffer.strip()
                if piece:
                    pieces.append(piece)
                buffer = ""
    tail = buffer.strip()
    if tail:
        pieces.append(tail)

    result: list[str] = []
    for piece in pieces:
        if len(piece) <= max_chars:
            result.append(piece)
            continue
        result.extend(
            piece[offset : offset + max_chars]
            for offset in range(0, len(piece), max_chars)
        )
    return result


def auto_subtitle_cues(
    segments: Sequence[AutoSubtitleSegment],
    transcripts: Mapping[str, Transcript],
) -> tuple[SubtitleCue, ...]:
    """把各段转写映射到成片时间轴，切成 cue 并消除重叠。

    - 段顺序即成片顺序，段偏移按 `duration` 累加；
    - 图片 / 无音轨 / 静音段（volume<=0）跳过（偏移仍累加）；
    - 源窗口 `[start, start + source_duration]` 与转写 segment 取交集，
      交集不足 `AUTO_CUE_MIN_OVERLAP_SEC` 丢弃；成片时间
      `out = offset + (t - start) / max(speed, 0.5)`，夹到段输出区间；
    - 按标点/字数切行后按字符数比例分摊时间；
    - 汇总后按 `(start, 生成顺序)` 稳定排序；前一条 end 夹到后一条 start，
      夹后 `end <= start` 的丢弃；`end` 再夹到 `[0, sum(duration)]`。
    """
    total_duration = sum(max(0.0, float(segment.duration)) for segment in segments)
    raw: list[SubtitleCue] = []
    offset = 0.0
    for segment in segments:
        seg_duration = max(0.0, float(segment.duration))
        if segment.is_image or not segment.has_audio or segment.volume <= 0:
            offset += seg_duration
            continue
        transcript = transcripts.get(segment.asset_id)
        if transcript is None or not transcript.segments:
            offset += seg_duration
            continue
        s0 = float(segment.start)
        s1 = s0 + max(0.0, float(segment.source_duration))
        speed = max(float(segment.speed), 0.5)
        seg_start = offset
        seg_end = offset + seg_duration
        for tseg in transcript.segments:
            a2 = max(float(tseg.start), s0)
            b2 = min(float(tseg.end), s1)
            if b2 - a2 < AUTO_CUE_MIN_OVERLAP_SEC:
                continue
            out_start = seg_start + (a2 - s0) / speed
            out_end = seg_start + (b2 - s0) / speed
            out_start = min(max(out_start, seg_start), seg_end)
            out_end = min(max(out_end, seg_start), seg_end)
            if out_end - out_start < AUTO_CUE_MIN_OVERLAP_SEC:
                continue
            text = " ".join(str(tseg.text).split())
            if not text:
                continue
            pieces = split_cue_text(text)
            total_chars = sum(len(piece) for piece in pieces)
            if total_chars <= 0:
                continue
            span = out_end - out_start
            cursor = 0
            for piece_index, piece in enumerate(pieces):
                start_at = out_start + span * cursor / total_chars
                cursor += len(piece)
                end_at = (
                    out_end
                    if piece_index == len(pieces) - 1
                    else out_start + span * cursor / total_chars
                )
                raw.append(SubtitleCue(start=start_at, end=end_at, text=piece))
        offset += seg_duration

    result: list[SubtitleCue] = []
    for cue in sorted(raw, key=lambda item: item.start):
        start = min(max(cue.start, 0.0), total_duration)
        end = min(max(cue.end, 0.0), total_duration)
        while result and result[-1].end > start:
            previous = result[-1]
            clamped_end = min(previous.end, start)
            if clamped_end <= previous.start:
                result.pop()
                continue
            result[-1] = SubtitleCue(
                start=previous.start, end=clamped_end, text=previous.text
            )
            break
        if end <= start:
            continue
        result.append(SubtitleCue(start=start, end=end, text=cue.text))
    return tuple(result)


def cues_to_srt(cues: Sequence[SubtitleCue]) -> str:
    """cue 列表 → SRT 文本（格式与 `text_to_srt` 一致；空列表返回空串）。"""
    blocks = [
        f"{index}\n{_timestamp(cue.start)} --> {_timestamp(cue.end)}\n{cue.text}\n"
        for index, cue in enumerate(cues, start=1)
    ]
    return "\n".join(blocks)


def cues_to_records(cues: Sequence[SubtitleCue]) -> list[dict[str, object]]:
    """cue 列表 → 可落库 JSON 记录（时间保留 3 位小数，文本原样）。"""
    return [
        {
            "start": round(float(cue.start), 3),
            "end": round(float(cue.end), 3),
            "text": cue.text,
        }
        for cue in cues
    ]


def cues_from_records(
    records: Sequence[Mapping[str, object]] | None,
) -> tuple[SubtitleCue, ...]:
    """JSON 记录 → cue 元组；None/[] → ()；非法记录跳过（防御旧/脏 JSON）。"""
    if not records:
        return ()
    result: list[SubtitleCue] = []
    for record in records:
        if not isinstance(record, Mapping):
            continue
        text = record.get("text", "")
        if not isinstance(text, str):
            continue
        start_value: Any = record.get("start")
        end_value: Any = record.get("end")
        try:
            start = float(start_value)
            end = float(end_value)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(start) and math.isfinite(end)) or end <= start:
            continue
        result.append(SubtitleCue(start=start, end=end, text=text))
    return tuple(result)