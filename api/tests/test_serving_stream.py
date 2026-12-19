"""取件的第三种交法：同源流式转发（`Served.stream`）。

为什么值得单独测：`307` 与「流式转发」在纸面上都是「把字节交给浏览器」，
但前者要求**目标域**回 CORS 头——桶的 CORS 是环境配置，换部署就丢；后者同源，
不依赖任何配置。资产库的「下载 zip」与「下载原件」都走 XHR 取 blob，所以必须后者；
而缩略图是 `<img>` 直接引用，`307` 交给对象存储更省带宽，不该被顺手改掉。

这条判断写错时，界面看起来仍然是好的（能下载、图能显示），只有控制台在报
「blocked by CORS policy」——正是那种「不写成用例就没人会发现」的错。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from core.serving import Served
from infra.storage.local import LocalStorage
from modules.library.service import LibraryService


class _RemoteStorage:
    """只回答「我没有本地路径，但有字节流」，模拟 S3 驱动。"""

    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def local_path(self, key: str) -> Path | None:
        return None

    def iter_chunks(
        self, key: str, *, chunk_size: int = 1024 * 1024
    ) -> AsyncIterator[bytes]:
        async def _gen() -> AsyncIterator[bytes]:
            for start in range(0, len(self.payload), chunk_size):
                yield self.payload[start : start + chunk_size]

        return _gen()

    async def presigned_download_url(self, key: str, *, expires_in: int = 900) -> str:
        return f"https://bucket.example/{key}?sig=stub"


def test_local_storage_streams_in_chunks(tmp_path: Path) -> None:
    """分块读：`chunk_size` 要真的生效，否则「流式」等于整块读进内存。"""
    storage = LocalStorage(root=str(tmp_path), public_base="/static")
    (tmp_path / "a.bin").write_bytes(b"0123456789")

    async def collect() -> list[bytes]:
        return [chunk async for chunk in storage.iter_chunks("a.bin", chunk_size=4)]

    assert asyncio.run(collect()) == [b"0123", b"4567", b"89"]


def test_served_stream_sets_length_and_filename() -> None:
    """`Content-Length` 决定浏览器能不能显示进度；文件名决定用户存下来叫什么。"""

    async def _gen() -> AsyncIterator[bytes]:
        yield b"PK"

    response = Served.stream(
        _gen(), "application/zip", filename="产物.zip", size=2
    ).response()

    assert response.status_code == 200
    assert response.media_type == "application/zip"
    assert response.headers["content-length"] == "2"
    # 中文名按 RFC 5987 编码，浏览器保存时才不会变成一串百分号
    assert response.headers["content-disposition"].startswith(
        "attachment; filename*=utf-8''"
    )


def test_library_serve_streams_originals_and_thumbnails() -> None:
    """原文件与缩略图都同源转发（XHR 取 blob）：307 到对象存储会踩跨域 CORS。

    回归：OSS/MinIO 后端下，前端受保护封面组件用带 Bearer 的 XHR 取
    `/mixcut/assets/{id}/thumbnail`，缩略图接口回 307 到对象存储后浏览器跨域
    CORS 拦截 → 状态变 failed → 素材卡显示「无权预览」，但视频流（已 proxy）
    仍能播放。所以封面/缩略图必须和原文件一样走同源流式转发。
    """
    storage = _RemoteStorage(b"ray")
    # `_serve` 只用 storage，不碰 session
    service = LibraryService(None, storage)  # type: ignore[arg-type]

    async def run() -> tuple[Served, Served]:
        original = await service._serve(  # noqa: SLF001
            "k.jpg", "image/jpeg", proxy=True, filename="a.jpg"
        )
        thumbnail = await service._serve("k.jpg", "image/jpeg", proxy=True)  # noqa: SLF001
        return original, thumbnail

    original, thumbnail = asyncio.run(run())

    assert original.chunks is not None
    assert original.url is None
    assert original.filename == "a.jpg"

    assert thumbnail.chunks is not None
    assert thumbnail.url is None


def test_mixcut_cut_thumbnail_streams_when_storage_is_remote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """混剪成片缩略图在远端存储下也必须同源流式返回，而不是 307。"""
    from modules.mixcut import orders as mixcut_orders

    storage = _RemoteStorage(b"thumb")
    monkeypatch.setattr(mixcut_orders, "get_storage", lambda: storage)
    served = asyncio.run(
        mixcut_orders.MixcutOrderService._served_thumbnail(None, "k.jpg")  # type: ignore[arg-type]
    )
    assert served.chunks is not None
    assert served.url is None
