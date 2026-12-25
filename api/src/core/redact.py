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


def redact_text(value: Any, limit: int = 300, *, collapse: bool = True) -> str:
    """把任意错误文本脱敏后截断到 limit 字。collapse=False 时保留换行/缩进。"""
    text = str(value or "").strip()
    if not text:
        return ""
    text = _URL_RE.sub("[URL]", text)
    text = _BEARER_RE.sub(r"\1 [REDACTED]", text)
    text = _KEY_VALUE_RE.sub(r"\1=[REDACTED]", text)
    text = _TOKEN_RE.sub("[REDACTED]", text)
    if collapse:
        text = re.sub(r"\s+", " ", text).strip()
    return text[: max(1, int(limit))]


_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(api[_-]?key|access[_-]?key|secret|token|password|passwd|credential|signature"
    r"|authorization|cookie|private[_-]?key)"
)


def redact_data(
    value: Any,
    *,
    max_str: int = 4000,
    max_items: int = 200,
    max_depth: int = 8,
) -> tuple[Any, bool, bool]:
    """递归脱敏任意 JSON 结构：去掉 URL / 凭据 / 敏感键，并限制长度、条目数与深度。

    返回 (清理后的值, 是否做过脱敏, 是否真的发生截断)。用于原始档案一类只读导出，
    避免签名链接与凭据外泄；脱敏替换本身不算截断。
    """
    redacted = False
    truncated = False

    def walk(item: Any, depth: int) -> Any:
        nonlocal redacted, truncated
        if depth > max_depth:
            truncated = True
            return "[深度截断]"
        if item is None or isinstance(item, (bool, int, float)):
            return item
        if isinstance(item, str):
            if len(item) > max_str:
                truncated = True
            cleaned = redact_text(item, max_str, collapse=False)
            if cleaned != item.strip():
                redacted = True
            return cleaned
        if isinstance(item, dict):
            out: dict[str, Any] = {}
            keys = list(item.keys())
            if len(keys) > max_items:
                keys = keys[:max_items]
                truncated = True
            for key in keys:
                name = str(key)
                if _SENSITIVE_KEY_RE.search(name):
                    out[name] = "[REDACTED]"
                    redacted = True
                    continue
                out[name] = walk(item[key], depth + 1)
            return out
        if isinstance(item, (list, tuple, set)):
            items = list(item)
            if len(items) > max_items:
                items = items[:max_items]
                truncated = True
            return [walk(each, depth + 1) for each in items]
        text = str(item)
        if len(text) > max_str:
            truncated = True
        return redact_text(text, max_str, collapse=False)

    return walk(value, 0), redacted, truncated
