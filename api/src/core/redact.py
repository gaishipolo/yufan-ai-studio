"""错误消息脱敏：去掉签名 URL、Bearer / 密钥编号等敏感片段并截断。

Phase 6.1 / 6.4：ASR、下载、适配器等外调失败信息落库、回显、日志前统一走这里。
"""

from __future__ import annotations

import re
from typing import Any

_URL_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")
_KEY_VALUE_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|secret|signature|sig|x-amz-signature|x-amz-credential)"
    r"\s*[=:]\s*[^\s&\"'<>]+"
)
_TOKEN_RE = re.compile(r"\b(sk|ak|key|token|secret)[_-][A-Za-z0-9_-]{8,}\b", re.IGNORECASE)


def redact_text(value: Any, limit: int = 300) -> str:
    """把任意错误文本脱敏后截断到 limit 字。"""
    text = str(value or "").strip()
    if not text:
        return ""
    text = _URL_RE.sub("[URL]", text)
    text = _BEARER_RE.sub(r"\1 [REDACTED]", text)
    text = _KEY_VALUE_RE.sub(r"\1=[REDACTED]", text)
    text = _TOKEN_RE.sub("[REDACTED]", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[: max(1, int(limit))]
