"""站内信（inbox）模块：收件箱接口、服务令牌与通知注入点。

覆盖：
- `POST /inbox/notifications` 的 `X-Inbox-Service-Token` 校验（未配置 / 缺头 / 错令牌一律 403）；
- 投递后收件人可见、未读数、标记已读（幂等）、全部已读、unreadOnly 过滤、别人不可见；
- 无 `inbox:read` 的账号 403；
- `core.ports.notifications.notify_users` 走本地发送器落库（未注册时返回 0）。
"""

from __future__ import annotations

import asyncio

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from identity_support import make_user

INBOX = "/api/v1/inbox"
SERVICE_TOKEN = "inbox-test-service-token"


def _enable_service_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import settings

    monkeypatch.setattr(settings, "inbox_service_token", SERVICE_TOKEN)


def _notify(client: TestClient, **overrides: object):
    payload: dict[str, object] = {
        "recipientIds": ["u_001"],
        "title": f"通知-{suffix()}",
        "body": "正文",
        "source": "workbench",
    }
    payload.update(overrides)
    return client.post(
        f"{INBOX}/notifications",
        json=payload,
        headers={"X-Inbox-Service-Token": SERVICE_TOKEN},
    )


def _messages(client: TestClient, headers: dict[str, str], **params: object) -> list[dict]:
    resp = client.get(f"{INBOX}/messages", headers=headers, params={"pageSize": 100, **params})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["items"]


def test_notifications_reject_without_valid_service_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = {"recipientIds": ["u_001"], "title": "无令牌"}
    # 未配置 INBOX_SERVICE_TOKEN：fail-closed，一律拒绝
    resp = client.post(f"{INBOX}/notifications", json=body)
    assert resp.status_code == 403

    _enable_service_token(monkeypatch)
    assert client.post(f"{INBOX}/notifications", json=body).status_code == 403
    resp = client.post(
        f"{INBOX}/notifications",
        json=body,
        headers={"X-Inbox-Service-Token": "wrong-token"},
    )
    assert resp.status_code == 403


def test_service_notification_lands_in_recipient_inbox(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_service_token(monkeypatch)
    title = f"系统通知-{suffix()}"
    # 重复的 recipientId 自动去重
    resp = _notify(client, recipientIds=["u_002", "u_002", "u_003"], title=title)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["delivered"] == 2
    message_id = data["messageId"]

    editor = login(client, "editor", "editor@12345")
    hit = [m for m in _messages(client, editor) if m["id"] == message_id]
    assert len(hit) == 1
    assert hit[0]["title"] == title
    assert hit[0]["source"] == "workbench"
    assert hit[0]["readAt"] is None

    # 同一条也在 viewer 的收件箱里（同一条消息按收件人分发）
    viewer = login(client, "viewer", "viewer@12345")
    assert any(m["id"] == message_id for m in _messages(client, viewer))

    # 没被投递的人（admin=u_001）看不到
    admin = admin_headers(client)
    assert all(m["id"] != message_id for m in _messages(client, admin))


def test_mark_read_unread_count_and_mark_all(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_service_token(monkeypatch)
    admin = admin_headers(client)
    # 先清掉 admin 的未读，方便精确断言
    client.post(f"{INBOX}/messages/read-all", headers=admin)
    assert client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]["count"] == 0

    first = _notify(client, recipientIds=["u_001"], title=f"未读一-{suffix()}").json()["data"][
        "messageId"
    ]
    _notify(client, recipientIds=["u_001"], title=f"未读二-{suffix()}")
    assert client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]["count"] == 2

    # unreadOnly 过滤
    unread = _messages(client, admin, unreadOnly="true")
    assert len(unread) == 2

    # 标记一条已读（幂等：重复调用不再改 readAt）
    read1 = client.post(f"{INBOX}/messages/{first}/read", headers=admin)
    assert read1.status_code == 200, read1.text
    read_at = read1.json()["data"]["readAt"]
    assert read_at is not None
    read2 = client.post(f"{INBOX}/messages/{first}/read", headers=admin)
    assert read2.json()["data"]["readAt"] == read_at

    assert client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]["count"] == 1
    assert len(_messages(client, admin, unreadOnly="true")) == 1

    # 全部已读
    all_resp = client.post(f"{INBOX}/messages/read-all", headers=admin)
    assert all_resp.status_code == 200, all_resp.text
    assert all_resp.json()["data"]["updated"] == 1
    assert client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]["count"] == 0

    # 别人的消息不能标记已读（按收件人隔离 → 404）
    editor = login(client, "editor", "editor@12345")
    other = client.post(f"{INBOX}/messages/{first}/read", headers=editor)
    assert other.status_code == 404


