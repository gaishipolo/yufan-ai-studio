"""逐镜头片段裁剪：单个镜头，或连续多个镜头裁成一个 mp4。

合并「连续两个以上镜头」等价于裁 [首镜头 start_sec, 末镜头 end_sec]——镜头在时间轴
上首尾相接，中间不断开，所以不需要多段拼接，也不引入转场。

只服务「下载」；页面上的悬停预览直接用主播放器地址按镜头时间区间播放，
不经过这里，避免每悬停一次都让服务器转码。
"""

from __future__ import annotations

import contextlib
import subprocess
import uuid
from pathlib import Path

import imageio_ffmpeg

#: 单次裁剪超时：拆解视频上限 180 秒，整段重新编码远不需要这么久，留足余量。
CLIP_TIMEOUT_SEC = 180.0


class ClipError(RuntimeError):
    """裁剪失败；消息可以直接展示给用户。"""


def cut_clip(
    source: Path,
    destination: Path,
    *,
    start_sec: float,
    end_sec: float,
    timeout: float = CLIP_TIMEOUT_SEC,
) -> None:
    """把 source 的 [start_sec, end_sec] 精确裁成浏览器可直接播放的 mp4。

    用 libx264 + aac 重编码而不是 `-c copy`：copy 只能从关键帧起切，镜头边界
    通常不是关键帧，会多出前面几秒或直接切不准。源没有音轨时第一次带 `-c:a aac`
    失败后自动退回 `-an`。
    """
    start = max(0.0, float(start_sec))
    end = float(end_sec)
    duration = end - start
    if duration < 0.05:
        raise ClipError("镜头时间范围无效")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.stem}.{uuid.uuid4().hex}.tmp.mp4")
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    base_args = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
    ]
    tail = ["-movflags", "+faststart", str(temporary)]
    attempts = [
        [*base_args, "-c:a", "aac", "-b:a", "128k", *tail],
        [*base_args, "-an", *tail],
    ]
    last_error = ""
    try:
        for command in attempts:
            try:
                result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ClipError("裁剪超时或 ffmpeg 不可用") from exc
            if result.returncode == 0 and temporary.is_file() and temporary.stat().st_size > 0:
                temporary.replace(destination)
                return
            stderr_lines = (result.stderr or "").strip().splitlines()
            last_error = stderr_lines[-1][:200] if stderr_lines else "ffmpeg 执行失败"
            temporary.unlink(missing_ok=True)
        raise ClipError(f"裁剪镜头失败：{last_error}")
    finally:
        temporary.unlink(missing_ok=True)


def cleanup_clip(path: Path) -> None:
    """响应发送完后清理临时片段与其所在临时目录（目录名由服务层生成）。"""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return
    parent = path.parent
    if parent.name.startswith("teardown-clip-"):
        with contextlib.suppress(OSError):
            parent.rmdir()
