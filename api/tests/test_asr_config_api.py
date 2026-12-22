"""语音识别配置页 REST：写库、脱敏、降级链与错误码映射。"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import reset_resolver

_CONFIG = {
    "model": "asr-1.0",
    "mode": "sync",
    "url": "https://api.minimax.example/v1/speech_to_text",
    "contentType": "multipart",
    "formFields": {"model": "{{model}}", "response_format": "verbose_json"},
    "fileField": "file",
    "textPath": "text",
    "segmentsPath": "segments",
    "timeUnit": "sec",
}
_SAVE = {"name": "minimax", "apiKey": "sk-123456", "config": _CONFIG}


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    for key in list(os.environ):
        if key.startswith("ASR_"):
            monkeypatch.delenv(key, raising=False)
    await _wipe()
    reset_resolver()
    yield
    await _wipe()
    reset_resolver()


def test_保存后读回且密钥脱敏(client: TestClient, api: str) -> None:
    response = client.put(f"{api}/asr-config/providers", json=_SAVE)
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert saved["name"] == "minimax"
    assert saved["source"] == "database"
    assert saved["apiKeyConfigured"] is True
    assert saved["apiKeyMasked"] == "sk***56"
    assert saved["config"]["contentType"] == "multipart"
    assert saved["config"]["formFields"]["model"] == "{{model}}"
    assert saved["available"] is True
    assert "sk-123456" not in response.text

    listed = client.get(f"{api}/asr-config/providers")
    assert listed.status_code == 200, listed.text
    data = listed.json()["data"]
    assert [p["name"] for p in data["providers"]] == ["minimax"]
    assert "sk-123456" not in listed.text
    # 没有配置链时沿用默认的本地供应商
    assert data["chain"] == ["local"]
    assert "local" in data


def test_降级链保存与删除供应商时自动摘除(client: TestClient, api: str) -> None:
    assert client.put(f"{api}/asr-config/providers", json=_SAVE).status_code == 200
    chain = client.put(
        f"{api}/asr-config/chain", json={"providers": ["minimax", "local"]}
    )
    assert chain.status_code == 200, chain.text
    data = chain.json()["data"]
    assert data["chain"] == ["minimax", "local"]
    assert data["status"]["provider"] == "minimax"
    assert data["status"]["available"] is True

    # 只传云端或把 local 放前面，结果都把 local 收尾做最终兜底
    auto = client.put(f"{api}/asr-config/chain", json={"providers": ["minimax"]})
    assert auto.status_code == 200, auto.text
    assert auto.json()["data"]["chain"] == ["minimax", "local"]
    reordered = client.put(
        f"{api}/asr-config/chain", json={"providers": ["local", "minimax"]}
    )
    assert reordered.status_code == 200, reordered.text
    assert reordered.json()["data"]["chain"] == ["minimax", "local"]

    # 链里有没配置过的供应商：400
    bad = client.put(f"{api}/asr-config/chain", json={"providers": ["ghost"]})
    assert bad.status_code == 400, bad.text
    assert "还没有配置" in bad.json()["message"]

    deleted = client.delete(f"{api}/asr-config/providers/minimax")
    assert deleted.status_code == 200, deleted.text
    after = deleted.json()["data"]
    assert after["providers"] == []
    assert after["chain"] == ["local"]


def test_更新时留空密钥不覆盖已有密钥(client: TestClient, api: str) -> None:
    first = client.put(f"{api}/asr-config/providers", json=_SAVE)
    assert first.status_code == 200
    second = client.put(
        f"{api}/asr-config/providers",
        json={"name": "minimax", "apiKey": "", "config": {**_CONFIG, "model": "asr-1.0-pro"}},
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["apiKeyMasked"] == "sk***56"
    assert data["config"]["model"] == "asr-1.0-pro"


def test_坏配置返回400且不落库(client: TestClient, api: str) -> None:
    bad = client.put(
        f"{api}/asr-config/providers",
        json={"name": "minimax", "apiKey": "sk-1", "config": {**_CONFIG, "url": "ftp://x"}},
    )
    assert bad.status_code == 400, bad.text
    assert "http" in bad.json()["message"]
    listed = client.get(f"{api}/asr-config/providers")
    assert listed.json()["data"]["providers"] == []

    reserved = client.put(
        f"{api}/asr-config/providers", json={**_SAVE, "name": "local"}
    )
    assert reserved.status_code == 400, reserved.text
    assert "保留名" in reserved.json()["message"]


def test_删除不存在的供应商是400(client: TestClient, api: str) -> None:
    response = client.delete(f"{api}/asr-config/providers/ghost")
    assert response.status_code == 400, response.text
    assert "不存在" in response.json()["message"]
