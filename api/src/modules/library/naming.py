"""资产下载文件名的扩展名兜底。

有的资产名是业务标题而不是文件名（混剪成片入库叫 `工单名-第 N 条`），存的时候
没有扩展名；打包 zip 或单文件下载时如果直接拿它当文件名，用户拿到的就是一个没有
后缀、双击打不开的文件。这里只在名字缺少扩展名时按 MIME（优先）或存储键补一个。
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

#: 常见媒体类型到扩展名。MIME 表不全时再退回 `mimetypes.guess_extension`。
_MIME_EXT = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
}
#: 只有以字母开头的短后缀才算真扩展名；`v1.2 成片`、`合集.2024` 不算。
_HAS_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")
_KEY_EXT = re.compile(r"\.[A-Za-z0-9]{1,8}$")


def ensure_file_extension(name: str, *, mime_type: str = "", storage_key: str = "") -> str:
    """名字末尾没有扩展名时，按 MIME（优先）或存储键补一个。"""
    cleaned = (name or "").strip()
    if not cleaned or _HAS_EXT.search(cleaned):
        return cleaned
    mime = (mime_type or "").split(";")[0].strip().lower()
    ext = _MIME_EXT.get(mime, "")
    if not ext and mime:
        ext = mimetypes.guess_extension(mime) or ""
    if not ext:
        key_suffix = Path(storage_key or "").suffix
        if _KEY_EXT.fullmatch(key_suffix):
            ext = key_suffix.lower()
    return f"{cleaned}{ext}"
