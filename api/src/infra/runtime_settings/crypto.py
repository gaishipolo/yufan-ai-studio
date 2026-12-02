"""runtime_settings 的密钥信封：AES-256-GCM + 主密钥派生。

密文格式 `v1:<nonce_b64>:<ciphertext_b64>`，AAD 绑定键名，防止把 A 的密文
挪到 B 行解密。主密钥来自 `CONFIG_SECRET_KEY`：32 字节 base64 直接用；
否则按 HKDF-SHA256（info=`runtime_settings.v1`）派生。缺密钥时拒绝加解密，
绝不降级明文。
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from core.config import get_settings

_VERSION = "v1"
_INFO = b"runtime_settings.v1"


class SecretKeyMissing(RuntimeError):
    """没有可用的主密钥。"""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(raw: str) -> bytes:
    return base64.b64decode(raw.encode("ascii"), validate=True)


def _master_key() -> bytes:
    secret = get_settings().config_secret_key.strip()
    if not secret:
        raise SecretKeyMissing("未配置 CONFIG_SECRET_KEY，无法加解密密钥类配置")
    try:
        decoded = _unb64(secret)
    except ValueError:
        decoded = b""
    if len(decoded) == 32:
        return decoded
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO
    ).derive(secret.encode("utf-8"))


def _aad(key: str) -> bytes:
    return f"runtime_settings:{key}".encode()


def encrypt_secret(key: str, plaintext: str) -> str:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_master_key()).encrypt(
        nonce, plaintext.encode("utf-8"), _aad(key)
    )
    return f"{_VERSION}:{_b64(nonce)}:{_b64(ciphertext)}"


def decrypt_secret(key: str, payload: str) -> str:
    # 先取主密钥再解析密文：缺密钥时的错误类型只由密钥状态决定，
    # 不会被畸形 payload 抢先变成 ValueError（运维看到「未配置主密钥」
    # 才知道该配什么，而不是去查密文格式）。
    master_key = _master_key()
    if payload.count(":") < 2:
        raise ValueError("密文格式不正确")
    version, nonce, ciphertext = payload.split(":", 2)
    if version != _VERSION:
        raise ValueError(f"不支持的密文版本：{version}")
    plaintext = AESGCM(master_key).decrypt(
        _unb64(nonce), _unb64(ciphertext), _aad(key)
    )
    return plaintext.decode("utf-8")


__all__ = ["SecretKeyMissing", "decrypt_secret", "encrypt_secret"]
