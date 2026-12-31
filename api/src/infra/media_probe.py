"""媒体字节校验与元数据探测，不处理业务归属。"""

from __future__ import annotations

import io
import math
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import TypedDict

import imageio_ffmpeg
from PIL import Image

from core.exceptions import BadRequest

EXTENSIONS = {
    ".mp4": "video/mp4",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    # 文本资产（第 5 种文件型资产）。只收纯文本，不收 .html / .svg：
    # 那两种会被浏览器当标记语言执行，与「正文一律纯文本渲染」的口径冲突。
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}
TEXT_EXTENSIONS = frozenset({".txt", ".md"})
MAX_BYTES = 300 * 1024 * 1024
#: 文本单独一档：提示词素材不会是 300MB，但会被整份读进内存做注入。
MAX_TEXT_BYTES = 1024 * 1024
#: 列表卡片上的摘要长度（字符数，不是字节）。
TEXT_EXCERPT_LIMIT = 160
#: 单张图片的像素上限。PIL 只在超过 2×Image.MAX_IMAGE_PIXELS（约 1.79 亿
#: 像素）时才抛 DecompressionBombError，而一张 12000×9000 的 PNG（约 1 亿像素）
#: 正好落在那个告警区间里：缩略图那一步会把它**完整解码**进内存（约 400MB）。
#: 这里显式设一档，超过即拒——尺寸在文件头里就有，不必等解码。
MAX_IMAGE_PIXELS = 40_000_000
# 探测单次上限。超过它就不是「这个文件有点慢」，而是解析不出来。
PROBE_TIMEOUT_SEC = 30.0
PREVIEW_VERSION = "hd-v2"
#: 资产库封面的缓存档位号。视频封面抽帧从「首帧」改成「避开空白帧的代表帧」
#: 后必须换代，否则旧封面还在原 key 下被命中；与 `PREVIEW_VERSION` 分开：
#: 后者同时用于浏览器可播视频派生流（mp4），跟着换会让所有转码缓存失效。
COVER_VERSION = "v2"
#: 视频封面的候选抽帧位置（按视频时长比例）：先取 10% 处，避开片头常见的
#: 单帧白闪 / 淡入；抽到空白帧再依次往后试。
COVER_SEEK_FRACTIONS: tuple[float, ...] = (0.1, 0.25, 0.5, 0.75)
#: 判定「空白帧」的灰度标准差阈值（0–255，32×32 缩略图上计算）。纯白 / 纯黑 /
#: 灰场转场的标准差接近 0，真实口播画面实测在 50 以上。
COVER_BLANK_STD_THRESHOLD = 16.0
#: 泛白淡入帧：亮度高、对比低、几乎没颜色。白闪渐隐的中间帧落在这组门槛内，
#: 正常画面实测饱和度 0.11 以上、标准差 40 以上。
COVER_WASHED_MEAN_THRESHOLD = 190.0
COVER_WASHED_STD_THRESHOLD = 45.0
COVER_WASHED_SAT_THRESHOLD = 0.10
#: 一次封面抽帧的总时间预算（秒）：候选帧全部抽不出来 / 全是空白时，
#: 不能把上传线程拖上几分钟。
COVER_FRAME_BUDGET_SEC = 30.0
#: 悬浮大图的长边像素。封面只有 360×240，网格里看不清产品细节；
#: 1280 足够看清三视图的走线与缝线，又能把 9MB 的 PNG 压到几百 KB。
LARGE_PREVIEW_MAX_EDGE = 1280
#: 悬浮大图的 JPEG 质量。比封面（82）高一点：大图要经得起放大看细节。
LARGE_PREVIEW_QUALITY = 88
#: 悬浮大图的缓存档位号。改尺寸 / 改质量 / 改抽帧位置时必须一起改，
#: 否则旧缓存还在，界面上看到的还是老尺寸（或老的首帧）。
LARGE_PREVIEW_VERSION = "1280-v2"
# AAC 每帧 1024 采样（48kHz 下 21.3ms），音轨尾部填充会让容器时长比画面多几十毫秒。
# 15 秒原片因此常报 15.02 / 15.07 秒，被 1–15 秒门禁误判为超长素材。
TAIL_PADDING = 0.1


