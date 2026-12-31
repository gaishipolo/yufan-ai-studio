"""用户飞书账号绑定：创建/编辑用户时的 feishuOpenId / feishuName 与唯一性冲突。"""

from __future__ import annotations

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient

API = "/api/v1/identity/users"


def _payload(name: str, **extra: object) -> dict[str, object]:
    payload: dict[str, object] = {"username": name, "password": "pass-12345"}
    payload.update(extra)
    return payload


def test_create_user_with_feishu_binding(client: TestClient) -> None:
    admin = admin_headers(client)
    name = f"fs_{suffix()}"
    open_id = f"ou_{suffix()}"
    resp = client.post(
        API,
        json=_payload(name, feishuOpenId=open_id, feishuName="张三"),
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["feishuOpenId"] == open_id
    assert data["feishuName"] == "张三"

    detail = client.get(f"{API}/{data['id']}", headers=admin).json()["data"]
    assert detail["feishuOpenId"] == open_id
    assert detail["feishuName"] == "张三"


def test_feishu_open_id_is_unique(client: TestClient) -> None:
    admin = admin_headers(client)
    open_id = f"ou_{suffix()}"
    first = client.post(
        API, json=_payload(f"fa_{suffix()}", feishuOpenId=open_id), headers=admin
    )
    assert first.status_code == 201, first.text

    second = client.post(
        API, json=_payload(f"fb_{suffix()}", feishuOpenId=open_id), headers=admin
    )
    assert second.status_code == 409
    assert second.json()["code"] == 40929

    other = client.post(API, json=_payload(f"fc_{suffix()}"), headers=admin)
    assert other.status_code == 201
    other_id = other.json()["data"]["id"]
    patch = client.patch(f"{API}/{other_id}", json={"feishuOpenId": open_id}, headers=admin)
    assert patch.status_code == 409
    assert patch.json()["code"] == 40929


def test_update_user_bind_and_clear_feishu(client: TestClient) -> None:
    admin = admin_headers(client)
    resp = client.post(API, json=_payload(f"fd_{suffix()}"), headers=admin)
    user_id = resp.json()["data"]["id"]
    open_id = f"ou_{suffix()}"

    bound = client.patch(
        f"{API}/{user_id}",
        json={"feishuOpenId": open_id, "feishuName": "李四"},
        headers=admin,
    )
    assert bound.status_code == 200, bound.text
    assert bound.json()["data"]["feishuOpenId"] == open_id
    assert bound.json()["data"]["feishuName"] == "李四"

    # 传 null 清空绑定（名字快照一起清掉）
    cleared = client.patch(f"{API}/{user_id}", json={"feishuOpenId": None}, headers=admin)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["feishuOpenId"] is None
    assert cleared.json()["data"]["feishuName"] == ""

    # 清空后同一个 open_id 可以绑定给别人
    other = client.post(API, json=_payload(f"fe_{suffix()}"), headers=admin)
    other_id = other.json()["data"]["id"]
    rebind = client.patch(f"{API}/{other_id}", json={"feishuOpenId": open_id}, headers=admin)
    assert rebind.status_code == 200, rebind.text
    assert rebind.json()["data"]["feishuOpenId"] == open_id
