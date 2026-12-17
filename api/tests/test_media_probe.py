"""媒体探测的错误分类：文件坏是 400，服务坏才是 500。

`inspect()` 是上传链路的第一道门。它抛 `BadRequest` 时用户看到「请使用有效的
MP4 视频」；抛别的类型就落进兜底分支变成 500「服务器内部错误」——同一件事，
两种说法，一个能自助解决，一个只能来问我们。
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from core.exceptions import BadRequest
from infra import media_probe


def _broken_png(path: Path) -> Path:
    """CRC 损坏的 PNG：Pillow 的 PNG 插件抛 `SyntaxError`，不是 OSError。"""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
    data = bytearray(buffer.getvalue())
    idat = data.find(b"IDAT")
    assert idat > 0
    length = int.from_bytes(data[idat - 4 : idat], "big")
    crc_at = idat + 4 + length
    data[crc_at : crc_at + 4] = b"\x00\x00\x00\x00"
    path.write_bytes(bytes(data))
    return path


def test_broken_png_is_a_bad_request_not_a_500(tmp_path: Path) -> None:
    with pytest.raises(BadRequest, match="图片无法解析"):
        media_probe.inspect(_broken_png(tmp_path / "broken.png"), ".png")


def test_image_size_reports_pillow_syntax_error_as_bad_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`image_size` 也必须把 Pillow 的 SyntaxError 归成 400。"""

    def boom(*args: object, **kwargs: object) -> None:
        raise SyntaxError("broken PNG file")

    monkeypatch.setattr(media_probe.Image, "open", boom)
    with pytest.raises(BadRequest, match="无法解析"):
        media_probe.image_size(b"not-an-image")


def test_previews_treat_pillow_syntax_error_as_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """派生封面/大图遇到 Pillow 的 SyntaxError 时返回 False，不把 500 抛给上层。"""

    def boom(*args: object, **kwargs: object) -> None:
        raise SyntaxError("broken PNG file")

    monkeypatch.setattr(media_probe.Image, "open", boom)
    source = tmp_path / "broken.png"

    assert media_probe.create_preview(source, tmp_path / "cover.jpg", "image") is False
    assert media_probe.create_large_preview(source, tmp_path / "large.jpg") is False


def _fake_mp4(path: Path) -> Path:
    """够过「非空 + 不超过 300MB」检查的假文件；内容不重要，探测会被打桩。"""
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    return path


def test_probe_timeout_is_reported_as_a_bad_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ffmpeg 探测超时是「这个文件我们解析不了」，不是服务端故障。

    300MB 的畸形文件、卡在共享盘上的半成品、需要联网取索引的容器，都可能让
    `ffmpeg -i` 跑满 30 秒。超时抛的是 `subprocess.TimeoutExpired`，它不是
    `BadRequest`，于是用户拿到 500——而真正该说的话是「请换一个文件」。
    """
    source = _fake_mp4(tmp_path / "clip.mp4")

    def slow_probe(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=30)

    monkeypatch.setattr(media_probe.subprocess, "run", slow_probe)

    with pytest.raises(BadRequest, match="超时"):
        media_probe.inspect(source, ".mp4")


def test_unparsable_container_is_a_bad_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """对照组：真正「解析不出来」也是 400。两条路径的错误码必须一致。"""

    class Result:
        returncode = 1
        stderr = "clip.mp4: Invalid data found when processing input"

    monkeypatch.setattr(media_probe.subprocess, "run", lambda *a, **k: Result())

    with pytest.raises(BadRequest, match="无法解析"):
        media_probe.inspect(_fake_mp4(tmp_path / "bad.mp4"), ".mp4")


# ffmpeg 7.1 对真实 mp4 的输出（实测：仓库自带的二进制跑出来的原文）。
# 关键形态：ffmpeg 自己的字段行**行首恰好两个空格**，文件里的元数据是四空格，
# 多行元数据值的续行带「                    : 」前缀 —— 三者不会互相误认。
_FFMPEG_OUTPUT = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'clip.mp4':
  Metadata:
    major_brand     : isom
    minor_version   : 512
    compatible_brands: isomiso2mp41
    encoder         : Lavf61.7.100
    comment         : Duration: 00:01:40.00
  Duration: 00:00:02.00, start: 0.000000, bitrate: 161 kb/s
  Stream #0:0[0x1](und): Video: mpeg4 (Simple Profile), yuv420p, 320x240 [SAR 1:1 DAR 4:3], 157 kb/
s, 10 fps, 10 tbr, 10240 tbn (default)
      Metadata:
        handler_name    : VideoHandler
        vendor_id       : [0][0][0][0]
        encoder         : Lavc61.19.100 mpeg4
"""