def normalize_duration(seconds: float) -> float:
    """把容器时长的音轨尾部填充归整到整秒，画面时长保持不变。

    只处理不足一帧量级的尾数；15.9 秒这类真实超长素材仍原样保留，
    由业务门禁拒绝，不会把内容静默截断成 15 秒。
    """
    whole = math.floor(seconds)
    return float(whole) if seconds - whole <= TAIL_PADDING else round(seconds, 2)


class MediaInfo(TypedDict):
    width: int
    height: int
    duration: float
    hasAudio: bool


def decode_text(data: bytes) -> str:
    """严格 UTF-8 解码，剥掉开头 BOM；失败一律 400 而不是静默替换字符。

    `errors="replace"` 会把一段坏字节变成 U+FFFD，用户拿到一条「看起来能读」
    的提示词资产，提交给供应商时却少了半句话。BOM 也要剥：它落进正文会变成
    提示词开头一个不可见字符，且同一份内容带不带 BOM 会算出两个 sha256，
    秒传与版本去重都会失效。
    """
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BadRequest("文本文件必须是 UTF-8 编码（不支持 GBK 等其它编码）") from exc


def encode_text(text: str) -> bytes:
    """规范化后的落盘字节：无 BOM、LF 不动、严格 UTF-8。

    **顺带拦掉 U+0000**：它是合法 UTF-8（编码成一个 0x00 字节），但 PostgreSQL
    的 text 类型拒存 NUL —— 那一列写入会直接抛数据库错误。结果是用户看到 500，
    而不是「你的文本里有不能存的东西」；更糟的是上传链是「先 `put` blob、再落库」，
    于是对象存储里多出一份**没人引用的字节**，而库里那条记录根本没建成。

    所以这一关必须放在**落盘之前**：这里抛 `BadRequest`，调用方还没写任何字节。
    """
    if "\x00" in text:
        raise BadRequest("文本里含有 U+0000 空字符，无法保存，请删除后重试")
    return text.encode("utf-8")


def text_excerpt(text: str) -> str:
    """列表卡片摘要：压掉换行与多余空白，避免一段 Markdown 把卡片撑成十行。"""
    return " ".join(text.split())[:TEXT_EXCERPT_LIMIT]


def normalize_text_file(path: Path) -> str:
    """校验并**原地规范化**上传的临时文件，返回解码后的正文。

    重写这一步不能省：内容寻址的 key 是规范化后字节的 sha256。若只解码、
    不回写，同一段文字带 BOM / 不带 BOM 会存成两份不同的字节，编辑器读到的
    正文与 `sha256` 也对不上。文本上限只有 1MB，整份读写是安全的。
    """
    data = path.read_bytes()
    if len(data) > MAX_TEXT_BYTES:
        raise BadRequest("文本文件不能超过 1MB")
    text = decode_text(data)
    if not text.strip():
        raise BadRequest("文本内容不能为空")
    if len(encode_text(text)) > MAX_TEXT_BYTES:
        raise BadRequest("文本文件不能超过 1MB")
    path.write_bytes(encode_text(text))
    return text


