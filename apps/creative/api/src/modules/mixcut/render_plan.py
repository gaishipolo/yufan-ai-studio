"""把选材时间线降成 ffmpeg 参数（纯函数）。"""

from __future__ import annotations

import math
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
    #: 倍速（0.5–2）：输出时长 = 源时长 / speed；1 时不加任何滤镜。
    speed: float = 1.0
    #: 音量（0–2）：1 = 原声；0 = 静音。
    volume: float = 1.0
    #: 进入本段的转场：none / dissolve（黑场）/ flash（白场）。
    transition: str = "none"
    #: 下一段进入时的转场：决定本段尾部是否 fade out。
    next_transition: str = "none"
    #: 源片段长度（秒）：倍速时视频 trim / 音频 atrim 按源长度裁，再变速。
    #: None 时等于 duration（旧行为）。
    source_duration: float | None = None
    #: B 画面扰动参数（zoom/rotation_deg/调色）；None = 不追加任何滤镜。
    effects: dict[str, float] | None = None


SUBTITLE_STYLE = (
    "FontName=Microsoft YaHei,FontSize=18,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,Outline=1,Alignment=2,MarginV=40"
)


def _escape_filter_path(path: Path) -> str:
    """ffmpeg 滤镜里的路径转义：正斜杠 + 冒号转义，再整体单引号。

    Windows 的 `C:/...` 不转义会被当成 filter 选项分隔（`original_size` 报错）；
    probe 已实测 `subtitles='C\\:/...'` 可用（ADR-0006）。
    """
    return path.as_posix().replace(":", "\\:")


def _transition_color(transition: str) -> str:
    """fade 的底色：dissolve=黑场、flash=白场（都不与下一段重叠）。"""
    return "white" if transition == "flash" else "black"


def _effect_number(effects: dict[str, float], key: str, default: float) -> float:
    value = effects.get(key)
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    return default


def _effects_chain(effects: dict[str, float]) -> str | None:
    """B 的画面扰动链：overscan/旋转/裁剪 → 调色 → setsar/format。

    放大和旋转都会露出画外，所以先放大再旋转、最后裁回 1080×1920；即使只
    旋转不放大，也用 1.03 overscan 防黑角。没有有效参数时返回 None，调用方
    不追加任何滤镜（旧 cut 的 commands 逐字不变）。
    """
    zoom = _effect_number(effects, "zoom", 1.0)
    rotation = _effect_number(
        effects,
        "rotation_deg",
        _effect_number(effects, "rotationDeg", 0.0),
    )
    brightness = _effect_number(effects, "brightness", 0.0)
    contrast = _effect_number(effects, "contrast", 0.0)
    saturation = _effect_number(effects, "saturation", 0.0)

    parts: list[str] = []
    if zoom > 1.0 or rotation != 0.0:
        # 只旋转时补一个最小 overscan；有 zoom 时 zoom 本身已经足够覆盖旋转。
        overscan = max(zoom, 1.03) if zoom > 1.0 else 1.03
        scaled_width = math.ceil(OUTPUT_WIDTH * overscan / 2) * 2
        scaled_height = math.ceil(OUTPUT_HEIGHT * overscan / 2) * 2
        parts.append(f"scale={scaled_width}:{scaled_height}")
        if rotation != 0.0:
            parts.append(f"rotate={rotation:g}*PI/180:ow=iw:oh=ih")
        parts.append(f"crop={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}")
    if brightness != 0.0 or contrast != 0.0 or saturation != 0.0:
        # `_make_cut_effects` 存的是**增量**（contrast ±0.03、saturation ±0.05），
        # 而 ffmpeg `eq` 的 contrast/saturation 中性值是 1.0：直接透传会把画面
        # 压成近乎均匀的灰/去饱和（实测 YLOW/YHIGH≈122/123、UAVG/VAVG≈127）。
        # 这里按 1 + delta 解释；brightness 本身就是增量，保持原样。
        # 条件仍用原始 delta 判断（全 0 不追加 eq），旧 `effects` 无需迁移，
        # retry/remake 重渲即恢复正常。
        parts.append(
            f"eq=brightness={brightness:g}:contrast={1.0 + contrast:g}:"
            f"saturation={1.0 + saturation:g}"
        )
    if not parts:
        return None
    parts.extend(["setsar=1", "format=yuv420p"])
    return ",".join(parts)


def _atempo_suffix(speed: float) -> str:
    """把任意速度拆成多级 atempo（每级不超过 2.0），避免 2.06 被截断。"""
    if speed == 1:
        return ""
    parts: list[str] = []
    remaining = speed
    while remaining > 2.0:
        parts.append("atempo=2")
        remaining /= 2.0
    while remaining < 0.5:
        parts.append("atempo=0.5")
        remaining /= 0.5
    parts.append(f"atempo={remaining:g}")
    return "".join(f",{part}" for part in parts)


