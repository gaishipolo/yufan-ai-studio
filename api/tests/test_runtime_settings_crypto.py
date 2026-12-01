"""密钥加密：往返、AAD 绑定、缺主密钥拒绝。"""

from __future__ import annotations

import pytest

from core.config import get_settings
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