def test_forged_metadata_cannot_fake_the_duration_or_the_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """元数据里伪造的 Duration / Video 行不能被当成容器信息。

    上传的文件可以带任意元数据，ffmpeg 会把它们打印出来。早先的实现对整段
    stderr 做正则、取**首个**匹配 → 拿到的就是伪造值：100 秒的成片被当成
    5 秒，1–15 秒门禁直接被绕过。
    """

    class Result:
        returncode = 1
        stderr = _FFMPEG_OUTPUT

    monkeypatch.setattr(media_probe.subprocess, "run", lambda *a, **k: Result())

    info = media_probe.inspect(_fake_mp4(tmp_path / "clip.mp4"), ".mp4")

    assert info["duration"] == 2, info
    assert (info["width"], info["height"]) == (320, 240), info


def test_forged_metadata_cannot_make_a_non_audio_file_pass_as_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """伪造的 Audio 行也不能让一个没有音频流的文件通过音频校验。

    四处判定（时长、MP4 有效性、音频有效性、分辨率）必须走同一个过滤 ——
    只改时长那一处，另外三处还在被伪造翻转。
    """
    forged = _FFMPEG_OUTPUT.replace(
        "    comment         : Duration: 00:01:40.00",
        "    comment         : Audio: aac (LC), 44100 Hz, stereo, fltp, 128 kb/s",
    )

    class Result:
        returncode = 1
        stderr = forged

    monkeypatch.setattr(media_probe.subprocess, "run", lambda *a, **k: Result())

    source = tmp_path / "clip.mp3"
    source.write_bytes(b"\x00" * 64)

    with pytest.raises(BadRequest, match="音频文件"):
        media_probe.inspect(source, ".mp3")


# --------------------------------------------------------------------------- 封面生成
#
# 封面生成失败必须返回 False，而不是把异常抛出去：上传链是「先写 blob、再落库」，
# 抛出去就是 500 + 主存储里一份没人引用的字节。同文件的 create_browser_preview
# 早就按这个口径写了，create_preview 当时漏了。


def test_create_preview_returns_false_when_ffmpeg_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """首帧抽取超时是「这个视频解不开」，不是服务端故障。"""
    source = _fake_mp4(tmp_path / "clip.mp4")

    def slow(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=30)

    monkeypatch.setattr(media_probe.subprocess, "run", slow)

    assert media_probe.create_preview(source, tmp_path / "cover.jpg", "video") is False


