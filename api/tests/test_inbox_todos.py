"""inbox 待办与汇总：完成/重开、未读总数合并、铃铛 recent 汇总。"""

from __future__ import annotations

import asyncio

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient

INBOX = "/api/v1/inbox"


def _clear_inbox(client: TestClient, headers: dict[str, str]) -> None:
    client.post(f"{INBOX}/messages/read-all", headers=headers)
    resp = client.get(
        f"{INBOX}/todos", headers=headers, params={"status": "pending", "pageSize": 100}
    )
    todos = resp.json()["data"]["items"]
    for todo in todos:
        client.post(f"{INBOX}/todos/{todo['id']}/complete", headers=headers)


def test_todo_complete_reopen_and_combined_unread_count(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.config import settings
    from core.ports.todos import has_todo_writer, open_todo

    monkeypatch.setattr(settings, "inbox_service_token", "todos-test-token")
    admin = admin_headers(client)
    _clear_inbox(client, admin)
    assert has_todo_writer()

    title = f"待办-{suffix()}"
    todo_id = asyncio.run(
        open_todo(
            user_id="u_001",
            title=title,
            body="去做这件事",
            link_url="/task-orders/demo",
            source="task_order",
        )
    )
    assert todo_id

    listed = client.get(f"{INBOX}/todos", headers=admin, params={"status": "pending"})
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]["items"]
    hit = [item for item in items if item["id"] == todo_id]
    assert len(hit) == 1
    assert hit[0]["linkUrl"] == "/task-orders/demo"
    assert hit[0]["taskOrderId"] is None

    count = client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]
    assert count["todos"] == 1
    assert count["messages"] == 0
    assert count["count"] == 1

    # 发一条站内信后总数合并计算
    sent = client.post(
        f"{INBOX}/notifications",
        json={"recipientIds": ["u_001"], "title": f"消息-{suffix()}"},
        headers={"X-Inbox-Service-Token": "todos-test-token"},
    )
    assert sent.status_code == 200, sent.text
    count = client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]
    assert count == {"count": 2, "messages": 1, "todos": 1}

    # summary：未读总数 + 最近条目（消息与待办混排，最多 3 条）
    summary = client.get(f"{INBOX}/summary", headers=admin).json()["data"]
    assert summary["count"] == 2
    assert summary["unreadMessages"] == 1
    assert summary["pendingTodos"] == 1
    kinds = {item["kind"] for item in summary["recent"]}
    assert kinds == {"message", "todo"}
    assert len(summary["recent"]) <= 3

    done = client.post(f"{INBOX}/todos/{todo_id}/complete", headers=admin)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["status"] == "done"
    assert done.json()["data"]["doneAt"] is not None
    count = client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]
    assert count == {"count": 1, "messages": 1, "todos": 0}
    # pending 列表里没有了，done 列表里有
    pending = client.get(
        f"{INBOX}/todos", headers=admin, params={"status": "pending"}
    ).json()["data"]["items"]
    assert todo_id not in [item["id"] for item in pending]
    done = client.get(
        f"{INBOX}/todos", headers=admin, params={"status": "done"}
    ).json()["data"]["items"]
    assert todo_id in [item["id"] for item in done]

    reopened = client.post(f"{INBOX}/todos/{todo_id}/reopen", headers=admin)
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["data"]["status"] == "pending"
    count = client.get(f"{INBOX}/unread-count", headers=admin).json()["data"]
    assert count["todos"] == 1

    # 清理：完成待办并已读消息
    _clear_inbox(client, admin)


def test_cannot_complete_others_todo(client: TestClient) -> None:
    from core.ports.todos import open_todo

    admin = admin_headers(client)
    todo_id = asyncio.run(open_todo(user_id="u_001", title=f"别人的待办-{suffix()}", source="test"))
    assert todo_id
    editor = client.post(
        "/api/v1/identity/login", json={"username": "editor", "password": "editor@12345"}
    ).json()["data"]["accessToken"]
    resp = client.post(
        f"{INBOX}/todos/{todo_id}/complete",
        headers={"Authorization": f"Bearer {editor}"},
    )
    assert resp.status_code == 404
    # 管理员完成收尾
    client.post(f"{INBOX}/todos/{todo_id}/complete", headers=admin)


def test_todo_port_unregistered_returns_neutral(client: TestClient) -> None:
    from core.ports.todos import (
        close_order_todos,
        close_step_todos,
        has_todo_writer,
        open_todo,
        reset_todo_writer,
    )

    opened = asyncio.run(open_todo(user_id="u_001", title="x"))
    assert opened is not None
    reset_todo_writer()
    try:
        assert not has_todo_writer()
        assert asyncio.run(open_todo(user_id="u_001", title="x")) is None
        assert asyncio.run(close_step_todos("no-step")) == 0
        assert asyncio.run(close_order_todos("no-order")) == 0
    finally:
        from core.ports.todos import register_todo_writer
        from modules.inbox.notifications import LocalTodoWriter

        register_todo_writer(LocalTodoWriter())