def build_command(
    segments: Sequence[RenderSegment],
    output: Path,
    *,
    threads: int = 2,
    subtitle_path: Path | None = None,
    subtitle_style: str = SUBTITLE_STYLE,
    music_path: Path | None = None,
    music_volume: float = 0.3,
    total_duration: float | None = None,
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

    if music_path is not None:
        # 配乐在片段之后作为额外输入；循环到成片总长后裁剪，再与原声混音。
        args += ["-stream_loop", "-1", "-i", str(music_path)]

    filters: list[str] = []
    concat_inputs: list[str] = []
    for index, segment in enumerate(segments):
        speed = 1.0 if segment.is_image else (segment.speed or 1.0)
        volume = segment.volume if segment.volume is not None else 1.0
        source_duration = (
            segment.duration
            if segment.source_duration is None
            else segment.source_duration
        )
        video_chain = ""
        if segment.trim:
            # 片段比原片短：视频链必须真的裁剪，否则这一段在成片里还是整条原片
            # （音频链本来就有 atrim=duration，两边不对齐 concat 会错位）。
            video_chain = f"trim=duration={max(0.1, source_duration):.3f},"
        # 时间轴重定位：整段原片与旧行为逐字一致；倍速才在 setpts 上做除法。
        setpts = (
            "setpts=PTS-STARTPTS"
            if speed == 1
            else f"setpts=(PTS-STARTPTS)/{speed:g}"
        )
        fade_duration = min(0.3, segment.duration / 2)
        # 首段没有上一段：转场（进入本段）强制忽略。
        incoming_transition = segment.transition if index > 0 else "none"
        video_fades = ""
        if incoming_transition != "none":
            video_fades += (
                f",fade=t=in:st=0:d={fade_duration:.3f}"
                f":color={_transition_color(incoming_transition)}"
            )
        if segment.next_transition != "none":
            out_start = max(0.0, segment.duration - fade_duration)
            video_fades += (
                f",fade=t=out:st={out_start:.3f}:d={fade_duration:.3f}"
                f":color={_transition_color(segment.next_transition)}"
            )
        filters.append(
            f"[{index}:v]{video_chain}"
            f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:"
            "force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps={OUTPUT_FPS},format=yuv420p,{setpts}{video_fades}[v{index}]"
        )
        # 变速前按**源长度**裁（speed=1 时就是输出时长，字符串与旧行为一致）。
        trim_duration = segment.duration if speed == 1 else source_duration
        duration = f"{max(0.1, trim_duration):.3f}"
        audio_speed = _atempo_suffix(speed)
        audio_volume = "" if volume == 1 else f",volume={volume:g}"
        audio_fades = ""
        if segment.has_audio and incoming_transition != "none":
            audio_fades += (
                f",afade=t=in:st=0:d={fade_duration:.3f}"
            )
        if segment.has_audio and segment.next_transition != "none":
            out_start = max(0.0, segment.duration - fade_duration)
            audio_fades += (
                f",afade=t=out:st={out_start:.3f}:d={fade_duration:.3f}"
            )
        if segment.has_audio:
            filters.append(
                f"[{index}:a]aresample=48000,"
                "aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"atrim=duration={duration}{audio_speed},asetpts=PTS-STARTPTS"
                f"{audio_volume}{audio_fades}[a{index}]"
            )
        else:
            filters.append(
                "anullsrc=r=48000:cl=stereo,"
                f"atrim=duration={duration}{audio_speed},asetpts=PTS-STARTPTS"
                f"{audio_volume}{audio_fades}[a{index}]"
            )
        concat_inputs.append(f"[v{index}][a{index}]")

    filters.append("".join(concat_inputs) + f"concat=n={len(segments)}:v=1:a=1[vout][aout]")

    video_map = "[vout]"
    audio_map = "[aout]"
    effects = next(
        (segment.effects for segment in segments if segment.effects),
        None,
    )
    if effects is not None:
        chain = _effects_chain(effects)
        if chain:
            # concat 之后、字幕之前：字幕不被放大/旋转/裁切。
            filters.append(f"[vout]{chain}[veff]")
            video_map = "[veff]"
    if subtitle_path is not None:
        # 字幕烧在最终拼接后：时间轴就是成片时间轴（倍速/转场已生效）。
        escaped = _escape_filter_path(subtitle_path)
        filters.append(
            f"{video_map}subtitles=filename='{escaped}':force_style='{subtitle_style}'[vsub]"
        )
        video_map = "[vsub]"
    if music_path is not None:
        total = (
            max(0.1, float(total_duration))
            if total_duration is not None
            else sum(max(0.1, segment.duration) for segment in segments)
        )
        music_index = len(segments)
        filters.append(
            f"[{music_index}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim=duration={total:.3f},volume={max(0.0, float(music_volume)):g}[bgm]"
        )
        filters.append(
            "[aout][bgm]amix=inputs=2:duration=first:dropout_transition=0[aout2]"
        )
        audio_map = "[aout2]"

    args += [
        "-filter_complex",
        ";".join(filters),
        *(["-threads", str(threads)] if threads > 0 else []),
        "-map",
        video_map,
        "-map",
        audio_map,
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


def build_burn_command(
    input_path: Path,
    output: Path,
    *,
    subtitle_path: Path,
    subtitle_style: str = SUBTITLE_STYLE,
    threads: int = 2,
    crf: int = 18,
) -> list[str]:
    """对已合成的审片成片二次编码烧录字幕（ADR-0017 方案 B）。

    视频用 libx264 重编码（veryfast/crf 18，yuv420p），音频直接 copy；
    单输入流 + `subtitles` 滤镜，输出带 +faststart。
    """
    args: list[str] = [
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
    ]
    if threads > 0:
        args += ["-filter_threads", str(threads)]
    escaped = _escape_filter_path(subtitle_path)
    args += [
        "-i",
        str(input_path),
        "-vf",
        f"subtitles=filename='{escaped}':force_style='{subtitle_style}'",
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output),
    ]
    return args
