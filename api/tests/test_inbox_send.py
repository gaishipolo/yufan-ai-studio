"""站内信发布：inbox:send 权限、选人目录（搜索/角色筛选）、发送校验与飞书加急。"""

from __future__ import annotations

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from identity_support import make_user, with_pages

INBOX = "/api/v1/inbox"


def _message_ids(client: TestClient, headers: dict[str, str]) -> list[str]:
    resp = client.get(f"{INBOX}/messages", headers=headers, params={"pageSize": 100})
    assert resp.status_code == 200, resp.text
    return [item["id"] for item in resp.json()["data"]["items"]]


def test_send_requires_inbox_send_permission(client: TestClient) -> None:
    admin = admin_headers(client)
    # editor 有 page:inbox / inbox:read，但没有 inbox:send
    editor = login(client, "editor", "editor@12345")
    payload = {"recipientIds": ["u_001"], "title": f"无权限-{suffix()}"}
    assert client.post(f"{INBOX}/messages", json=payload, headers=editor).status_code == 403
    assert client.get(f"{INBOX}/recipients", headers=editor).status_code == 403
    assert client.get(f"{INBOX}/recipient-roles", headers=editor).status_code == 403

    # 显式授予 inbox:send（with_pages 自动补 page:inbox）后可以发布
    _user, headers, _role = make_user(
        client, admin, f"send{suffix()}", with_pages(["inbox:read", "inbox:send"])
    )
    ok = client.post(f"{INBOX}/messages", json=payload, headers=headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["delivered"] == 1


def test_send_message_delivers_direct_message(client: TestClient) -> None:
    admin = admin_headers(client)
    a_user, a_headers, _ = make_user(
        client, admin, f"ra{suffix()}", with_pages(["inbox:read"])
    )
    b_user, b_headers, _ = make_user(
        client, admin, f"rb{suffix()}", with_pages(["inbox:read"])
    )
    a_id, b_id = a_user["id"], b_user["id"]
    me = client.get("/api/v1/identity/me", headers=admin).json()["data"]
    title = f"开会通知-{suffix()}"
    resp = client.post(
        f"{INBOX}/messages",
        json={
            "recipientIds": [a_id, a_id, b_id],
            "title": title,
            "body": "明天下午三点开会",
        },
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["delivered"] == 2
    assert data["feishuUrgent"] is None
    message_id = data["messageId"]

    a_msgs = client.get(
        f"{INBOX}/messages", headers=a_headers, params={"pageSize": 100}
    ).json()["data"]["items"]
    hit = [m for m in a_msgs if m["id"] == message_id]
    assert len(hit) == 1
    assert hit[0]["kind"] == "direct"
    assert hit[0]["senderId"] == "u_001"
    assert hit[0]["senderName"] == me["displayName"]
    assert hit[0]["title"] == title
    assert hit[0]["body"] == "明天下午三点开会"
    assert hit[0]["source"] == "workbench"
    assert hit[0]["readAt"] is None
    assert message_id in _message_ids(client, b_headers)


def test_send_validates_payload_and_recipients(client: TestClient) -> None:
    admin = admin_headers(client)
    empty = client.post(
        f"{INBOX}/messages", json={"recipientIds": [], "title": "x"}, headers=admin
    )
    assert empty.status_code == 422
    blank_title = client.post(
        f"{INBOX}/messages",
        json={"recipientIds": ["u_001"], "title": "   "},
        headers=admin,
    )
    assert blank_title.status_code == 422

    unknown = client.post(
        f"{INBOX}/messages",
        json={"recipientIds": ["u_not_exists"], "title": "x"},
        headers=admin,
    )
    assert unknown.status_code == 400

    user, _headers, _role = make_user(
        client, admin, f"off{suffix()}", with_pages(["inbox:read"])
    )
    user_id = user["id"]
    assert client.delete(f"/api/v1/identity/users/{user_id}", headers=admin).status_code == 200
    inactive = client.post(
        f"{INBOX}/messages",
        json={"recipientIds": [user_id], "title": "x"},
        headers=admin,
    )
    assert inactive.status_code == 400


def test_send_with_feishu_urgent_channel(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra import feishu

    admin = admin_headers(client)
    bound_user, bound_headers, _ = make_user(
        client, admin, f"fu{suffix()}", with_pages(["inbox:read"])
    )
    plain_user, _plain_headers, _ = make_user(
        client, admin, f"fn{suffix()}", with_pages(["inbox:read"])
    )
    bound_id, plain_id = bound_user["id"], plain_user["id"]
    open_id = f"ou_{suffix()}"
    patched = client.patch(
        f"/api/v1/identity/users/{bound_id}",
        json={"feishuOpenId": open_id, "feishuName": "飞书接收人"},
        headers=admin,
    )
    assert patched.status_code == 200, patched.text

    calls: dict[str, list[tuple[str, ...]]] = {"send": [], "urgent": []}

    async def fake_send(*, receive_id: str, text: str, receive_id_type: str = "open_id") -> str:
        calls["send"].append((receive_id, text))
        return "om_manual_1"

    async def fake_urgent(*, message_id: str, user_id: str, user_id_type: str = "open_id") -> None:
        calls["urgent"].append((message_id, user_id))

    monkeypatch.setattr(feishu, "send_text", fake_send)
    monkeypatch.setattr(feishu, "urgent_app", fake_urgent)

    title = f"加急发布-{suffix()}"
    resp = client.post(
        f"{INBOX}/messages",
        json={
            "recipientIds": [bound_id, plain_id],
            "title": title,
            "body": "请尽快处理",
            "feishuUrgent": True,
        },
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["delivered"] == 2
    urgent = data["feishuUrgent"]
    assert urgent["requested"] == 2
    assert urgent["delivered"] == 1
    assert urgent["skipped"] == 1  # plain_id 未绑定飞书
    assert urgent["failed"] == 0
    assert calls["send"][0][0] == open_id
    assert title in calls["send"][0][1]
    assert calls["urgent"] == [("om_manual_1", open_id)]
    assert data["messageId"] in _message_ids(client, bound_headers)


def test_recipients_search_role_filter_and_roles(client: TestClient) -> None:
    admin = admin_headers(client)
    code = f"find{suffix()}"
    user, _headers, role = make_user(
        client, admin, code, with_pages(["inbox:read"])
    )
    user_id = user["id"]
    display_name = f"找得到{code}"
    updated = client.patch(
        f"/api/v1/identity/users/{user_id}",
        json={"displayName": display_name, "jobRoles": ["editor"]},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text

    listed = client.get(
        f"{INBOX}/recipients", headers=admin, params={"keyword": code, "pageSize": 100}
    )
    assert listed.status_code == 200, listed.text
    hit = [item for item in listed.json()["data"]["items"] if item["id"] == user_id]
    assert len(hit) == 1
    assert hit[0]["username"] == code
    assert hit[0]["displayName"] == display_name
    assert hit[0]["jobRoles"] == ["editor"]
    assert role["name"] in hit[0]["roleNames"]

    # 按角色筛选：这个专属角色只分配给了这个用户
    filtered = client.get(
        f"{INBOX}/recipients",
        headers=admin,
        params={"roleId": role["id"], "pageSize": 100},
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["id"] for item in filtered.json()["data"]["items"]] == [user_id]

    # 停用后不再出现在选人列表
    assert client.delete(f"/api/v1/identity/users/{user_id}", headers=admin).status_code == 200
    after = client.get(f"{INBOX}/recipients", headers=admin, params={"keyword": code})
    assert all(item["id"] != user_id for item in after.json()["data"]["items"])

    roles = client.get(f"{INBOX}/recipient-roles", headers=admin)
    assert roles.status_code == 200, roles.text
    rows = roles.json()["data"]
    assert any(row["id"] == role["id"] and row["name"] == role["name"] for row in rows)
    assert any(row["code"] == "admin" for row in rows)


def test_role_with_only_inbox_send_is_gated_until_page_granted(client: TestClient) -> None:
    """按既有页面门控语义：只授接口码会被关掉，补上 page:inbox 后生效。"""
    admin = admin_headers(client)
    code = f"gate{suffix()}"
    role_resp = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": ["inbox:send"]},
        headers=admin,
    )
    assert role_resp.status_code == 201, role_resp.text
    role = role_resp.json()["data"]
    user_resp = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role["id"]],
        },
        headers=admin,
    )
    assert user_resp.status_code == 201, user_resp.text
    headers = login(client, code, "pass-12345")
    payload = {"recipientIds": ["u_001"], "title": f"门控-{suffix()}"}
    assert client.post(f"{INBOX}/messages", json=payload, headers=headers).status_code == 403

    granted = client.put(
        f"/api/v1/identity/roles/{role['id']}/permissions",
        json={"permissions": ["inbox:send", "page:inbox"]},
        headers=admin,
    )
    assert granted.status_code == 200, granted.text
    ok = client.post(f"{INBOX}/messages", json=payload, headers=headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["delivered"] == 1

