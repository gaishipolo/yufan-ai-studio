"""用户岗位字段 jobRoles：创建/编辑/清空与取值校验。"""

from __future__ import annotations

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient

USERS = "/api/v1/identity/users"


def test_user_job_roles_create_update_clear(client: TestClient) -> None:
    admin = admin_headers(client)
    name = f"jr_{suffix()}"
    resp = client.post(
        USERS,
        json={"username": name, "password": "pass-12345", "jobRoles": ["supervisor", "director"]},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["jobRoles"] == ["supervisor", "director"]
    user_id = data["id"]

    updated = client.patch(
        f"{USERS}/{user_id}", json={"jobRoles": ["editor", "aigc"]}, headers=admin
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["jobRoles"] == ["editor", "aigc"]

    cleared = client.patch(f"{USERS}/{user_id}", json={"jobRoles": None}, headers=admin)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["jobRoles"] == []

    bad = client.patch(f"{USERS}/{user_id}", json={"jobRoles": ["boss"]}, headers=admin)
    assert bad.status_code == 422
