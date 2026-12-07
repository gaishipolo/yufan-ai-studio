"""渲染计划：不同尺寸/帧率/有无音轨的片段能拼成一条。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import imageio_ffmpeg

from modules.mixcut.render_plan import RenderSegment, build_command


def _video(path: Path, size: str, rate: int, audio: bool) -> Path:
    args = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate={rate}:duration=1",
    ]
    if audio:
        args += ["-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-shortest"]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac"]
    args.append(str(path))
    subprocess.run(args, check=True, capture_output=True)
    return path


def test_build_command_renders_mixed_sources(tmp_path: Path) -> None:
    first = _video(tmp_path / "a.mp4", "160x120", 30, True)
    second = _video(tmp_path / "b.mp4", "120x160", 25, False)
    output = tmp_path / "out.mp4"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        *build_command(
            [
                RenderSegment(path=first, duration=1.0, has_audio=True),
                RenderSegment(path=second, duration=1.0, has_audio=False),
            ],
            output,
        ),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=60)
    assert output.is_file() and output.stat().st_size > 0
    probe = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(output)],
        capture_output=True,
        text=True,
    )
    assert "1080x1920" in probe.stderr
    assert "Audio:" in probe.stderr

def test_build_command_limits_ffmpeg_threads(tmp_path: Path) -> None:
    segment = RenderSegment(
        path=tmp_path / "input.mp4", duration=1.0, has_audio=False
    )
    command = build_command([segment], tmp_path / "out.mp4", threads=3)
    assert command.count("-threads") == 1
    assert command.count("-filter_threads") == 1
    assert command[command.index("-threads") + 1] == "3"
    assert command[command.index("-filter_threads") + 1] == "3"