def test_create_preview_returns_false_when_ffmpeg_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ffmpeg 起不来（OSError）同样只是「没有封面」。"""
    source = _fake_mp4(tmp_path / "clip.mp4")

    def missing(*args: object, **kwargs: object) -> None:
        raise OSError("ffmpeg not found")

    monkeypatch.setattr(media_probe.subprocess, "run", missing)

    assert media_probe.create_preview(source, tmp_path / "cover.jpg", "video") is False


def test_create_preview_returns_false_for_a_broken_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """图片解码失败也只是「这张图坏了」。"""
    source = tmp_path / "broken.png"
    source.write_bytes(b"not-a-png")

    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("cannot identify image file")

    monkeypatch.setattr(media_probe.Image, "open", broken)

    assert media_probe.create_preview(source, tmp_path / "cover.jpg", "image") is False


# --------------------------------------------------------------------------- 像素上限


def _png_header_only(width: int, height: int) -> bytes:
    """只有文件头的 PNG：宽高在 IHDR 里，PIL 打开时就能读到，不必真造出像素。"""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def test_inspect_rejects_an_image_with_too_many_pixels(tmp_path: Path) -> None:
    """超大像素的图片要**在探测阶段**就拒掉。

    PIL 只在超过 2×MAX_IMAGE_PIXELS（约 1.79 亿像素）时才抛 DecompressionBombError，
    而 8000×6000（约 4800 万像素）能通过那个告警区间：真正吃内存的是生成缩略图
    那一步的**完整解码**（4800 万像素 × 4 字节 ≈ 190MB）。
    """
    source = tmp_path / "huge.png"
    source.write_bytes(_png_header_only(8_000, 6_000))

    with pytest.raises(BadRequest, match="像素"):
        media_probe.inspect(source, ".png")


def test_inspect_accepts_an_image_under_the_pixel_limit(tmp_path: Path) -> None:
    """上限之上要拒、上限之下要放行：别把一张正常的图也拦了。"""
    from PIL import Image

    source = tmp_path / "normal.png"
    Image.new("RGB", (64, 64), "teal").save(source, format="PNG")

    info = media_probe.inspect(source, ".png")
    assert (info["width"], info["height"]) == (64, 64)


# --------------------------------------------------------------------------- #
# 共享截帧：`extract_frame`（模板帧候选 + 素材库截帧端点 + 拆解流水线共用）
# --------------------------------------------------------------------------- #
def _real_mp4(tmp_path: Path, duration: float = 2.0) -> Path:
    """带动态测试图案的真实 mp4：不同时间点抽到的帧字节应当不同。"""
    import imageio_ffmpeg

    path = tmp_path / "clip.mp4"
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=64x64:rate=10:duration={duration}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def _jpeg_size(data: bytes) -> tuple[int, int]:
    assert data.startswith(b"\xff\xd8"), "输出必须是 JPEG（SOI 魔数）"
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG"
        return image.size


def test_extract_frame_first_mid_and_out_of_range_fallback(tmp_path: Path) -> None:
    """首帧 / 中段 / 越界时间点都能出 JPEG；越界走 `-sseof -0.2` 兜底。"""
    video = _real_mp4(tmp_path, 2.0)
    target = tmp_path / "frame.jpg"

    first = media_probe.extract_frame(video, 0.0, target)
    mid = media_probe.extract_frame(video, 1.0, target)
    tail = media_probe.extract_frame(video, 10.0, target)

    for data in (first, mid, tail):
        assert _jpeg_size(data) == (64, 64)
    assert first != mid, "不同时间点应取到不同的帧字节"


def test_extract_frame_scales_down_to_max_edge(tmp_path: Path) -> None:
    video = _real_mp4(tmp_path, 1.0)
    target = tmp_path / "small.jpg"

    data = media_probe.extract_frame(video, 0.5, target, max_edge=32)

    assert _jpeg_size(data) == (32, 32)


def test_extract_frame_reports_broken_video_as_media_probe_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video at all")
    target = tmp_path / "frame.jpg"

    with pytest.raises(media_probe.MediaProbeError):
        media_probe.extract_frame(broken, 0.5, target, timeout=10.0)


# --------------------------------------------------------------------------- 视频封面代表帧


def _fake_clip(path: Path) -> Path:
    """只用于打桩的子进程输入：内容不重要，探测与抽帧全部由 fake_run 接管。"""
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    return path


def _probe_done(duration: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["ffmpeg"],
        returncode=0,
        stdout="",
        stderr=(
            f"  Duration: {duration}, start: 0.000000, bitrate: 100 kb/s\n"
            "  Stream #0:0: Video: h264, yuv420p, 64x64, 30 fps\n"
        ),
    )


def _jpeg_of(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def _white_frame() -> bytes:
    return _jpeg_of(Image.new("RGB", (64, 64), (250, 250, 250)))


def _washed_frame() -> bytes:
    """泛白淡入帧：亮、对比低、几乎没颜色（模拟白闪渐隐的中间帧）。"""
    image = Image.new("RGB", (64, 64), (225, 216, 210))
    for x in range(16, 48):
        for y in range(16, 48):
            image.putpixel((x, y), (185, 177, 172))
    return _jpeg_of(image)


def _patterned_frame() -> bytes:
    """明暗反差大的彩色画面：灰度标准差与饱和度都远高于空白帧门槛。"""
    image = Image.new("RGB", (64, 64), (240, 220, 30))
    for x in range(64):
        for y in range(64):
            if (x // 8 + y // 8) % 2 == 0:
                image.putpixel((x, y), (20, 40, 160))
    return _jpeg_of(image)


def test_frame_is_flat_flags_white_and_washed_out_but_not_patterns() -> None:
    """纯白 / 灰场、泛白淡入帧都要判成空白；正常彩色画面不能误判。"""
    assert media_probe.frame_is_flat(_white_frame()) is True
    assert media_probe.frame_is_flat(_washed_frame()) is True
    assert media_probe.frame_is_flat(_patterned_frame()) is False


def test_video_cover_skips_blank_opening_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """10 秒视频：10% 处是白闪，25% 处有画面，封面取 25% 那帧。

    判别点：封面字节等于正常帧、且抽帧点按 1.0 → 2.5 依次试；如果仍取首帧
    （不定位）这条会失败。
    """
    source = _fake_clip(tmp_path / "clip.mp4")
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(command))
        if "-vf" not in command:
            return _probe_done("00:00:10.00")
        moment = float(command[command.index("-ss") + 1])
        Path(command[-1]).write_bytes(
            _white_frame() if moment < 2.0 else _patterned_frame()
        )
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(media_probe.subprocess, "run", fake_run)
    destination = tmp_path / "cover.jpg"

    assert media_probe.create_preview(source, destination, "video") is True
    assert destination.read_bytes() == _patterned_frame()
    seeks = [float(c[c.index("-ss") + 1]) for c in calls if "-ss" in c]
    assert seeks == [1.0, 2.5], "候选点按 10% → 25% 依次尝试"
    assert all(c.index("-ss") < c.index("-i") for c in calls if "-ss" in c)


def test_video_cover_falls_back_to_first_frame_when_duration_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """探测不出时长时退回原来的首帧口径，而不是产出空封面或报错。"""
    source = _fake_clip(tmp_path / "clip.mp4")
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(command))
        if "-vf" not in command:
            return subprocess.CompletedProcess(
                args=command, returncode=0, stdout="", stderr=""
            )
        Path(command[-1]).write_bytes(_patterned_frame())
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(media_probe.subprocess, "run", fake_run)
    destination = tmp_path / "cover.jpg"

    assert media_probe.create_preview(source, destination, "video") is True
    assert destination.read_bytes() == _patterned_frame()
    extractions = [c for c in calls if "-vf" in c]
    assert len(extractions) == 1
    assert "-ss" not in extractions[0], "时长未知时不定位，直接取首帧"


def test_video_cover_keeps_a_frame_when_every_candidate_is_blank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """候选帧全是空白时仍留下细节最多的一帧，不把封面生成判失败。"""
    source = _fake_clip(tmp_path / "clip.mp4")

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "-vf" not in command:
            return _probe_done("00:00:10.00")
        moment = float(command[command.index("-ss") + 1])
        Path(command[-1]).write_bytes(
            _white_frame() if moment < 3.0 else _washed_frame()
        )
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(media_probe.subprocess, "run", fake_run)
    destination = tmp_path / "cover.jpg"

    assert media_probe.create_preview(source, destination, "video") is True
    assert destination.read_bytes() == _washed_frame(), "空白帧里留灰度标准差更高的"


def test_create_preview_avoids_white_first_frame_of_a_real_video(tmp_path: Path) -> None:
    """真实 ffmpeg 视频：开头 0.2 秒纯白，封面不能是白帧。"""
    import imageio_ffmpeg

    video = tmp_path / "white-intro.mp4"
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:size=64x64:rate=10:duration=0.2",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x64:rate=10:duration=1.8",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    first_frame = media_probe.extract_frame(video, 0.0, tmp_path / "first.jpg")
    assert media_probe.frame_is_flat(first_frame) is True

    destination = tmp_path / "cover.jpg"
    assert media_probe.create_preview(video, destination, "video") is True
    assert media_probe.frame_is_flat(destination.read_bytes()) is False
