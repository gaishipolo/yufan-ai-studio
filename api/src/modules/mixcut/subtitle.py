"""字幕文本校验与转换（ADR-0006）。

- SRT：至少一条 `HH:MM:SS,mmm --> HH:MM:SS,mmm` 时间轴；
- 纯文本：一行一条，渲染时按**倍速后的成片总时长**均分转成 SRT
  （保存时不固化时间轴，因为总时长要等选材/倍速确定）；
- 输出统一 UTF-8、LF 换行。
"""

from __future__ import annotations

import re
from pathlib import Path

__all__ = ["is_valid_srt", "text_to_srt", "write_srt"]

_TIMELINE = re.compile(
    r"\d{2}:\d{2}:\d{2},\d{3}\s*-->\s*\d{2}:\d{2}:\d{2},\d{3}"
)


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