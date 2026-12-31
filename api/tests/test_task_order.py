"""通用任务单：建单/指派/提交/审核/驳回/取消，以及待办与通知联动。"""

from __future__ import annotations

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from identity_support import make_user, with_pages

ORDERS = "/api/v1/task-orders"
INBOX = "/api/v1/inbox"


def _new_user(client: TestClient, admin: dict[str, str], prefix: str) -> tuple[str, dict[str, str]]:
    code = f"{prefix}{suffix()}"
    user, headers, _role = make_user(client, admin, code, with_pages(["inbox:read"]))
    return user["id"], headers


def _pending_todos(client: TestClient, headers: dict[str, str]) -> list[dict]:
    resp = client.get(
        f"{INBOX}/todos", headers=headers, params={"status": "pending", "pageSize": 100}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["items"]


def _create_order(
    client: TestClient, admin: dict[str, str], steps: list[dict], **extra: object
) -> dict:
    payload: dict[str, object] = {
        "title": f"测试任务单-{suffix()}",
        "description": "任务说明",
        "steps": steps,
    }
    payload.update(extra)
    resp = client.post(ORDERS, json=payload, headers=admin)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def test_order_flow_creates_and_closes_todos(client: TestClient) -> None:
    admin = admin_headers(client)
    exec_id, exec_headers = _new_user(client, admin, "ex")
    rev_id, rev_headers = _new_user(client, admin, "rv")
    title = f"流程任务-{suffix()}"
    order = _create_order(
        client,
        admin,
        [
            {"name": "写脚本", "assigneeId": exec_id, "reviewerId": rev_id},
            {"name": "剪辑", "assigneeId": exec_id},
        ],
        title=title,
    )
    order_id = order["id"]
    assert order["status"] == "open"
    assert order["assigneeId"] == exec_id
    step1, step2 = order["steps"]
    assert step1["status"] == "in_progress"
    assert step2["status"] == "pending"

    # 第一步执行人拿到待办（带 linkUrl）
    todos = [t for t in _pending_todos(client, exec_headers) if t["taskOrderId"] == order_id]
    assert len(todos) == 1
    assert todos[0]["stepId"] == step1["id"]
    assert "写脚本" in todos[0]["title"]
    assert todos[0]["linkUrl"] == f"/task-orders/{order_id}"
    # 审核人此时还没有待办
    assert not [t for t in _pending_todos(client, rev_headers) if t["taskOrderId"] == order_id]

    # 执行人提交 → 待审核，审核人拿到待办
    sub = client.post(f"{ORDERS}/{order_id}/steps/{step1['id']}/submit", headers=exec_headers)
    assert sub.status_code == 200, sub.text
    assert sub.json()["data"]["steps"][0]["status"] == "waiting_review"
    assert sub.json()["data"]["reviewerId"] == rev_id
    rev_todos = [t for t in _pending_todos(client, rev_headers) if t["taskOrderId"] == order_id]
    assert len(rev_todos) == 1
    assert rev_todos[0]["title"].startswith("审核：")
    assert not [t for t in _pending_todos(client, exec_headers) if t["taskOrderId"] == order_id]

    # 审核驳回 → 回到进行中，执行人重新拿到「退回修改」待办
    reject = client.post(
        f"{ORDERS}/{order_id}/steps/{step1['id']}/review",
        json={"approve": False, "note": "开头再精炼一点"},
        headers=rev_headers,
    )
    assert reject.status_code == 200, reject.text
    data = reject.json()["data"]
    assert data["steps"][0]["status"] == "in_progress"
    assert data["steps"][0]["reviewNote"] == "开头再精炼一点"
    exec_todos = [t for t in _pending_todos(client, exec_headers) if t["taskOrderId"] == order_id]
    assert len(exec_todos) == 1
    assert "退回修改" in exec_todos[0]["title"]
    assert not [t for t in _pending_todos(client, rev_headers) if t["taskOrderId"] == order_id]

    # 再次提交并审核通过 → 第一步完成，第二步激活
    resubmit = f"{ORDERS}/{order_id}/steps/{step1['id']}/submit"
    assert client.post(resubmit, headers=exec_headers).status_code == 200
    approve = client.post(
        f"{ORDERS}/{order_id}/steps/{step1['id']}/review",
        json={"approve": True, "note": "通过"},
        headers=rev_headers,
    )
    assert approve.status_code == 200, approve.text
    data = approve.json()["data"]
    assert data["steps"][0]["status"] == "done"
    assert data["steps"][0]["completedAt"] is not None
    assert data["steps"][1]["status"] == "in_progress"
    assert data["assigneeId"] == exec_id
    exec_todos = [t for t in _pending_todos(client, exec_headers) if t["taskOrderId"] == order_id]
    assert len(exec_todos) == 1
    assert "剪辑" in exec_todos[0]["title"]

    # 第二步没有审核人：提交即完成，整单完成并通知发起人
    done = client.post(f"{ORDERS}/{order_id}/steps/{step2['id']}/submit", headers=exec_headers)
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert data["status"] == "completed"
    assert data["steps"][1]["status"] == "done"
    assert not [t for t in _pending_todos(client, exec_headers) if t["taskOrderId"] == order_id]

    admin_msgs = client.get(
        f"{INBOX}/messages", headers=admin, params={"pageSize": 100}
    ).json()["data"]["items"]
    hit = [m for m in admin_msgs if m["title"] == f"任务单已完成：{title}"]
    assert len(hit) == 1
    assert hit[0]["linkUrl"] == f"/task-orders/{order_id}"


def test_first_step_without_assignee_waits_for_assignment(client: TestClient) -> None:
    admin = admin_headers(client)
    a_id, a_headers = _new_user(client, admin, "as")
    b_id, b_headers = _new_user(client, admin, "bs")
    order = _create_order(client, admin, [{"name": "剪辑"}])
    order_id = order["id"]
    step_id = order["steps"][0]["id"]
    assert order["steps"][0]["status"] == "pending"
    assert order["assigneeId"] is None
    assert not [t for t in _pending_todos(client, a_headers) if t["taskOrderId"] == order_id]

    first = client.patch(
        f"{ORDERS}/{order_id}/steps/{step_id}", json={"assigneeId": a_id}, headers=admin
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["steps"][0]["status"] == "in_progress"
    a_todos = [t for t in _pending_todos(client, a_headers) if t["taskOrderId"] == order_id]
    assert len(a_todos) == 1

    reassigned = client.patch(
        f"{ORDERS}/{order_id}/steps/{step_id}", json={"assigneeId": b_id}, headers=admin
    )
    assert reassigned.status_code == 200, reassigned.text
    assert not [t for t in _pending_todos(client, a_headers) if t["taskOrderId"] == order_id]
    assert len([t for t in _pending_todos(client, b_headers) if t["taskOrderId"] == order_id]) == 1

    cleared = client.patch(
        f"{ORDERS}/{order_id}/steps/{step_id}", json={"assigneeId": None}, headers=admin
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["steps"][0]["status"] == "pending"
    assert not [t for t in _pending_todos(client, b_headers) if t["taskOrderId"] == order_id]


def test_order_permissions(client: TestClient) -> None:
    admin = admin_headers(client)
    exec_id, exec_headers = _new_user(client, admin, "ep")
    rev_id, rev_headers = _new_user(client, admin, "rp")
    _other_id, other_headers = _new_user(client, admin, "op")
    order = _create_order(
        client,
        admin,
        [{"name": "审核", "assigneeId": exec_id, "reviewerId": rev_id}],
    )
    order_id = order["id"]
    step_id = order["steps"][0]["id"]

    # 没有 task_order:read 权限：看不到列表
    assert client.get(ORDERS, headers=other_headers).status_code == 403
    # 非执行人不能提交
    submit_url = f"{ORDERS}/{order_id}/steps/{step_id}/submit"
    assert client.post(submit_url, headers=other_headers).status_code == 403
    assert client.post(submit_url, headers=exec_headers).status_code == 200
    # 非审核人不能审核
    assert (
        client.post(
            f"{ORDERS}/{order_id}/steps/{step_id}/review",
            json={"approve": True},
            headers=other_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{ORDERS}/{order_id}/steps/{step_id}/review",
            json={"approve": True},
            headers=exec_headers,
        ).status_code
        == 403
    )
    # 非发起人且无管理权限不能取消
    assert client.post(f"{ORDERS}/{order_id}/cancel", headers=other_headers).status_code == 403
    # 发起人（admin）可以取消
    cancel = client.post(f"{ORDERS}/{order_id}/cancel", headers=admin)
    assert cancel.status_code == 200, cancel.text
    assert cancel.json()["data"]["status"] == "cancelled"
    # 取消后未完成待办被关闭
    assert not [t for t in _pending_todos(client, rev_headers) if t["taskOrderId"] == order_id]


def test_list_orders_filters_and_update(client: TestClient) -> None:
    admin = admin_headers(client)
    exec_id, _exec_headers = _new_user(client, admin, "lf")
    order = _create_order(client, admin, [{"name": "拍摄", "assigneeId": exec_id}])
    order_id = order["id"]

    listed = client.get(ORDERS, headers=admin, params={"status": "open", "assigneeId": exec_id})
    assert listed.status_code == 200, listed.text
    ids = [item["id"] for item in listed.json()["data"]["items"]]
    assert order_id in ids

    detail = client.get(f"{ORDERS}/{order_id}", headers=admin)
    assert detail.status_code == 200
    assert detail.json()["data"]["steps"][0]["name"] == "拍摄"

    updated = client.patch(
        f"{ORDERS}/{order_id}",
        json={"title": "改名后的任务单", "priority": "high"},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["title"] == "改名后的任务单"
    assert updated.json()["data"]["priority"] == "high"

    bad = client.post(ORDERS, json={"title": "空步骤", "steps": []}, headers=admin)
    assert bad.status_code == 422
