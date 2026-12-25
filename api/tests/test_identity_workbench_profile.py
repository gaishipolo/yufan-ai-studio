"""个人资料里的 AI 工作台账号（作用于当前用户，密码加密存储、不回显；地址是全局配置）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.config import get_settings

API = "/api/v1"


def _clear(client: TestClient) -> None:
    res = client.patch(
        API + "/identity/me",
        json={"workbenchUsername": "", "workbenchPassword": ""},
    )
    assert res.status_code == 200, res.text


def test_workbench_profile_fields_saved_encrypted_and_not_echoed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    try:
        res = client.patch(
            API + "/identity/me",
            json={
                "workbenchUsername": " wb_user ",
                "workbenchPassword": "wb-secret-pw",
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()["data"]
        assert data["workbenchUsername"] == "wb_user"
        assert data["workbenchPasswordSet"] is True
        # 密码不回显；个人资料不再有地址字段
        assert "workbenchPassword" not in data
        assert "workbenchBaseUrl" not in data
        assert "wb-secret-pw" not in res.text

        me = client.get(API + "/identity/me").json()["data"]
        assert me["workbenchUsername"] == "wb_user"
        assert me["workbenchPasswordSet"] is True
        assert "workbenchBaseUrl" not in me

        # 密码留空（不传）= 不改；只改账号
        res = client.patch(
            API + "/identity/me",
            json={"workbenchUsername": "wb_user2"},
        )
        assert res.status_code == 200, res.text
        data = res.json()["data"]
        assert data["workbenchUsername"] == "wb_user2"
        assert data["workbenchPasswordSet"] is True
    finally:
        _clear(client)


def test_workbench_profile_rejects_incomplete_config_and_can_clear(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    try:
        # 只填账号、没填密码（且未保存过密码）→ 不完整
        incomplete = client.patch(
            API + "/identity/me",
            json={"workbenchUsername": "wb_user"},
        )
        assert incomplete.status_code == 400, incomplete.text
        assert "AI 工作台账号配置不完整" in incomplete.json()["message"]

        # 只填密码、没填账号 → 同样不完整
        password_only = client.patch(
            API + "/identity/me",
            json={"workbenchPassword": "wb-secret-pw"},
        )
        assert password_only.status_code == 400, password_only.text
        assert "AI 工作台账号配置不完整" in password_only.json()["message"]

        # 保存完整配置后清空账号 → 密码一起清掉
        saved = client.patch(
            API + "/identity/me",
            json={"workbenchUsername": "wb_user", "workbenchPassword": "wb-secret-pw"},
        )
        assert saved.status_code == 200, saved.text
        cleared = client.patch(API + "/identity/me", json={"workbenchUsername": ""})
        assert cleared.status_code == 200, cleared.text
        me = client.get(API + "/identity/me").json()["data"]
        assert me["workbenchUsername"] == ""
        assert me["workbenchPasswordSet"] is False
    finally:
        _clear(client)
