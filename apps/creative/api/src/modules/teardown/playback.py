"""拆解上传源的可播放性判定与浏览器可播放副本转码。

口径来自 getref makePlayable：H.264 8-bit 且长边 ≤1920 的源可直接播放/视频 copy；
否则缩到 720 宽重新编码（先 h264_nvenc，失败退 libx264），音频非 AAC 转 AAC，
输出带 faststart，供详情页 <video> 直接播放。原始上传文件始终保留。
"""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

import imageio_ffmpeg

if TYPE_CHECKING:
    from modules.teardown.pipeline import VideoMeta

#: 传进队列/ModuleSpec.jobs 的任务名
TRANSCODE_JOB_NAME = "teardown.transcode"
#: 浏览器可直接解码的 H.264 像素格式（8-bit 4:2:0）
BROWSER_FRIENDLY_PIX_FMTS = frozenset({"yuv420p", "yuvj420p"})
MAX_BROWSER_LONG_EDGE = 1920
TRANSCODE_LONG_EDGE = 720
TRANSCODE_TIMEOUT_SEC = 900.0


def is_browser_playable(meta: VideoMeta) -> bool:
    """H.264 8-bit + 长边 ≤1920 + 音频 AAC 或无音轨：可直接播放原片。"""
    if meta.vcodec != "h264" or meta.pix_fmt not in BROWSER_FRIENDLY_PIX_FMTS:
        return False
    if max(meta.width, meta.height) > MAX_BROWSER_LONG_EDGE:
        return False
    return (not meta.has_audio) or meta.acodec == "aac"


def _run_ffmpeg(args: list[str], timeout: float) -> bool:
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def transcode_for_browser(
    source: Path,
    destination: Path,
    meta: VideoMeta | None = None,
    *,
    timeout: float = TRANSCODE_TIMEOUT_SEC,
    nvenc_first: bool = True,
) -> bool:
    """生成浏览器可播放副本；成功返回 True。失败不抛错，由调用方回退原片。"""
    if meta is None:
        from modules.teardown.pipeline import probe_video

        meta = probe_video(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.stem}.{uuid.uuid4().hex}.tmp.mp4")
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    copy_video = (
        meta.vcodec == "h264"
        and meta.pix_fmt in BROWSER_FRIENDLY_PIX_FMTS
        and max(meta.width, meta.height) <= MAX_BROWSER_LONG_EDGE
    )
    if not meta.has_audio:
        audio_args: list[str] = ["-an"]
    elif meta.acodec == "aac":
        audio_args = ["-c:a", "copy"]
    else:
        audio_args = ["-c:a", "aac", "-b:a", "128k"]
    base = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    tail = [*audio_args, "-movflags", "+faststart", str(temporary)]

    def done() -> bool:
        if temporary.is_file() and temporary.stat().st_size > 0:
            temporary.replace(destination)
            return True
        temporary.unlink(missing_ok=True)
        return False

    if copy_video:
        if _run_ffmpeg([*base, "-c:v", "copy", *tail], timeout):
            return done()
        temporary.unlink(missing_ok=True)

    scale = f"scale=w='min({TRANSCODE_LONG_EDGE},iw)':h=-2"
    encoder_candidates: list[list[str]] = []
    if nvenc_first:
        encoder_candidates.append(["h264_nvenc", "-preset", "p4", "-cq", "26"])
    encoder_candidates.append(["libx264", "-preset", "veryfast", "-crf", "24"])
    for encoder_args in encoder_candidates:
        command = [
            *base,
            "-vf",
            scale,
            "-c:v",
            *encoder_args,
            "-pix_fmt",
            "yuv420p",
            *tail,
        ]
        if _run_ffmpeg(command, timeout):
            return done()
        temporary.unlink(missing_ok=True)
    return False
