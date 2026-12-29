"""柚柚兔成片素材缓存：视频 / 封面首次拉取后落对象存储，后续直接读缓存。

- 缓存记录表 `yyt_video_assets`（按 video_id 一行），保存对象存储 key、大小、源相对路径；
  源路径变化（换版本/换文件）时视为未命中，重新拉取并覆盖 key。
- 上游来源仍是只读的 yyt 模块（`open_material_video` / `fetch_material_cover`），
  本项目只把拉回来的字节存进自己的对象存储（S3/MinIO 或本地盘）。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from db.base import utcnow
from infra import get_storage
from modules.yyt import models as m
from modules.yyt import service
from modules.yyt.errors import YytQueryFailed

#: 单条视频缓存上限（字节）；超限不缓存直接报错，避免把超大文件读进内存。
MAX_VIDEO_BYTES = 300 * 1024 * 1024
MAX_COVER_BYTES = 12 * 1024 * 1024
CACHE_HEADER = {"Cache-Control": "private, max-age=3600"}

_VIDEO_MIME = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}
_COVER_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_SAFE_ID = re.compile(r"[^0-9A-Za-z_-]+")


@dataclass(frozen=True, slots=True)
class CachedAsset:
    key: str
    size: int
    mime: str


def _safe_id(video_id: str) -> str:
    return _SAFE_ID.sub("_", video_id)[:64]


def _suffix(path: str, allowed: dict[str, str], default: str) -> str:
    suffix = Path(path).suffix.lower()
    return suffix if suffix in allowed else default


def _mime(path: str, allowed: dict[str, str], default: str) -> str:
    return allowed.get(Path(path).suffix.lower(), default)


def _cache_key(kind: str, video_id: str, source_path: str, suffix: str) -> str:
    digest = hashlib.sha1(source_path.encode("utf-8")).hexdigest()[:8]
    return f"yyt/analytics/{kind}/{_safe_id(video_id)}-{digest}{suffix}"


async def _load_or_create(session: AsyncSession, video_id: str) -> m.YytVideoAsset:
    asset = await session.get(m.YytVideoAsset, video_id)
    if asset is None:
        asset = m.YytVideoAsset(video_id=video_id)
        session.add(asset)
    return asset


async def ensure_video_asset(session: AsyncSession, video_id: str) -> CachedAsset:
    """返回该成片视频的缓存对象；未缓存或源路径变化时从柚柚兔下载一次并写入对象存储。"""
    dim = await session.get(m.YytVideoDim, video_id)
    if dim is None or not dim.video_path:
        raise NotFound("该成片没有可用视频")
    source = dim.video_path
    asset = await session.get(m.YytVideoAsset, video_id)
    mime = _mime(source, _VIDEO_MIME, "video/mp4")
    if asset is not None and asset.video_key and asset.video_source_path == source:
        return CachedAsset(key=asset.video_key, size=asset.video_size, mime=mime)

    client, resp = await service.open_material_video(source, None)
    try:
        try:
            data = await resp.aread()
        except httpx.HTTPError as exc:
            raise YytQueryFailed("视频加载失败") from exc
    finally:
        await resp.aclose()
        await client.aclose()
    if not data:
        raise YytQueryFailed("视频加载失败")
    if len(data) > MAX_VIDEO_BYTES:
        raise YytQueryFailed("视频文件过大，暂不支持缓存")

    suffix = _suffix(source, _VIDEO_MIME, ".mp4")
    key = _cache_key("video", video_id, source, suffix)
    await get_storage().put(key, data, content_type=mime)
    asset = await _load_or_create(session, video_id)
    asset.video_source_path = source
    asset.video_key = key
    asset.video_size = len(data)
    asset.cached_at = utcnow()
    await session.commit()
    return CachedAsset(key=key, size=len(data), mime=mime)


async def ensure_cover_asset(session: AsyncSession, video_id: str) -> CachedAsset:
    """返回该成片封面的缓存对象；未缓存或源路径变化时拉取一次并落对象存储。"""
    dim = await session.get(m.YytVideoDim, video_id)
    if dim is None or not dim.cover_path:
        raise NotFound("该成片没有可用封面")
    source = dim.cover_path
    asset = await session.get(m.YytVideoAsset, video_id)
    mime = _mime(source, _COVER_MIME, "image/jpeg")
    if asset is not None and asset.cover_key and asset.cover_source_path == source:
        return CachedAsset(key=asset.cover_key, size=asset.cover_size, mime=mime)

    data, media_type = await service.fetch_material_cover(source)
    if not data:
        raise YytQueryFailed("封面加载失败")
    if len(data) > MAX_COVER_BYTES:
        raise YytQueryFailed("封面文件过大")

    suffix = _suffix(source, _COVER_MIME, ".jpg")
    key = _cache_key("cover", video_id, source, suffix)
    await get_storage().put(key, data, content_type=media_type)
    asset = await _load_or_create(session, video_id)
    asset.cover_source_path = source
    asset.cover_key = key
    asset.cover_size = len(data)
    asset.cached_at = utcnow()
    await session.commit()
    return CachedAsset(key=key, size=len(data), mime=media_type)


def _resolve_range(header: str | None, size: int) -> tuple[int, int] | None:
    """解析单段 HTTP Range；无 Range 返回 None，非法/越界抛 ValueError（对应 416）。"""
    if not header:
        return None
    raw = header.strip().lower()
    if not raw.startswith("bytes=") or size <= 0:
        return None
    spec = raw[len("bytes=") :].split(",", 1)[0].strip()
    if "-" not in spec:
        raise ValueError("bad range")
    start_text, end_text = spec.split("-", 1)
    try:
        if start_text == "":
            length = int(end_text)
            if length <= 0:
                raise ValueError("bad range")
            start = max(size - length, 0)
            end = size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError as exc:
        raise ValueError("bad range") from exc
    if start < 0 or start >= size or end < start:
        raise ValueError("bad range")
    return start, min(end, size - 1)


def build_video_response(asset: CachedAsset, range_header: str | None) -> Response:
    """把缓存视频交给浏览器：本地盘直出（FileResponse 自带 Range），对象存储按需分段流式转发。"""
    storage = get_storage()
    headers = {**CACHE_HEADER, "Accept-Ranges": "bytes"}
    local = storage.local_path(asset.key)
    if local is not None:
        return FileResponse(local, media_type=asset.mime, headers=headers)
    try:
        parsed = _resolve_range(range_header, asset.size)
    except ValueError:
        return Response(
            status_code=416, headers={"Content-Range": f"bytes */{asset.size}"}
        )
    if parsed is not None:
        start, end = parsed
        iter_range = getattr(storage, "iter_range", None)
        if callable(iter_range):
            return StreamingResponse(
                iter_range(asset.key, start=start, end=end),
                status_code=206,
                media_type=asset.mime,
                headers={
                    **headers,
                    "Content-Range": f"bytes {start}-{end}/{asset.size}",
                    "Content-Length": str(end - start + 1),
                },
            )
    return StreamingResponse(
        storage.iter_chunks(asset.key),
        media_type=asset.mime,
        headers={**headers, "Content-Length": str(asset.size)},
    )


async def build_cover_response(asset: CachedAsset) -> Response:
    data = await get_storage().get(asset.key)
    return Response(content=data, media_type=asset.mime, headers=dict(CACHE_HEADER))
