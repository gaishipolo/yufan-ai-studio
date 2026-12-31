"""飞书通讯录接口：infra.feishu 快照 + /identity/feishu/*（MockTransport 挡掉真实飞书）。"""

from __future__ import annotations

import httpx
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("/auth/v3/tenant_access_token/internal"):
        return httpx.Response(
            200, json={"code": 0, "tenant_access_token": "t-test", "expire": 7200}
        )
    if path == "/open-apis/contact/v3/departments/0/children":
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {"open_department_id": "od_1", "name": "内容部"},
                        {"open_department_id": "od_2", "name": "运营部"},
                    ],
                    "has_more": False,
                },
            },
        )
    if path == "/open-apis/contact/v3/departments/od_1/children":
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [{"open_department_id": "od_3", "name": "剪辑组"}],
                    "has_more": False,
                },
            },
        )
    if path.startswith("/open-apis/contact/v3/departments/") and path.endswith("/children"):
        return httpx.Response(200, json={"code": 0, "data": {"items": [], "has_more": False}})
    if path == "/open-apis/contact/v3/users/find_by_department":
        dept = request.url.params.get("department_id")
        mapping: dict[str, list[dict[str, str]]] = {
            "0": [
                {
                    "open_id": "ou_1",
                    "name": "张三",
                    "email": "zhangsan@example.com",
                    "mobile": "13800000001",
                }
            ],
            "od_1": [{"open_id": "ou_2", "name": "李四", "email": "lisi@example.com"}],
            "od_2": [{"open_id": "ou_4", "name": "赵六", "email": "zhaoliu@example.com"}],
            "od_3": [
                {"open_id": "ou_2", "name": "李四", "email": "lisi@example.com"},
                {"open_id": "ou_3", "name": "王五"},
            ],
        }
        return httpx.Response(
            200,
            json={"code": 0, "data": {"items": mapping.get(dept or "", []), "has_more": False}},
        )
    return httpx.Response(404, json={"code": 404, "msg": f"unexpected {path}"})


@pytest.fixture(autouse=True)
def _feishu_env(monkeypatch: pytest.MonkeyPatch):
    from infra import feishu

    monkeypatch.setenv("FEISHU_APP_ID", "cli_test")
    monkeypatch.setenv("FEISHU_APP_SECRET", "secret_test")
    feishu.reset_cache()
    monkeypatch.setattr(
        feishu,
        "_build_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(_handler)),
    )
    yield
    feishu.reset_cache()


def test_departments_and_users_from_snapshot(client: TestClient) -> None:
    admin = admin_headers(client)
    deps = client.get("/api/v1/identity/feishu/departments", headers=admin)
    assert deps.status_code == 200, deps.text
    by_id = {item["departmentId"]: item for item in deps.json()["data"]["items"]}
    assert by_id["0"]["parentId"] is None
    assert by_id["od_1"]["parentId"] == "0"
    assert by_id["od_3"]["parentId"] == "od_1"
    assert by_id["od_2"]["name"] == "运营部"


def test_users_keyword_search_and_department_filter(client: TestClient) -> None:
    admin = admin_headers(client)
    resp = client.get(
        "/api/v1/identity/feishu/users", headers=admin, params={"keyword": "李四"}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["openId"] == "ou_2"

    # 部门筛选含子部门：od_1 + od_3 → ou_2、ou_3
    resp = client.get(
        "/api/v1/identity/feishu/users",
        headers=admin,
        params={"departmentId": "od_1", "pageSize": 50},
    )
    data = resp.json()["data"]
    assert data["total"] == 2
    assert {item["openId"] for item in data["items"]} == {"ou_2", "ou_3"}

    # 全体成员（同一个人跨部门去重）
    resp = client.get(
        "/api/v1/identity/feishu/users", headers=admin, params={"pageSize": 50}
    )
    assert resp.json()["data"]["total"] == 4

    # 分页
    page2 = client.get(
        "/api/v1/identity/feishu/users",
        headers=admin,
        params={"page": 2, "pageSize": 1},
    )
    assert len(page2.json()["data"]["items"]) == 1
    assert page2.json()["data"]["total"] == 4


def test_feishu_directory_not_configured_returns_502(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra import feishu

    monkeypatch.delenv("FEISHU_APP_ID", raising=False)
    monkeypatch.delenv("FEISHU_APP_SECRET", raising=False)
    feishu.reset_cache()
    admin = admin_headers(client)
    resp = client.get("/api/v1/identity/feishu/departments", headers=admin)
    assert resp.status_code == 502
    assert resp.json()["code"] == 50200
