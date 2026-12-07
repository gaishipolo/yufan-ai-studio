"""把选材时间线降成 ffmpeg 参数（纯函数）。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

OUTPUT_WIDTH = 1080
OUTPUT_HEIGHT = 1920
OUTPUT_FPS = 30


@dataclass(frozen=True, slots=True)
class RenderSegment:
    path: Path
    duration: float
    has_audio: bool
    is_image: bool = False
    #: 片段入点（秒）：从原片哪里开始取。0 = 从头开始（整段原片）。
    start: float = 0.0
    #: 这一段是否要按 `duration` 真的裁剪。
    #:
    #: 整段原片传 False —— 那时不必裁剪，生成的命令与一期逐字相同；
    #: 片段时长短于原片时传 True，渲染层才会给视频链加 `trim`（音频链
    #: 本来就按 `duration` 截）。图片不走这条路：`-loop 1 -t` 已经限定时长。
    trim: bool = False


def build_command(
    segments: Sequence[RenderSegment],
    output: Path,
    *,
    threads: int = 2,
) -> list[str]:
    if not segments:
        raise ValueError("至少需要一段素材")

    args: list[str] = [
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
    ]
    if threads > 0:
        args += ["-filter_threads", str(threads)]
    for segment in segments:
        if segment.is_image:
            args += [
                "-loop",
                "1",
                "-t",
                f"{max(0.1, segment.duration):.3f}",
                "-i",
                str(segment.path),
            ]
        else:
            if segment.start > 0:
                # 入点放在 -i 之前：输入端 seek（快速且按帧准确），滤镜里的
                # 时间轴仍从 0 开始，所以后面的 trim/atrim 都按片段时长算。
                args += ["-ss", f"{segment.start:.3f}"]
            args += ["-i", str(segment.path)]

    filters: list[str] = []
    concat_inputs: list[str] = []
    for index, segment in enumerate(segments):
        video_chain = ""
        if segment.trim:
            # 片段比原片短：视频链必须真的裁剪，否则这一段在成片里还是整条原片
            # （音频链本来就有 atrim=duration，两边不对齐 concat 会错位）。
            video_chain = f"trim=duration={max(0.1, segment.duration):.3f},"
        filters.append(
            f"[{index}:v]{video_chain}"
            f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:"
            "force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps={OUTPUT_FPS},format=yuv420p,setpts=PTS-STARTPTS[v{index}]"
        )
        duration = f"{max(0.1, segment.duration):.3f}"
        if segment.has_audio:
            filters.append(
                f"[{index}:a]aresample=48000,"
                "aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"atrim=duration={duration},asetpts=PTS-STARTPTS[a{index}]"
            )
        else:
            filters.append(
                "anullsrc=r=48000:cl=stereo,"
                f"atrim=duration={duration},asetpts=PTS-STARTPTS[a{index}]"
            )
        concat_inputs.append(f"[v{index}][a{index}]")

    filters.append("".join(concat_inputs) + f"concat=n={len(segments)}:v=1:a=1[vout][aout]")

    args += [
        "-filter_complex",
        ";".join(filters),
        *(["-threads", str(threads)] if threads > 0 else []),
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        "-fps_mode",
        "cfr",
        "-r",
        str(OUTPUT_FPS),
        str(output),
    ]
    return args