def inspect(path: Path, extension: str) -> MediaInfo:
    if extension not in EXTENSIONS:
        raise BadRequest("支持 MP4、PNG、JPG、WebP、MP3、WAV、TXT 和 MD")
    if extension in TEXT_EXTENSIONS:
        normalize_text_file(path)
        return {"width": 0, "height": 0, "duration": 0, "hasAudio": False}
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise BadRequest("文件不能为空，且不能超过 300MB")
    if EXTENSIONS[extension].startswith("image/"):
        try:
            with Image.open(path) as image:
                # 像素上限**先**判：下面 verify() 与生成缩略图都会把整张图读
                # 进来，而宽高在文件头里就有。
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise BadRequest(
                        "图片像素过大"
                        f"（上限 {MAX_IMAGE_PIXELS // 1_000_000} 百万像素），"
                        "请压缩后再上传"
                    )
                image.verify()
            with Image.open(path) as image:
                expected = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
                if image.format != expected[extension]:
                    raise BadRequest("图片内容与扩展名不一致")
                return {
                    "width": image.width,
                    "height": image.height,
                    "duration": 0,
                    "hasAudio": False,
                }
        # Pillow 对不同损坏形态抛不同异常：截断/无法识别是 OSError，
        # PNG 校验和损坏是 SyntaxError，解压炸弹是 DecompressionBombError，
        # 还有部分格式抛 ValueError。漏任何一个都会让「坏图片」变成 500。
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
            raise BadRequest("图片无法解析") from exc
    probe = _probe_stream(path)
    # 只认**容器信息段**：文件里的元数据可以伪造出 `Duration: 00:01:40.00` /
    # `Video: 9999x9999` 这样的行，直接对整段 stderr 做正则就会拿到伪造值
    # → 时长与分辨率失真，1–15 秒门禁被绕过。四处判定（时长、MP4 有效性、
    # 音频有效性、分辨率）必须走同一个过滤，否则改了一处另外三处还在被翻转。
    info = _container_info(probe)
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    if not duration:
        raise BadRequest("音视频文件无法解析")
    seconds = normalize_duration(
        int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3])
    )
    if extension == ".mp4":
        with path.open("rb") as stream:
            header = stream.read(12)
        if header[4:8] != b"ftyp" or "Video:" not in info:
            raise BadRequest("请使用有效的 MP4 视频")
    elif "Audio:" not in info:
        raise BadRequest("请使用有效的音频文件")
    size = re.search(r"Video:.*? (\d{2,5})x(\d{2,5})", info)
    return {
        "width": int(size[1]) if size else 0,
        "height": int(size[2]) if size else 0,
        "duration": seconds,
        "hasAudio": "Audio:" in info,
    }


