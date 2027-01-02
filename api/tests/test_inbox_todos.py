"""inbox 待办与汇总：完成/重开、未读总数合并、铃铛 recent 汇总。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from identity_support import make_user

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
        close_ref_todos,
        close_step_todos,
        close_todo,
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
        assert asyncio.run(close_ref_todos("teardown", "k")) == 0
        assert asyncio.run(close_todo("no-todo")) == 0
    finally:
        from core.ports.todos import register_todo_writer
        from modules.inbox.notifications import LocalTodoWriter

        register_todo_writer(LocalTodoWriter())



SERVICE_TOKEN = "service-todos-token"


def _service_headers() -> dict[str, str]:
    return {"X-Inbox-Service-Token": SERVICE_TOKEN}


def test_service_todo_endpoints_token_upsert_and_close(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.config import settings

    monkeypatch.setattr(settings, "inbox_service_token", SERVICE_TOKEN)
    admin = admin_headers(client)
    _clear_inbox(client, admin)
    editor = client.post(
        "/api/v1/identity/login", json={"username": "editor", "password": "editor@12345"}
    ).json()["data"]["accessToken"]
    editor_headers = {"Authorization": f"Bearer {editor}"}

    payload = {
        "userId": "u_002",
        "title": "卡审待处理 Q0001",
        "body": "平台：抖音",
        "linkUrl": "/teardown/compliance",
        "source": "teardown",
        "refKey": "q:q-1",
    }
    # 未配置/缺头/错令牌一律 403
    monkeypatch.setattr(settings, "inbox_service_token", "")
    assert client.post(f"{INBOX}/service/todos", json=payload).status_code == 403
    monkeypatch.setattr(settings, "inbox_service_token", SERVICE_TOKEN)
    assert client.post(f"{INBOX}/service/todos", json=payload).status_code == 403
    assert (
        client.post(
            f"{INBOX}/service/todos",
            json=payload,
            headers={"X-Inbox-Service-Token": "wrong"},
        ).status_code
        == 403
    )
    assert client.post(f"{INBOX}/service/todos/close", json={"todoId": "x"}).status_code == 403
    assert client.post(f"{INBOX}/service/recipients", json={"names": ["x"]}).status_code == 403

    opened = client.post(f"{INBOX}/service/todos", json=payload, headers=_service_headers())
    assert opened.status_code == 200, opened.text
    todo_id = opened.json()["data"]["id"]
    assert todo_id

    # 相同 source + refKey + userId：upsert 同一条并重新置为待处理
    again = client.post(
        f"{INBOX}/service/todos",
        json={**payload, "title": "卡审待处理 Q0001（更新）", "body": "补充说明"},
        headers=_service_headers(),
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["id"] == todo_id
    pending = client.get(
        f"{INBOX}/todos", headers=editor_headers, params={"status": "pending"}
    ).json()["data"]["items"]
    same = [item for item in pending if item["id"] == todo_id]
    assert len(same) == 1
    assert same[0]["title"] == "卡审待处理 Q0001（更新）"
    assert same[0]["body"] == "补充说明"
    assert same[0]["linkUrl"] == "/teardown/compliance"

    # 同一个 refKey 给另一个用户开是另一条；可按 userId 定点关闭
    other = client.post(
        f"{INBOX}/service/todos",
        json={**payload, "userId": "u_001"},
        headers=_service_headers(),
    )
    assert other.status_code == 200, other.text
    todo_id_admin = other.json()["data"]["id"]
    assert todo_id_admin != todo_id
    closed_one = client.post(
        f"{INBOX}/service/todos/close",
        json={"source": "teardown", "refKey": "q:q-1", "userId": "u_002"},
        headers=_service_headers(),
    )
    assert closed_one.status_code == 200, closed_one.text
    assert closed_one.json()["data"]["closed"] == 1
    assert todo_id in [
        item["id"]
        for item in client.get(
            f"{INBOX}/todos", headers=editor_headers, params={"status": "done"}
        ).json()["data"]["items"]
    ]
    admin_pending = client.get(
        f"{INBOX}/todos", headers=admin, params={"status": "pending"}
    ).json()["data"]["items"]
    assert todo_id_admin in [item["id"] for item in admin_pending]

    # 按 todoId 关闭；重复关闭返回 0
    closed_by_id = client.post(
        f"{INBOX}/service/todos/close",
        json={"todoId": todo_id_admin},
        headers=_service_headers(),
    )
    assert closed_by_id.json()["data"]["closed"] == 1
    assert (
        client.post(
            f"{INBOX}/service/todos/close",
            json={"todoId": todo_id_admin},
            headers=_service_headers(),
        ).json()["data"]["closed"]
        == 0
    )

    # 按 source + refKey 关闭全部（cancelled=true 标记取消），再次 upsert 重新打开
    reopened = client.post(
        f"{INBOX}/service/todos",
        json={**payload, "userId": "u_001"},
        headers=_service_headers(),
    )
    assert reopened.json()["data"]["id"] == todo_id_admin
    cancelled = client.post(
        f"{INBOX}/service/todos/close",
        json={"source": "teardown", "refKey": "q:q-1", "cancelled": True},
        headers=_service_headers(),
    )
    assert cancelled.json()["data"]["closed"] == 1
    for status in ("pending", "done"):
        ids = [
            item["id"]
            for item in client.get(
                f"{INBOX}/todos", headers=admin, params={"status": status}
            ).json()["data"]["items"]
        ]
        assert todo_id_admin not in ids
    assert (
        client.post(
            f"{INBOX}/service/todos",
            json={**payload, "userId": "u_001"},
            headers=_service_headers(),
        ).json()["data"]["id"]
        == todo_id_admin
    )
    # 收尾
    client.post(
        f"{INBOX}/service/todos/close",
        json={"source": "teardown", "refKey": "q:q-1"},
        headers=_service_headers(),
    )
    assert (
        client.post(
            f"{INBOX}/service/todos/close",
            json={"source": "teardown", "refKey": "q:q-1"},
            headers=_service_headers(),
        ).json()["data"]["closed"]
        == 0
    )
    assert (
        client.post(
            f"{INBOX}/service/todos/close",
            json={},
            headers=_service_headers(),
        ).status_code
        == 400
    )


def test_service_recipients_by_permission_and_names(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.config import settings

    monkeypatch.setattr(settings, "inbox_service_token", SERVICE_TOKEN)
    admin = admin_headers(client)
    tag = suffix()
    reviewer, _, _ = make_user(
        client,
        admin,
        f"rv{tag}",
        ["teardown:review", "page:teardown-reviews"],
    )
    plain, _, _ = make_user(
        client, admin, f"nm{tag}", ["inbox:read", "page:inbox"]
    )

    resp = client.post(
        f"{INBOX}/service/recipients",
        json={"permissionCodes": ["teardown:review"]},
        headers=_service_headers(),
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["data"]["items"]}
    assert reviewer["id"] in ids
    assert plain["id"] not in ids
    # 现有 reviewer_directory 口径：超管（*）也算持有该权限
    assert "u_001" in ids

    # 排除 userId 生效
    excluded = client.post(
        f"{INBOX}/service/recipients",
        json={"permissionCodes": ["teardown:review"], "excludeUserIds": [reviewer["id"]]},
        headers=_service_headers(),
    )
    assert reviewer["id"] not in {item["id"] for item in excluded.json()["data"]["items"]}

    # 按名字/账号精确匹配（大小写不敏感），只命中启用用户
    by_name = client.post(
        f"{INBOX}/service/recipients",
        json={"names": [f"NM{tag}", "不存在的名字"]},
        headers=_service_headers(),
    )
    assert by_name.status_code == 200, by_name.text
    items = by_name.json()["data"]["items"]
    assert [item["id"] for item in items] == [plain["id"]]
    assert items[0]["username"] == f"nm{tag}"
    assert items[0]["name"] == f"nm{tag}"

    both = client.post(
        f"{INBOX}/service/recipients",
        json={"permissionCodes": ["teardown:review"], "names": [f"nm{tag}"]},
        headers=_service_headers(),
    )
    both_ids = {item["id"] for item in both.json()["data"]["items"]}
    assert {reviewer["id"], plain["id"], "u_001"} <= both_ids

    assert (
        client.post(
            f"{INBOX}/service/recipients",
            json={},
            headers=_service_headers(),
        ).status_code
        == 400
    )


def test_service_recipients_name_lookup_scans_all_pages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.config import settings
    from core.ports import user_directory as user_dir

    monkeypatch.setattr(settings, "inbox_service_token", SERVICE_TOKEN)
    calls: list[tuple[str, int, int]] = []

    async def fake_search(
        session: object,
        *,
        keyword: str = "",
        role_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[SimpleNamespace], int]:
        calls.append((keyword, offset, limit))
        if offset == 0:
            rows = [
                SimpleNamespace(id=f"other-{i}", username=f"other{i}", name="张伟明")
                for i in range(50)
            ]
            return rows, 51
        return [SimpleNamespace(id="u-exact", username="zhangwei", name="张伟")], 51

    monkeypatch.setattr(user_dir, "search_active_users", fake_search)
    resp = client.post(
        f"{INBOX}/service/recipients",
        json={"names": ["张伟"]},
        headers=_service_headers(),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["items"] == [
        {"id": "u-exact", "name": "张伟", "username": "zhangwei"}
    ]
    assert [item[1] for item in calls] == [0, 50]