def test_inbox_requires_inbox_read_permission(client: TestClient) -> None:
    admin = admin_headers(client)
    code = f"noinbox{suffix()}"
    user, headers, _role = make_user(client, admin, code, ["task:read"])
    assert user["username"] == code
    # 团队基础权限从 viewer 派生，包含 inbox:read；角色给页面码 page:inbox 后生效
    # （inbox:read 受页面门控：缺 page:inbox 时接口 403）。
    assert client.get(f"{INBOX}/messages", headers=headers).status_code == 403
    granted = client.put(
        f"/api/v1/identity/roles/{_role['id']}/permissions",
        json={"permissions": ["task:read", "page:inbox"]},
        headers=admin,
    )
    assert granted.status_code == 200, granted.text
    assert client.get(f"{INBOX}/messages", headers=headers).status_code == 200

    # 给这个人单独关掉 inbox:read（个人例外 deny）→ 下一个请求立刻 403
    resp = client.put(
        f"/api/v1/identity/users/{user['id']}/permission-exceptions",
        json={"exceptions": ["inbox:read"]},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    assert client.get(f"{INBOX}/messages", headers=headers).status_code == 403

    # editor 是内置角色，带 inbox:read
    editor = login(client, "editor", "editor@12345")
    assert client.get(f"{INBOX}/messages", headers=editor).status_code == 200


def test_notification_payload_validation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_service_token(monkeypatch)
    resp = _notify(client, recipientIds=[], title="空收件人")
    assert resp.status_code == 422
    resp = _notify(client, recipientIds=["u_001"], title="")
    assert resp.status_code == 422


def test_notify_users_port_delivers_locally(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.ports.notifications import has_notification_sender, notify_users

    assert has_notification_sender()  # inbox 模块 import 期注册了本地发送器
    admin = admin_headers(client)
    title = f"端口通知-{suffix()}"
    delivered = asyncio.run(
        notify_users(
            user_ids=["u_001"],
            title=title,
            body="via port",
            source="test",
        )
    )
    assert delivered == 1
    hit = [m for m in _messages(client, admin) if m["title"] == title]
    assert len(hit) == 1
    assert hit[0]["body"] == "via port"
    assert hit[0]["source"] == "test"


def _bind_feishu(
    client: TestClient, admin: dict[str, str], user_id: str, open_id: str, name: str = "飞书用户"
) -> None:
    resp = client.patch(
        f"/api/v1/identity/users/{user_id}",
        json={"feishuOpenId": open_id, "feishuName": name},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text


def test_feishu_urgent_channel_calls_feishu_for_bound_recipients(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_service_token(monkeypatch)
    from infra import feishu

    admin = admin_headers(client)
    open_id = f"ou_{suffix()}"
    _bind_feishu(client, admin, "u_002", open_id, "编辑")
    calls: dict[str, list[tuple[str, ...]]] = {"send": [], "urgent": []}

    async def fake_send(*, receive_id: str, text: str, receive_id_type: str = "open_id") -> str:
        calls["send"].append((receive_id, text))
        return "om_msg_1"

    async def fake_urgent(*, message_id: str, user_id: str, user_id_type: str = "open_id") -> None:
        calls["urgent"].append((message_id, user_id))

    monkeypatch.setattr(feishu, "send_text", fake_send)
    monkeypatch.setattr(feishu, "urgent_app", fake_urgent)

    title = f"加急通知-{suffix()}"
    resp = _notify(
        client,
        recipientIds=["u_002", "u_003"],
        title=title,
        channels=["inbox", "feishu_urgent"],
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["delivered"] == 2
    urgent = data["feishuUrgent"]
    assert urgent["requested"] == 2
    assert urgent["delivered"] == 1
    assert urgent["skipped"] == 1  # u_003 未绑定飞书
    assert urgent["failed"] == 0
    assert calls["send"][0][0] == open_id
    assert title in calls["send"][0][1]
    assert calls["urgent"] == [("om_msg_1", open_id)]

    # 站内信照常落库
    editor = login(client, "editor", "editor@12345")
    assert any(m["title"] == title for m in _messages(client, editor))

    # 默认不带 channels：不触发飞书
    calls["send"].clear()
    plain = _notify(client, recipientIds=["u_002"], title=f"普通-{suffix()}")
    assert plain.json()["data"]["feishuUrgent"] is None
    assert calls["send"] == []


def test_feishu_urgent_channel_failure_does_not_break_inbox(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_service_token(monkeypatch)
    from infra import feishu

    admin = admin_headers(client)
    _bind_feishu(client, admin, "u_002", f"ou_{suffix()}")

    async def boom_send(**kwargs: object) -> str:
        raise feishu.FeishuError("飞书发送消息失败（code=99991663）")

    monkeypatch.setattr(feishu, "send_text", boom_send)
    title = f"失败加急-{suffix()}"
    resp = _notify(
        client, recipientIds=["u_002"], title=title, channels=["feishu_urgent"]
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["delivered"] == 1
    urgent = data["feishuUrgent"]
    assert urgent["failed"] == 1
    assert urgent["delivered"] == 0
    assert urgent["errors"]
    editor = login(client, "editor", "editor@12345")
    assert any(m["title"] == title for m in _messages(client, editor))
