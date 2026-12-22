"""同源媒体代理：`GET {api_prefix}/media/{key}?token=...`。

给 `STORAGE_MEDIA_PROXY=true` 的部署用：对象存储只在私网时，公网页面不能直连预签名地址
（浏览器会拦下公网页面到私网地址的图片/视频请求）。这里校验 `static_token` 签发的短期签名，
再由后端从存储读字节转发；远端对象支持 HTTP Range，视频可以拖进度条，本地对象交给
`FileResponse`（本身支持 Range）。`/static` 仍保留给本地驱动的既有地址。
"""

from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

from infra import get_storage
from infra.storage.s3 import S3Storage
from infra.storage.static_token import verify_static_token

router = APIRouter()

_CACHE_HEADERS = {"Cache-Control": "private, max-age=3600"}


def _parse_range(value: str, size: int) -> tuple[int, int] | None:
    """解析单段 `Range: bytes=...`，返回闭区间 `(start, end)`；不合法返回 None。"""
    unit, _, spec = value.strip().partition("=")
    spec = spec.strip()
    if unit.lower() != "bytes" or "," in spec or "-" not in spec:
        return None
    start_text, _, end_text = spec.partition("-")
    try:
        if start_text == "":
            suffix = int(end_text)
            if suffix <= 0:
                return None
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(start_text)
            end = size - 1 if end_text == "" else int(end_text)
    except ValueError:
        return None
    if size <= 0 or start < 0 or start >= size or end < start:
        return None
    return start, min(end, size - 1)


@router.get("/media/{key:path}", include_in_schema=False)
async def read_media(
    key: str,
    token: str = "",
    range_header: str | None = Header(default=None, alias="Range"),
) -> Response:
    if not verify_static_token(key, token):
        raise HTTPException(status_code=401, detail="对象地址已过期或未授权")
    storage = get_storage()
    media_type = mimetypes.guess_type(key)[0] or "application/octet-stream"
    path = storage.local_path(key)
    if path is not None:
        if not path.is_file():
            raise HTTPException(status_code=404, detail="对象不存在")
        return FileResponse(path, media_type=media_type, headers=dict(_CACHE_HEADERS))
    if not isinstance(storage, S3Storage):
        raise HTTPException(status_code=404, detail="对象不存在")
    total = await storage.size(key)
    if total is None:
        raise HTTPException(status_code=404, detail="对象不存在")
    if range_header:
        parsed = _parse_range(range_header, total)
        if parsed is None:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
        start, end = parsed
        headers = {
            **_CACHE_HEADERS,
            "Accept-Ranges": "bytes",
            "Content-Range": f"bytes {start}-{end}/{total}",
            "Content-Length": str(end - start + 1),
        }
        return StreamingResponse(
            storage.iter_range(key, start=start, end=end),
            status_code=206,
            media_type=media_type,
            headers=headers,
        )
    headers = {
        **_CACHE_HEADERS,
        "Accept-Ranges": "bytes",
        "Content-Length": str(total),
    }
    return StreamingResponse(storage.iter_range(key), media_type=media_type, headers=headers)
