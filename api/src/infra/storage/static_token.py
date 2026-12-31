"""本地 `/static` 的短期签名。

本地驱动没有对象存储的预签名能力，但封面/成片同样是私有字节。这里用进程
密钥给「key + 过期时间」签一个 token，URL 形如：
`/static/previews/x.jpg?token=<exp>.<hmac>`。
"""

from __future__ import annotations

import hashlib
import hmac
import time

from core.config import settings

__all__ = ["issue_static_token", "issue_static_token_until", "verify_static_token"]

_CONTEXT = "storage-static:"


def _sign(key: str, expires: int) -> str:
    message = f"{_CONTEXT}{key}\n{expires}".encode()
    return hmac.new(settings.jwt_secret.encode(), message, hashlib.sha256).hexdigest()


def issue_static_token(key: str, expires_in: int) -> str:
    expires = int(time.time()) + max(1, expires_in)
    return f"{expires}.{_sign(key, expires)}"


def issue_static_token_until(key: str, expires: int) -> str:
    """按绝对过期时间签发：同一个 key + 同一个 expires 得到完全相同的 token。

    调用方（同源媒体代理）把 expires 对齐到时间桶后，重复取列表时地址保持稳定，
    浏览器才能命中缓存，不会每次轮询都把所有封面重下一遍。
    """
    return f"{int(expires)}.{_sign(key, int(expires))}"


def verify_static_token(key: str, token: str) -> bool:
    expires_text, _, signature = token.partition(".")
    if not expires_text or not signature:
        return False
    try:
        expires = int(expires_text)
    except ValueError:
        return False
    if expires < int(time.time()):
        return False
    # compare_digest 对含非 ASCII 字符的 str 抛 TypeError（畸形 ?token= 会变成
    # 500 而不是 401）；先挡住非 ASCII，让非法签名走正常的校验失败分支（审查 P3-12）。
    if not signature.isascii():
        return False
    return hmac.compare_digest(signature, _sign(key, expires))
