"""渲染计划：不同尺寸/帧率/有无音轨的片段能拼成一条。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import imageio_ffmpeg
import pytest

from modules.mixcut.render_plan import (
    OUTPUT_FPS,
    OUTPUT_HEIGHT,
    OUTPUT_WIDTH,
    RenderSegment,
    build_command,
)


def _video(path: Path, size: str, rate: int, audio: bool, duration: int = 1) -> Path:
    args = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate={rate}:duration={duration}",
    ]
    if audio:
        args += [
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-shortest",
        ]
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

def _chain(command: list[str], prefix: str) -> str:
    """从滤镜图里取某一条链。

    `-filter_complex` 的值是**拼成一整串**的（分段用 `;` 分隔），
    不是命令里的独立参数 —— 按参数找会永远找不到。
    """
    graph = command[command.index("-filter_complex") + 1]
    return next(part for part in graph.split(";") if part.startswith(prefix))


def _media_duration(path: Path) -> float:
    """读出媒体时长（秒）：用 ffmpeg 自己的探测输出，别自己解容器。"""
    probe = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
    )
    match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", probe.stderr)
    assert match, probe.stderr
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def test_default_segment_command_is_unchanged(tmp_path: Path) -> None:
    """整段原片（默认）：命令里不能多出 seek 或裁剪。

    这是「二期不改变一期行为」的可执行保证：默认路径的命令必须与改动前
    逐字相同，否则存量工单重渲出来的成片会变。
    """
    command = build_command(
        [RenderSegment(path=tmp_path / "input.mp4", duration=2.0, has_audio=True)],
        tmp_path / "out.mp4",
    )

    assert "-ss" not in command
    assert _chain(command, "[0:v]") == (
        f"[0:v]scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:"
        "force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"pad={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={OUTPUT_FPS},format=yuv420p,setpts=PTS-STARTPTS[v0]"
    )


def test_clip_duration_trims_video_and_audio(tmp_path: Path) -> None:
    command = build_command(
        [
            RenderSegment(
                path=tmp_path / "input.mp4", duration=1.0, has_audio=True, trim=True
            )
        ],
        tmp_path / "out.mp4",
    )

    assert _chain(command, "[0:v]").startswith("[0:v]trim=duration=1.000,")
    assert "atrim=duration=1.000" in _chain(command, "[0:a]")


def test_start_seeks_before_the_input(tmp_path: Path) -> None:
    """入点用输入端 seek：-ss 必须排在 -i 前面。"""
    command = build_command(
        [
            RenderSegment(
                path=tmp_path / "input.mp4",
                duration=1.0,
                has_audio=False,
                start=2.0,
                trim=True,
            )
        ],
        tmp_path / "out.mp4",
    )

    assert "-ss" in command
    assert command.index("-ss") < command.index("-i")
    assert command[command.index("-ss") + 1] == "2.000"


def test_clip_duration_renders_the_expected_length(tmp_path: Path) -> None:
    """片段时长真的裁到成片里：3 秒原片取 1 秒，成片就该是 1 秒。"""
    source = _video(tmp_path / "src.mp4", "160x120", 30, True, duration=3)
    output = tmp_path / "out.mp4"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        *build_command(
            [
                RenderSegment(
                    path=source, duration=1.0, has_audio=True, trim=True
                )
            ],
            output,
        ),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=60)

    assert output.is_file() and output.stat().st_size > 0
    assert _media_duration(output) == pytest.approx(1.0, abs=0.2)


def test_start_seeks_into_the_source(tmp_path: Path) -> None:
    """入点真的跳进了原片：3 秒原片从第 2 秒起取 2 秒，只剩 1 秒可用。"""
    # 源要有音轨：无音轨时音频链会补等长静音，concat 取最长，
    # 测的就不是「入点有没有生效」而是「静音补了多久」。
    source = _video(tmp_path / "src.mp4", "160x120", 30, True, duration=3)
    output = tmp_path / "out.mp4"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        *build_command(
            [
                RenderSegment(
                    path=source,
                    duration=2.0,
                    has_audio=True,
                    start=2.0,
                    trim=True,
                )
            ],
            output,
        ),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=60)

    assert _media_duration(output) == pytest.approx(1.0, abs=0.2), (
        "没有 -ss 的话这里会是 2 秒 —— 说明入点没生效"
    )


def test_build_command_limits_ffmpeg_threads(tmp_path: Path) -> None:
    segment = RenderSegment(
        path=tmp_path / "input.mp4", duration=1.0, has_audio=False
    )
    command = build_command([segment], tmp_path / "out.mp4", threads=3)
    assert command.count("-threads") == 1
    assert command.count("-filter_threads") == 1
    assert command[command.index("-threads") + 1] == "3"
    assert command[command.index("-filter_threads") + 1] == "3"