def image_size(data: bytes) -> tuple[int, int]:
    """从**字节**里读图片宽高。

    只读文件头（`Image.open` 是惰性的），不解码整张图：参考素材的边长
    校验要在**提交前**做，那时手上只有 data URI 里的字节。

    解析不了就抛 `BadRequest`：素材坏掉时必须说清楚是「这张图不行」，
    而不是让供应商回一句「图片下载失败」。
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.width, image.height
    except Image.DecompressionBombError as exc:
        # 这一条**必须单独接**：它既不是 OSError 也不是 ValueError（MRO 只到
        # Exception），漏掉就是 500。Pillow 在像素超过 2×`MAX_IMAGE_PIXELS`
        # （约 1.79 亿）时于 `open()` 阶段抛出 —— 一张 14000×14000 的纯色 PNG
        # 压缩后只有几十 KB，能轻松通过体积上限。而那个尺寸任何供应商都不收，
        # 给一句「先缩小」比让用户看堆栈强。
        raise BadRequest("图片像素过大，请先缩小后再传") from exc
    except (OSError, SyntaxError, ValueError) as exc:
        raise BadRequest("图片无法解析") from exc


def _container_info(probe: str) -> str:
    """从 ffmpeg 的 stderr 里取出**容器信息段**。

    只认行首**恰好两个空格**的行（`  Duration: …` / `  Stream #0:0…`）以及
    它们在第 0 列的折行续行。

    为什么不能直接对整段 stderr 做正则：文件里的**元数据**会被打印成
    `    key : value`，而元数据的值可以伪造出一行 `Duration: 00:01:40.00`
    —— 早先的 `re.search` 取首个匹配，拿到的就是伪造值。

    实测（ffmpeg 7.1，用仓库自带的二进制跑真实 mp4）：ffmpeg 自己的字段行都是
    2 空格缩进；元数据行是 4 空格；**多行元数据值的续行带 `                    : `
    前缀** —— 三种形态都不会被误认成容器信息。

    残留依赖：这套规则认的是 ffmpeg 的输出缩进。哪天 ffmpeg 改了缩进，这里会
    **取不到值**（于是报「音视频文件无法解析」）而不是**取到错值** —— 失败方向
    是安全的。
    """
    kept: list[str] = []
    lines = probe.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if not (line.startswith("  ") and not line.startswith("   ")):
            continue
        kept.append(line)
        # ffmpeg 按终端宽度折行，续行落在第 0 列
        while index < len(lines):
            follow = lines[index]
            if follow.strip() and not follow.startswith((" ", "\t")):
                kept.append(follow)
                index += 1
                continue
            break
    return "\n".join(kept)


def _probe_stream(path: Path) -> str:
    """跑 `ffmpeg -i` 取 stderr 里的容器信息。

    超时必须是 `BadRequest` 而不是让 `TimeoutExpired` 冒出去：300MB 的畸形文件、
    停在共享盘上的半成品都可能让它跑满 30 秒。那不是服务端故障，用户该看到的是
    「请换一个文件」，而不是 500「服务器内部错误」——后者只会让他来问我们。
    """
    try:
        probe = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired as exc:
        raise BadRequest(
            f"音视频文件解析超时（{PROBE_TIMEOUT_SEC:.0f} 秒），请检查文件是否损坏"
        ) from exc
    return probe.stderr


def _duration_of(source: Path) -> float | None:
    """探测视频容器时长（秒）；探不出来返回 None。"""
    try:
        info = _container_info(_probe_stream(source))
    except (BadRequest, OSError):
        return None
    match = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    if not match:
        return None
    seconds = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3])
    return seconds if seconds > 0 else None


def _cover_seek_times(duration: float) -> list[float]:
    """按时长比例给出封面候选抽帧点（去重、避开结尾）。"""
    times: list[float] = []
    for fraction in COVER_SEEK_FRACTIONS:
        moment = round(duration * fraction, 3)
        if moment <= 0 or moment >= duration - 0.05:
            continue
        if not times or moment - times[-1] > 0.05:
            times.append(moment)
    return times


def _run_ffmpeg_frame(
    source: Path,
    destination: Path,
    *,
    time_sec: float | None,
    vf: str,
    quality: int,
    timeout: float = 15.0,
) -> bool:
    """抽一帧写到 destination。time_sec 为空时不定位、直接从首帧解。"""
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
    ]
    if time_sec is not None:
        # `-ss` 放在 `-i` 前是快速定位（关键帧起解）：封面不需要帧级精确。
        command += ["-ss", f"{time_sec:.3f}"]
    command += [
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        vf,
        "-q:v",
        str(quality),
        "-update",
        "1",
        str(destination),
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and destination.is_file()


def image_detail_score(data: bytes) -> float:
    """图片字节的灰度标准差（0–255，32×32 缩略图上算）：越低越接近纯色。"""
    with Image.open(io.BytesIO(data)) as image:
        gray = image.convert("L").resize((32, 32))
        pixels = gray.tobytes()
    mean = sum(pixels) / len(pixels)
    return math.sqrt(sum((pixel - mean) ** 2 for pixel in pixels) / len(pixels))


def frame_is_flat(data: bytes) -> bool:
    """这张封面是不是空白帧（纯白 / 纯黑 / 灰场）或泛白淡入的中间帧。

    实测（生产 6036 的 81 条口播原片）：片头白闪帧的灰度标准差在 0–13，
    白闪渐隐的泛白帧亮度 209–219、标准差 24–33、饱和度 0.05–0.06；
    正常画面标准差 50 以上、饱和度 0.11 以上。两条判据分开写，避免
    纯白低对比和「亮而没颜色」互相稀释。
    """
    with Image.open(io.BytesIO(data)) as image:
        raw = image.convert("RGB").resize((32, 32)).tobytes()
    pixels = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
    luma = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels]
    mean = sum(luma) / len(luma)
    std = math.sqrt(sum((value - mean) ** 2 for value in luma) / len(luma))
    if std < COVER_BLANK_STD_THRESHOLD:
        return True
    saturation = [
        0.0 if max(r, g, b) == 0 else (max(r, g, b) - min(r, g, b)) / max(r, g, b)
        for r, g, b in pixels
    ]
    return (
        mean > COVER_WASHED_MEAN_THRESHOLD
        and std < COVER_WASHED_STD_THRESHOLD
        and sum(saturation) / len(saturation) < COVER_WASHED_SAT_THRESHOLD
    )


def _pick_video_cover_frame(
    source: Path,
    destination: Path,
    *,
    vf: str,
    quality: int,
) -> bool:
    """挑一帧不是空白的画面当封面，挑不到才回退首帧。

    首帧经常是片头白闪 / 淡入帧（实测 6036 有 11/81 条），所以先按视频时长
    的 10%、25%、50%、75% 依次抽帧，第一张不空白的直接用；全是空白就留
    细节最多的那张。时长探测失败（坏文件 / 探测超时）或候选帧全抽不出来
    时，仍按老口径取首帧；仍失败返回 False。
    """
    deadline = time.monotonic() + COVER_FRAME_BUDGET_SEC
    duration = _duration_of(source)
    if duration is not None:
        with tempfile.TemporaryDirectory(prefix="cover-frame-") as folder:
            best: tuple[float, bytes] | None = None
            for index, moment in enumerate(_cover_seek_times(duration)):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                candidate = Path(folder) / f"frame-{index}.jpg"
                if not _run_ffmpeg_frame(
                    source,
                    candidate,
                    time_sec=moment,
                    vf=vf,
                    quality=quality,
                    timeout=min(15.0, remaining),
                ):
                    continue
                data = candidate.read_bytes()
                try:
                    flat = frame_is_flat(data)
                except (OSError, SyntaxError, ValueError):
                    continue
                if not flat:
                    destination.write_bytes(data)
                    return True
                score = image_detail_score(data)
                if best is None or score > best[0]:
                    best = (score, data)
            if best is not None:
                destination.write_bytes(best[1])
                return True
    remaining = deadline - time.monotonic()
    return _run_ffmpeg_frame(
        source,
        destination,
        time_sec=None,
        vf=vf,
        quality=quality,
        timeout=min(15.0, max(1.0, remaining)),
    )


def create_preview(source: Path, destination: Path, kind: str) -> bool:
    # 文本没有缩略图：卡片按 `textExcerpt` 画文字卡。`cover_key` 恒为空，
    # 前端必须按 `previewUrl === null` 跳过 `/thumbnail`，否则每张卡一次 404。
    if kind in {"audio", "text"}:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        return True
    if kind == "image":
        try:
            with Image.open(source) as image:
                image.thumbnail((360, 240))
                image.convert("RGB").save(destination, format="JPEG", quality=82)
        except (
            OSError,
            SyntaxError,
            ValueError,
            subprocess.TimeoutExpired,
            Image.DecompressionBombError,
        ):
            # 与 create_browser_preview 同口径：封面生成失败就是「这张素材坏了
            # / 这条视频解不开」，不是服务端故障。抛出去会让上传 / 入库变成
            # 500，而上传链是**先写 blob 再落库**——于是主存储里多出一份没人
            # 引用的字节，库里却没有对应行。
            return False
        return True
    # 首帧可能是片头白闪 / 淡入帧：交给 picker 挑一帧有内容的画面，挑不到
    # 再回退首帧。超时 / ffmpeg 起不来都返回 False，让调用方记「这个文件
    # 没有缩略图」，而不是把整条入库打成 500。
    return _pick_video_cover_frame(
        source,
        destination,
        vf=(
            "scale=w='min(720,iw)':h='min(1280,ih)'"
            ":force_original_aspect_ratio=decrease"
        ),
        quality=2,
    )


def create_large_preview(source: Path, destination: Path) -> bool:
    """派生**悬浮大图**：长边缩到 `LARGE_PREVIEW_MAX_EDGE` 的 JPEG。

    与封面的差别只在一处：尺寸。封面是 360×240，网格里只有几十像素，
    产品图的走线、缝线、logo 全看不清 —— 用户得「先看清再选」，
    所以另备一档大图，悬浮时才取。

    **原图不动**：只读原图、另写一份派生。原图是 9MB 的 PNG，
    直接给前端就是「悬停一次拉 9MB」；缩到 1280 长边后是几百 KB。

    视频抽代表帧（避开片头空白帧），与封面同口径；音频 / 文本没有画面，
    返回 False 让调用方明确说「这张没有预览」。
    """
    if destination.exists():
        return True
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            with Image.open(source) as image:
                image.thumbnail((LARGE_PREVIEW_MAX_EDGE, LARGE_PREVIEW_MAX_EDGE))
                # 原图可能是 RGBA / P 模式：直接存 JPEG 会抛「cannot write mode RGBA」。
                image.convert("RGB").save(
                    destination, format="JPEG", quality=LARGE_PREVIEW_QUALITY
                )
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
            # 与 `create_preview` 同口径：派生失败是「这张素材坏了」，
            # 不是服务端故障。抛出去会让取件端点变成 500。
            return False
        return True
    return _pick_video_cover_frame(
        source,
        destination,
        vf=(
            f"scale=w='min({LARGE_PREVIEW_MAX_EDGE},iw)'"
            f":h='min({LARGE_PREVIEW_MAX_EDGE},ih)'"
            ":force_original_aspect_ratio=decrease"
        ),
        quality=3,
    )


def create_browser_preview(source: Path, destination: Path) -> bool:
    """派生浏览器可解码的轻量预览，绝不改动原始归档文件。

    归档原片可能是 HEVC Main10 或 H.264 High10（10-bit），Chrome/Edge 的
    <video> 无法解码；统一转成 H.264 8-bit + AAC、moov 前置的高清预览，
    同时避免悬停预览下载 10–24MB 原始视频。
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.stem}.{uuid.uuid4().hex}.tmp.mp4")
    try:
        result = subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(source),
                "-vf",
                "scale=w='min(1920,iw)':h='min(1920,ih)':"
                "force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-profile:v",
                "main",
                "-crf",
                "20",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-movflags",
                "+faststart",
                str(temporary),
            ],
            capture_output=True,
            timeout=180,
        )
        if result.returncode != 0 or not temporary.is_file():
            return False
        temporary.replace(destination)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        temporary.unlink(missing_ok=True)


