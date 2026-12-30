"""参考图超限自动压缩（受理期）。

背景（2026-12-30 生产实测）：模板帧候选（`purpose=frame_candidate`）引用素材库
原图时，一张 8MB 的产品平铺图会让帧候选每次都失败——`MAX_REFERENCE_BYTES=6MB`
在 worker 的 `prepare_inline_payloads` 才报错，任务已经落库成 failed，用户也
不知道是哪张图超限（同一用户连点 34 次失败）。

所以改在**受理期**处理：超过 6MB 的参考图自动缩放 + 重编码成 ≤6MB 的派生 JPEG
副本存进对象存储，reference 快照指向副本；原素材不动，下游 pipeline 仍按
`MAX_REFERENCE_BYTES` 读，链路不用放宽上限。

副本 key 由压缩后字节的 sha256 决定（同一张图重复提交命中同一个 key，不重复写）。
放在独立前缀 `image-refs/compressed/` 下：`library.orphan.gc` 的三个前缀
（blobs / previews / downloads）按 `library_assets` 与下载任务行判断引用，
`image_jobs.reference_json` 不在它的「有引用」扫描范围内，放进去会被巡检误删。

几个边界：
- **读不到对象（缺失/存储抖动）不在这里拦**：返回原 key，让建单流程照旧，
  下游按原来的方式报「参考素材是空文件/读不到」，提交阶段不因为探测失败 502。
- **同一张图只判一次**：帧候选逐个提交，同一张 8MB 原图会被反复引用；进程内
  缓存「key + limit → 结果」，后续候选不再重复下载整张图（缓存有上限，不会
  无限增长）。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections import OrderedDict

from PIL import Image, ImageOps, UnidentifiedImageError

from core.exceptions import BadRequest
from core.logging import get_logger
from infra import get_storage
from infra.storage.base import StorageError

logger = get_logger(__name__)

__all__ = ["COMPRESSED_PREFIX", "compress_image_bytes", "ensure_reference_within_limit"]

COMPRESSED_PREFIX = "image-refs/compressed"
#: 先原尺寸逐档降质量；仍超限再逐级缩小尺寸（每次都从最高质量重试一遍）。
_QUALITIES = (90, 82, 72, 60, 45)
_SCALES = (1.0, 0.85, 0.7, 0.55, 0.4, 0.3, 0.2, 0.12)
_LIMIT_MB_DIVISOR = 1024 * 1024

#: 「判定结果」缓存：(storage_key, limit) → (产物 key, mime)。
#: 存 (storage_key, "") 表示「不超限，原样返回」，调用方自己的 mime 不被覆盖。
#: 键里有 limit：测试会 monkeypatch 不同的上限，不能串结果。
_FIT_CACHE: OrderedDict[tuple[str, int], tuple[str, str]] = OrderedDict()
_FIT_CACHE_MAX = 256
_SMALL = ("", "")


def _remember(key: tuple[str, int], value: tuple[str, str]) -> None:
    _FIT_CACHE[key] = value
    _FIT_CACHE.move_to_end(key)
    while len(_FIT_CACHE) > _FIT_CACHE_MAX:
        _FIT_CACHE.popitem(last=False)


def _flatten_rgb(image: Image.Image) -> Image.Image:
    """把任意模式的图摊平到 RGB（JPEG 不支持透明通道）。

    透明图（PNG 带 alpha / 调色板透明）铺白底再存，直接 `convert("RGB")` 会把
    透明区域变成黑块，参考图的内容就变了。
    """
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        return background
    return image.convert("RGB")


def compress_image_bytes(data: bytes, *, max_bytes: int) -> bytes:
    """把图片压成 JPEG，保证输出 ≤ `max_bytes`；压不进就抛 `BadRequest`。

    `BadRequest` 而不是 `ValueError`：解不开 / 压不进都是永久错误，重试一百次
    也一样，按 `AppError` 直接给用户明确提示，不被 runner 当「可能自愈」重试。
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            # 先按 EXIF Orientation 把像素转正：Pillow 打开时不会自动旋转，
            # 而重编码成 JPEG 时不会带上原图的 EXIF 方向，不转正参考图就歪了。
            base = _flatten_rgb(ImageOps.exif_transpose(image))
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise BadRequest(f"参考图无法自动压缩（图片读不出来）：{exc}") from exc
    except Image.DecompressionBombError as exc:  # 像素炸弹：不展开
        raise BadRequest("参考图像素过大，无法自动压缩，请换一张小一点的图") from exc

    longest = max(base.size)
    for scale in _SCALES:
        edge = max(1, int(longest * scale))
        if edge >= longest:
            candidate = base
        else:
            ratio = edge / longest
            candidate = base.resize(
                (max(1, int(base.width * ratio)), max(1, int(base.height * ratio))),
                Image.Resampling.LANCZOS,
            )
        for quality in _QUALITIES:
            buffer = io.BytesIO()
            candidate.save(buffer, format="JPEG", quality=quality, optimize=True)
            if buffer.tell() <= max_bytes:
                return buffer.getvalue()
    limit_mb = max_bytes // _LIMIT_MB_DIVISOR
    raise BadRequest(f"参考图自动压缩后仍超过 {limit_mb}MB，请换一张小一点的图或先压缩后再传")


async def ensure_reference_within_limit(
    storage_key: str,
    mime_type: str,
    *,
    limit: int,
    size_hint: int | None = None,
) -> tuple[str, str]:
    """超过 `limit` 的参考图 → 返回压缩副本的 (storage_key, mime_type)。

    - 未超限原样返回（`size_hint` 已知且 ≤ limit 时不读对象存储）；
    - 超限：压成 ≤ limit 的 JPEG 副本落到 `image-refs/compressed/`，返回新 key
      与 `image/jpeg`；同字节重复压缩命中同一个 key（sha256 命名），不重复写；
    - 对象读不到（缺失/存储抖动）：不在这里拦，原样返回交给下游原有链路报错。
    """
    if size_hint is not None and size_hint <= limit:
        return storage_key, mime_type
    cache_key = (storage_key, limit)
    cached = _FIT_CACHE.get(cache_key)
    if cached is not None:
        _FIT_CACHE.move_to_end(cache_key)
        if cached == _SMALL:
            return storage_key, mime_type
        return cached

    storage = get_storage()
    try:
        data = await storage.get(storage_key)
    except StorageError as exc:
        logger.warning("参考图大小探测失败，按原 key 继续（交由下游按原语义报错）：%s", exc)
        return storage_key, mime_type
    if len(data) <= limit:
        _remember(cache_key, _SMALL)
        return storage_key, mime_type
    compressed = await asyncio.to_thread(compress_image_bytes, data, max_bytes=limit)
    digest = hashlib.sha256(compressed).hexdigest()
    key = f"{COMPRESSED_PREFIX}/{digest[:2]}/{digest}.jpg"
    if not await storage.exists(key):
        await storage.put(key, compressed, "image/jpeg")
    result = (key, "image/jpeg")
    _remember(cache_key, result)
    return result
