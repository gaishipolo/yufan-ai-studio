"""密钥加密：往返、AAD 绑定、缺主密钥拒绝。"""

from __future__ import annotations

import base64
import os

import pytest

from core.config import get_settings
from infra.runtime_settings import poll_interval_seconds
from infra.runtime_settings.crypto import (
    SecretKeyMissing,
    decrypt_secret,
    encrypt_secret,
)


def _set_key(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", value)


def test_roundtrip_and_format(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch, "test-master-key")
    payload = encrypt_secret("AGNES_API_KEY", "sk-123456")
    assert payload.startswith("v1:")
    assert "sk-123456" not in payload
    assert decrypt_secret("AGNES_API_KEY", payload) == "sk-123456"


def test_ciphertext_is_bound_to_key_name(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch, "test-master-key")
    payload = encrypt_secret("AGNES_API_KEY", "sk-123456")
    # 断言「解不开」而不是某个具体异常：AAD/密钥任一不匹配都该失败，
    # 绑定的是键名与密文的对应关系，不该锁死在不等于本测试意图的异常类上。
    with pytest.raises(Exception):  # noqa: B017
        decrypt_secret("GRSAI_API_KEY", payload)


def test_missing_master_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch, "")
    with pytest.raises(SecretKeyMissing):
        encrypt_secret("AGNES_API_KEY", "sk-123456")


def test_roundtrip_with_raw_base64_master_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """32 字节 base64 的主密钥走「直接当密钥」分支，不经 HKDF。"""
    _set_key(monkeypatch, base64.b64encode(os.urandom(32)).decode())
    payload = encrypt_secret("AGNES_API_KEY", "sk-123456")
    assert decrypt_secret("AGNES_API_KEY", payload) == "sk-123456"


def test_missing_master_key_wins_over_malformed_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缺主密钥时，即使密文畸形也必须报 SecretKeyMissing 而非 ValueError。"""
    _set_key(monkeypatch, "")
    with pytest.raises(SecretKeyMissing):
        decrypt_secret("AGNES_API_KEY", "not-a-valid-payload")


def test_malformed_payload_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """有主密钥但密文缺段时给出可读的格式错误，而不是解包异常。"""
    _set_key(monkeypatch, "test-master-key")
    with pytest.raises(ValueError, match="密文格式不正确"):
        decrypt_secret("AGNES_API_KEY", "v1:only-two-parts")


def test_poll_interval_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """轮询间隔被夹到 0.2 秒下限；配置更大时原样返回。"""
    monkeypatch.setattr(get_settings(), "config_cache_ttl_seconds", 0)
    assert poll_interval_seconds() == pytest.approx(0.2)
    monkeypatch.setattr(get_settings(), "config_cache_ttl_seconds", 5)
    assert poll_interval_seconds() == pytest.approx(5)