class MediaProbeError(RuntimeError):
    """媒体处理失败（例如视频截帧）；调用方按业务错误转成 400 / PipelineError。"""


def extract_frame(
    video: Path,
    time_sec: float,
    target: Path,
    *,
    max_edge: int = 1280,
    timeout: float = 30.0,
) -> bytes:
    """从视频的 `time_sec` 抽一帧 JPEG，返回字节；越界时用 `-sseof -0.2` 兜底。

    先按 `-ss` 精确定位；若 ffmpeg 没有产出（时间点超出时长 / 容器尾部无帧），
    再尝试从头定位到结尾前 0.2 秒，保证「尾帧」快捷在边界上也能出图。
    任何失败都抛 `MediaProbeError`（带 ffmpeg 最后一行错误，供上层转成可读文案）。
    """
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    scale = f"scale='min({max_edge},iw)':-2"
    # 第一轮按给定时间点；第二轮兜底取结尾前 0.2 秒（尾帧快捷可能正好卡在边界）。
    seeks: tuple[list[str], ...] = (
        ["-ss", f"{max(0.0, time_sec):.3f}"],
        ["-sseof", "-0.2"],
    )
    last_error = "帧提取失败"
    for seek in seeks:
        target.unlink(missing_ok=True)
        command = [
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            *seek,
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            scale,
            "-q:v",
            "2",
            str(target),
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=timeout
            )
        except subprocess.TimeoutExpired as exc:
            raise MediaProbeError("帧提取超时") from exc
        except OSError as exc:
            raise MediaProbeError(f"帧提取失败：{exc}") from exc
        if result.returncode == 0 and target.is_file():
            data = target.read_bytes()
            if data:
                return data
        tail = (result.stderr or "").strip().splitlines()[-1:]
        if tail:
            last_error = tail[0][:300]
    raise MediaProbeError(last_error or "帧提取失败")
