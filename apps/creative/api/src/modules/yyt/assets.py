"""柚柚兔成片素材缓存：视频 / 封面首次拉取后落对象存储，后续直接读缓存。

- 缓存记录表 `yyt_video_assets`（按 video_id 一行），保存对象存储 key、大小、源相对路径；
  源路径变化（换版本/换文件）时视为未命中，重新拉取并覆盖 key。
- 上游来源仍是只读的 yyt 模块（`open_material_video` / `fetch_material_cover`），
  本项目只把拉回来的字节存进自己的对象存储（S3/MinIO 或本地盘）。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from core.ports.teardown_reports import lookup_teardown_reports
from db.base import utcnow
from infra import get_storage
from infra.storage.base import ObjectStorage, StorageError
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


async def _teardown_video_keys(video_id: str) -> list[str]:
    """拆解库该成片已入库的存储 key（优先浏览器可播放副本，再原片）。"""
    refs = await lookup_teardown_reports([video_id])
    ref = refs.get(video_id)
    if ref is None:
        return []
    keys: list[str] = []
    for key in (ref.playback_key, ref.storage_key):
        if key and key not in keys:
            keys.append(key)
    return keys


async def _teardown_cover_key(video_id: str) -> str:
    """拆解库该成片已入库的封面 key（没有拆解或未登记封面时为空串）。"""
    refs = await lookup_teardown_reports([video_id])
    ref = refs.get(video_id)
    return ref.cover_key if ref is not None else ""


def _stat_size(path: Path) -> int | None:
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


async def _stored_object_size(storage: ObjectStorage, key: str) -> int | None:
    """探测对象存储里已有对象的大小；不存在或探测失败返回 None（不加载整份字节）。

    拆解库已入库的素材直接复用原对象，不再复制一份到本系统缓存；流式转发需要
    知道长度，所以只做一次元数据探测（本地盘 stat / S3 HEAD）。
    """
    try:
        local = storage.local_path(key)
    except StorageError:
        local = None
    if local is not None:
        return await asyncio.to_thread(_stat_size, local)
    size_fn = getattr(storage, "size", None)
    if not callable(size_fn):
        return None
    try:
        size = await size_fn(key)
    except StorageError:
        return None
    return int(size) if isinstance(size, int) else None


async def ensure_video_asset(session: AsyncSession, video_id: str) -> CachedAsset:
    """返回该成片视频对应的对象（优先复用，不重复存两份）。

    顺序：本系统缓存命中 → 拆解库已入库的原片/播放副本（直接返回拆解库对象 key，
    不复制到本系统缓存、不写 `yyt_video_assets`）→ 都没有才从柚柚兔下载，
    拿到字节后写入本系统对象存储并记 `yyt_video_assets`。
    """
    dim = await session.get(m.YytVideoDim, video_id)
    source = dim.video_path if dim is not None else ""
    asset = await session.get(m.YytVideoAsset, video_id)
    if (
        asset is not None
        and asset.video_key
        and (not source or asset.video_source_path == source)
    ):
        return CachedAsset(
            key=asset.video_key,
            size=asset.video_size,
            mime=_mime(source or asset.video_key, _VIDEO_MIME, "video/mp4"),
        )

    teardown_keys = await _teardown_video_keys(video_id)
    if dim is None and not teardown_keys:
        raise NotFound("该成片没有可用视频")

    storage = get_storage()
    for teardown_key in teardown_keys:
        size = await _stored_object_size(storage, teardown_key)
        if size is not None and 0 < size <= MAX_VIDEO_BYTES:
            return CachedAsset(
                key=teardown_key,
                size=size,
                mime=_mime(teardown_key, _VIDEO_MIME, "video/mp4"),
            )

    if not source:
        raise NotFound("该成片没有可用视频")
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

    mime = _mime(source, _VIDEO_MIME, "video/mp4")
    suffix = _suffix(source, _VIDEO_MIME, ".mp4")
    key = _cache_key("video", video_id, source, suffix)
    await storage.put(key, data, content_type=mime)
    asset = await _load_or_create(session, video_id)
    asset.video_source_path = source
    asset.video_key = key
    asset.video_size = len(data)
    asset.cached_at = utcnow()
    await session.commit()
    return CachedAsset(key=key, size=len(data), mime=mime)


async def ensure_cover_asset(session: AsyncSession, video_id: str) -> CachedAsset:
    """返回该成片封面对象；优先复用拆解库已有封面，否则拉取一次并落对象存储。"""
    dim = await session.get(m.YytVideoDim, video_id)
    source = dim.cover_path if dim is not None else ""
    asset = await session.get(m.YytVideoAsset, video_id)
    mime = _mime(source, _COVER_MIME, "image/jpeg")
    if asset is not None and asset.cover_key and source and asset.cover_source_path == source:
        return CachedAsset(key=asset.cover_key, size=asset.cover_size, mime=mime)

    teardown_cover = await _teardown_cover_key(video_id)
    if teardown_cover:
        size = await _stored_object_size(get_storage(), teardown_cover)
        if size is not None and size > 0:
            return CachedAsset(
                key=teardown_cover,
                size=size,
                mime=_mime(teardown_cover, _COVER_MIME, "image/jpeg"),
            )

    if dim is None or not source:
        raise NotFound("该成片没有可用封面")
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
