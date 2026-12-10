"""把视频里的音轨抽成 16k 单声道 PCM WAV。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import imageio_ffmpeg


def extract_audio(
    source: Path, target: Path, *, timeout: float = 60.0
) -> None:
    """ffmpeg 抽音频；失败抛 RuntimeError，不静默产出半截文件。"""
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(target),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("音频抽取超时") from exc
    if result.returncode != 0 or not target.is_file():
        tail = (result.stderr or "").strip().splitlines()[-1:] or ["音频抽取失败"]
        raise RuntimeError(tail[0][:300])