"""给浏览器直接使用的对象地址。

默认沿用存储驱动自己的地址：本地驱动是 `/static/<key>?token=...`，远端驱动是预签名直链
（要求 `S3_PUBLIC_ENDPOINT` 浏览器可达）。当对象存储只在私网、页面却从公网地址/域名访问时，
浏览器会以 CORS / Private Network Access 拦截「公网页面 → 私网地址」的图片与视频请求。

开启 `STORAGE_MEDIA_PROXY` 后统一改发同源签名地址 `/api/v1/media/<key>?token=...`，
由 `api.media` 路由校验签名后从存储取字节转发：不依赖桶的 CORS 配置，也不把内网地址暴露给浏览器。
"""

from __future__ import annotations

import time
from urllib.parse import quote

from core.config import settings
from infra.storage.base import ObjectStorage
from infra.storage.static_token import issue_static_token_until

__all__ = ["browser_media_url"]

#: 签名过期时间对齐的时间桶（秒）。同一桶内同一个 key 签出的地址完全一致，
#: 前端轮询列表（如拆解库 3 秒一轮）时 <img> 的 src 不变，不会重复下载封面。
_TOKEN_BUCKET_SEC = 1800


def _stable_expiry(now: int, expires_in: int) -> int:
    """返回不早于 now + expires_in 的桶边界时间戳（同一 30 分钟桶内结果恒定）。"""
    return ((now + max(1, expires_in)) // _TOKEN_BUCKET_SEC + 1) * _TOKEN_BUCKET_SEC


async def browser_media_url(
    key: str,
    *,
    expires_in: int = 900,
    storage: ObjectStorage | None = None,
) -> str:
    """给浏览器用的对象地址：开启媒体代理时返回同源签名地址，否则返回存储驱动的预签名地址。"""
    normalized = (key or "").strip().lstrip("/")
    if not normalized:
        return ""
    if settings.storage_media_proxy:
        expires = _stable_expiry(int(time.time()), expires_in)
        token = issue_static_token_until(normalized, expires)
        return f"{settings.api_prefix}/media/{quote(normalized, safe='/')}?token={token}"
    if storage is None:
        from infra import get_storage

        storage = get_storage()
    return await storage.presigned_download_url(normalized, expires_in=expires_in)
