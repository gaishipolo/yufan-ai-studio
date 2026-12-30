"""参考图超 6MB 自动压缩（受理期，2026-12-30）。

生产实测：模板帧候选引用素材库 8MB 原图，任务落库后每次都在 worker 里报
「参考素材超过 6MB」失败（同一用户 34 次）。现在受理期会压出一份 ≤ 上限的派生
JPEG 副本，原素材不动；这里钉住压缩器、对象存储副本与「小图原样返回」。
"""

from __future__ import annotations

import io
import os
from uuid import uuid4

import pytest
from PIL import Image

from core.exceptions import BadRequest
from infra import get_storage
from modules.image.reference_fit import (
    COMPRESSED_PREFIX,
    compress_image_bytes,
    ensure_reference_within_limit,
)

_LIMIT = 20 * 1024


def _noise_png(size: tuple[int, int] = (220, 220)) -> bytes:
    raw = os.urandom(size[0] * size[1] * 3)
    buffer = io.BytesIO()
    Image.frombytes("RGB", size, raw).save(buffer, format="PNG")
    return buffer.getvalue()


def test_compress_image_bytes_fits_under_limit_as_jpeg() -> None:
    original = _noise_png()
    assert len(original) > _LIMIT, "前提：测试图必须真的超限"

    compressed = compress_image_bytes(original, max_bytes=_LIMIT)

    assert len(compressed) <= _LIMIT
    with Image.open(io.BytesIO(compressed)) as image:
        assert image.format == "JPEG"


def test_compress_image_bytes_flattens_alpha_on_white() -> None:
    """透明 PNG 铺白底再压，不能把透明区压成黑块（参考图内容就变了）。"""
    buffer = io.BytesIO()
    Image.new("RGBA", (64, 64), (255, 0, 0, 0)).save(buffer, format="PNG")
    compressed = compress_image_bytes(buffer.getvalue(), max_bytes=50 * 1024)
    with Image.open(io.BytesIO(compressed)) as image:
        assert image.format == "JPEG"
        pixel = image.convert("RGB").getpixel((32, 32))
    assert min(pixel) >= 200, f"透明区应铺白，实际 {pixel}"


def test_compress_image_bytes_rejects_broken_bytes() -> None:
    with pytest.raises(BadRequest, match="参考图"):
        compress_image_bytes(b"not an image at all" * 100, max_bytes=_LIMIT)


def test_compress_image_bytes_applies_exif_orientation() -> None:
    """手机竖拍图（EXIF Orientation=6）：重编码后像素要转正，不能丢方向。"""
    buffer = io.BytesIO()
    image = Image.new("RGB", (60, 30), (255, 0, 0))
    exif = image.getexif()
    exif[0x0112] = 6
    image.save(buffer, format="JPEG", exif=exif)
    compressed = compress_image_bytes(buffer.getvalue(), max_bytes=50 * 1024)
    with Image.open(io.BytesIO(compressed)) as out:
        assert out.size == (30, 60)
        assert out.getexif().get(0x0112) in (None, 1)


async def test_oversized_reference_gets_a_compressed_copy_in_storage() -> None:
    storage = get_storage()
    raw = _noise_png()
    source_key = f"tests/oversized-{uuid4().hex}.png"
    await storage.put(source_key, raw, "image/png")

    new_key, mime = await ensure_reference_within_limit(source_key, "image/png", limit=_LIMIT)

    assert new_key != source_key
    assert new_key.startswith(f"{COMPRESSED_PREFIX}/")
    assert new_key.endswith(".jpg")
    assert mime == "image/jpeg"
    stored = await storage.get(new_key)
    assert len(stored) <= _LIMIT
    with Image.open(io.BytesIO(stored)) as image:
        assert image.format == "JPEG"
    # 原素材没被改动
    assert await storage.get(source_key) == raw
    # 同一张图重复判断命中缓存/同一 key（不重复写对象）
    again_key, again_mime = await ensure_reference_within_limit(
        source_key, "image/png", limit=_LIMIT
    )
    assert (again_key, again_mime) == (new_key, mime)


async def test_small_reference_is_returned_unchanged() -> None:
    storage = get_storage()
    key = f"tests/small-{uuid4().hex}.png"
    await storage.put(key, b"tiny", "image/png")

    assert await ensure_reference_within_limit(key, "image/png", limit=_LIMIT) == (
        key,
        "image/png",
    )


async def test_missing_reference_is_left_for_the_downstream_to_report() -> None:
    """对象读不到不在这里抛 502：原样返回，交给下游按原有语义报错。"""
    key = f"tests/missing-{uuid4().hex}.png"
    assert await ensure_reference_within_limit(key, "image/png", limit=_LIMIT) == (
        key,
        "image/png",
    )
