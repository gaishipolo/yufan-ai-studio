"""创意库上传流辅助：抽取原始字节流并检查大小上限（上传与补片共用）。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import unquote

from fastapi import Request

from core.exceptions import BadRequest
from modules.teardown.limits import get_limits

#: 兼容旧引用；实际校验按 `get_limits().max_upload_bytes`（默认 200MB，可配）
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


def upload_meta(request: Request, x_file_name: str) -> tuple[str, str]:
    file_name = unquote(x_file_name).strip() or "upload.mp4"
    content_type = (
        (request.headers.get("content-type") or "video/mp4").split(";")[0].strip()
        or "video/mp4"
    )
    return file_name, content_type


async def save_upload_stream(
    request: Request, path: Path, *, max_bytes: int | None = None
) -> None:
    limit = max_bytes if max_bytes is not None else get_limits().max_upload_bytes
    total = 0
    with path.open("wb") as handle:
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > limit:
                raise BadRequest(f"视频文件超过 {limit // (1024 * 1024)}MB 上限")
            await asyncio.to_thread(handle.write, chunk)
    if total == 0:
        raise BadRequest("上传内容为空，请选择视频文件")
