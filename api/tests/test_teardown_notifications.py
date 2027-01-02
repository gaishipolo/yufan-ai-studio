"""创意拆解事件 → 站内信/待办（V9.2 WP3）：远端适配器与完整事件链路。

- 远端适配器：通知、待办开/关、云端取人走 X-Inbox-Service-Token；失败/缺 token 中性降级；
- 事件链路（使用捕获型端口 + 本地目录回退）：
  Q 提交→驳回→改稿重提→通过→P 退回→通过→建 W→派发→成片交片。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from types import SimpleNamespace

import httpx
import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from identity_support import make_user, with_pages
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownComplianceCheck,
    TeardownComplianceHit,
    TeardownContentScript,
    TeardownContentScriptVersion,
    TeardownDeliverable,
    TeardownReviewComment,
    TeardownReviewEvent,
    TeardownReviewOrder,
    TeardownWorkOrder,
    TeardownWorkOrderSegment,
)

SCRIPTS = "/api/v1/teardown/content-scripts"
SUBMISSIONS = "/api/v1/teardown/card-submissions"
REVIEWS = "/api/v1/teardown/review-orders"
WORK_ORDERS = "/api/v1/teardown/work-orders"
DELIVERABLES = "/api/v1/teardown/deliverables"
TITLE_PREFIX = "nt-test-"


def _wipe_scripts() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            script_ids = list(
                await session.scalars(
                    select(TeardownContentScript.id).where(
                        TeardownContentScript.title.like(TITLE_PREFIX + "%")
                    )
                )
            )
            if script_ids:
                work_ids = list(
                    await session.scalars(
                        select(TeardownWorkOrder.id).where(
                            TeardownWorkOrder.script_id.in_(script_ids)
                        )
                    )
                )
                if work_ids:
                    await session.execute(
                        delete(TeardownDeliverable).where(
                            TeardownDeliverable.work_order_id.in_(work_ids)
                        )
                    )
                    await session.execute(
                        delete(TeardownWorkOrderSegment).where(
                            TeardownWorkOrderSegment.work_order_id.in_(work_ids)
                        )
                    )
                    await session.execute(
                        delete(TeardownWorkOrder).where(TeardownWorkOrder.id.in_(work_ids))
                    )
                order_ids = list(
                    await session.scalars(
                        select(TeardownReviewOrder.id).where(
                            TeardownReviewOrder.script_id.in_(script_ids)
                        )
                    )
                )
                if order_ids:
                    await session.execute(
                        delete(TeardownReviewComment).where(
                            TeardownReviewComment.review_id.in_(order_ids)
                        )
                    )
                    await session.execute(
                        delete(TeardownReviewEvent).where(
                            TeardownReviewEvent.review_id.in_(order_ids)
                        )
                    )
                    await session.execute(
                        delete(TeardownReviewOrder).where(
                            TeardownReviewOrder.id.in_(order_ids)
                        )
                    )
                check_ids = list(
                    await session.scalars(
                        select(TeardownComplianceCheck.id).where(
                            TeardownComplianceCheck.script_id.in_(script_ids)
                        )
                    )
                )
                if check_ids:
                    await session.execute(
                        delete(TeardownComplianceHit).where(
                            TeardownComplianceHit.check_id.in_(check_ids)
                        )
                    )
                    await session.execute(
                        delete(TeardownComplianceCheck).where(
                            TeardownComplianceCheck.id.in_(check_ids)
                        )
                    )
                await session.execute(
                    delete(TeardownCardSubmission).where(
                        TeardownCardSubmission.script_id.in_(script_ids)
                    )
                )
                await session.execute(
                    delete(TeardownContentScriptVersion).where(
                        TeardownContentScriptVersion.script_id.in_(script_ids)
                    )
                )
                await session.execute(
                    delete(TeardownContentScript).where(
                        TeardownContentScript.id.in_(script_ids)
                    )
                )
            await session.commit()

    asyncio.run(run())


@pytest.fixture()
def clean_notify_scripts() -> Iterator[None]:
    _wipe_scripts()
    try:
        yield
    finally:
        _wipe_scripts()


@pytest.fixture()
def captured_ports() -> Iterator[SimpleNamespace]:
    from core.ports import notifications as notif_port
    from core.ports import todos as todo_port
    from modules.inbox.notifications import LocalNotificationSender, LocalTodoWriter

    log = SimpleNamespace(todos=[], messages=[], closed=[])

    class FakeTodoWriter:
        async def open_todo(self, **kwargs: object) -> str:
            log.todos.append(kwargs)
            return f"todo-{len(log.todos)}"

        async def close_step_todos(self, step_id: str, *, cancelled: bool = False) -> int:
            return 0

        async def close_order_todos(
            self, task_order_id: str, *, cancelled: bool = False
        ) -> int:
            return 0

        async def close_ref_todos(
            self,
            source: str,
            ref_key: str,
            *,
            user_id: str | None = None,
            cancelled: bool = False,
        ) -> int:
            log.closed.append(
                {
                    "source": source,
                    "ref_key": ref_key,
                    "user_id": user_id,
                    "cancelled": cancelled,
                }
            )
            return 1

        async def close_todo(self, todo_id: str, *, cancelled: bool = False) -> int:
            return 0

    class FakeNotificationSender:
        async def send(self, **kwargs: object) -> int:
            log.messages.append(kwargs)
            return len(kwargs["user_ids"])  # type: ignore[arg-type]

    todo_port.reset_todo_writer()
    notif_port.reset_notification_sender()
    todo_port.register_todo_writer(FakeTodoWriter())
    notif_port.register_notification_sender(FakeNotificationSender())
    try:
        yield log
    finally:
        todo_port.reset_todo_writer()
        notif_port.reset_notification_sender()
        todo_port.register_todo_writer(LocalTodoWriter())
        notif_port.register_notification_sender(LocalNotificationSender())


def _expect_ok(resp, status: int = 200) -> dict:
    assert resp.status_code == status, resp.text
    return resp.json()["data"]


def _user(client: TestClient, admin: dict[str, str], prefix: str, perms: list[str]) -> dict:
    code = prefix + suffix()
    user, headers, _ = make_user(client, admin, code, with_pages(perms))
    return {"id": user["id"], "code": code, "headers": headers}


def _segments(assignee: str = "") -> list[dict]:
    return [
        {
            "key": "A",
            "benchmark": [],
            "content": "早上出门最怕外套一坐就皱。",
            "visual": "A 画面",
            "subtitle": "A 字幕",
            "assign": {"mode": "live", "assigneeId": assignee},
        },
        {
            "key": "C",
            "benchmark": [],
            "content": "一件外套三套都能穿。",
            "visual": "C 画面",
            "subtitle": "C 字幕",
            "assign": {"mode": "aigc", "assigneeId": ""},
        },
        {
            "key": "D",
            "benchmark": [],
            "content": "通勤清单放下面，点开对照。",
            "visual": "D 画面",
            "subtitle": "D 字幕",
            "assign": {"mode": "edit", "assigneeId": ""},
        },
    ]


def _save_version(
    client: TestClient, headers: dict[str, str], script_id: str, assignee: str
) -> str:
    detail = _expect_ok(
        client.post(
            f"{SCRIPTS}/{script_id}/versions",
            json={"segments": _segments(assignee), "references": []},
            headers=headers,
        ),
        201,
    )
    return detail["currentVersion"]["id"]


def _submit_q(client: TestClient, headers: dict[str, str], version_id: str) -> dict:
    return _expect_ok(
        client.post(
            SUBMISSIONS,
            json={"versionId": version_id, "platform": "抖音", "account": "小店账号"},
            headers=headers,
        ),
        201,
    )


def _review_id(client: TestClient, headers: dict[str, str], version_id: str) -> str:
    items = _expect_ok(
        client.get(REVIEWS, params={"versionId": version_id}, headers=headers)
    )["items"]
    return items[0]["id"]


def _pass_review(client: TestClient, headers: dict[str, str], review_id: str) -> None:
    _expect_ok(client.post(f"{REVIEWS}/{review_id}/claim", headers=headers))
    _expect_ok(
        client.patch(
            f"{REVIEWS}/{review_id}/gates",
            json={
                "gates": {"caseVideo": True, "framework": True, "script": True},
                "checklist": {
                    "caseValid": True,
                    "originalOk": True,
                    "frameworkMatch": True,
                    "audienceMatch": True,
                    "hook3s": True,
                    "ctaProduct": True,
                },
            },
            headers=headers,
        )
    )
    _expect_ok(
        client.post(
            f"{REVIEWS}/{review_id}/decision",
            json={"decision": "approved", "summaryNote": "内容通过"},
            headers=headers,
        )
    )


def test_teardown_events_create_and_close_inbox_todos(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    clean_notify_scripts: None,
    captured_ports: SimpleNamespace,
) -> None:
    from core.config import settings

    monkeypatch.setattr(settings, "inbox_remote_base_url", "")
    admin = admin_headers(client)
    owner = _user(client, admin, "ntowner", ["teardown:script_write", "teardown:read"])
    compliance = _user(
        client,
        admin,
        "ntcomp",
        ["teardown:read", "teardown:compliance_manage", "teardown:review"],
    )
    reviewer = _user(
        client, admin, "ntrev", ["teardown:read", "teardown:review"]
    )
    producer = _user(
        client, admin, "ntprod", ["teardown:read", "teardown:produce"]
    )
    assignee = _user(client, admin, "ntassign", ["teardown:read"])
    log = captured_ports

    script = _expect_ok(
        client.post(
            SCRIPTS,
            json={
                "title": TITLE_PREFIX + "通知链路",
                "category": "口播",
                "segments": _segments(),
                "references": [],
            },
            headers=owner["headers"],
        ),
        201,
    )
    script_id = script["id"]
    v1 = script["currentVersion"]["id"]

    # 1) 提交 Q → 给卡审管理员（排除操作人）开待办+站内信
    q1 = _submit_q(client, owner["headers"], v1)
    q1_id = q1["id"]
    q1_todos = [item for item in log.todos if item["ref_key"] == f"q:{q1_id}"]
    assert q1_todos
    assert {item["user_id"] for item in q1_todos} >= {compliance["id"], "u_001"}
    assert owner["id"] not in {item["user_id"] for item in q1_todos}
    assert all(item["link_url"] == "/teardown/compliance" for item in q1_todos)
    assert all(item["source"] == "teardown" for item in q1_todos)
    q1_msg = [item for item in log.messages if item["link_url"] == "/teardown/compliance"][-1]
    assert compliance["id"] in q1_msg["user_ids"]
    assert owner["id"] not in q1_msg["user_ids"]

    # 2) Q 驳回 → 关闭 Q 待办，给脚本 owner 开返工待办+站内信
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    _expect_ok(
        client.post(
            f"{SUBMISSIONS}/{q1_id}/result",
            json={"result": "rejected", "rejectText": "开头口播要缩短"},
            headers=compliance["headers"],
        )
    )
    assert any(item["ref_key"] == f"q:{q1_id}" for item in log.closed)
    rework = [item for item in log.todos if item["ref_key"] == f"rework:{script_id}"]
    assert [item["user_id"] for item in rework] == [owner["id"]]
    assert rework[0]["link_url"] == f"/teardown/scripts/{script_id}"
    assert log.messages[-1]["user_ids"] == [owner["id"]]
    assert "开头口播要缩短" in log.messages[-1]["body"]

    # 3) 改稿保存 v2 并重新提交 Q → 关闭返工待办，重新开 Q 待办
    v2 = _save_version(client, owner["headers"], script_id, "")
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    q2 = _submit_q(client, owner["headers"], v2)
    assert any(item["ref_key"] == f"rework:{script_id}" for item in log.closed)
    assert any(item["ref_key"] == f"q:{q2['id']}" for item in log.todos)

    # 4) Q 通过 → 关闭 Q 待办，自动建 P 并给审稿人开待办（排除操作人 compliance）
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    _expect_ok(
        client.post(
            f"{SUBMISSIONS}/{q2['id']}/result",
            json={"result": "approved"},
            headers=compliance["headers"],
        )
    )
    p1_id = _review_id(client, compliance["headers"], v2)
    assert any(item["ref_key"] == f"q:{q2['id']}" for item in log.closed)
    p_todos = [item for item in log.todos if item["ref_key"] == f"p:{p1_id}"]
    p_recipients = {item["user_id"] for item in p_todos}
    assert reviewer["id"] in p_recipients
    assert compliance["id"] not in p_recipients  # 操作人排除
    assert "u_001" in p_recipients  # 超管（*）按现有目录口径算持有权限
    assert all(item["link_url"] == f"/teardown/reviews/{p1_id}" for item in p_todos)

    # 5) P 退回 → 关闭 P 待办，给脚本 owner 开返工待办+站内信
    _expect_ok(client.post(f"{REVIEWS}/{p1_id}/claim", headers=reviewer["headers"]))
    _expect_ok(
        client.post(
            f"{REVIEWS}/{p1_id}/comments",
            json={
                "segmentKey": "A",
                "field": "voiceover",
                "issue": "钩子不够具体",
                "suggestion": "加场景",
            },
            headers=reviewer["headers"],
        ),
        201,
    )
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    _expect_ok(
        client.post(
            f"{REVIEWS}/{p1_id}/decision",
            json={"decision": "returned", "summaryNote": "按批注修改"},
            headers=reviewer["headers"],
        )
    )
    assert any(item["ref_key"] == f"p:{p1_id}" for item in log.closed)
    rework = [item for item in log.todos if item["ref_key"] == f"rework:{script_id}"]
    assert [item["user_id"] for item in rework] == [owner["id"]]
    assert rework[0]["link_url"] == f"/teardown/scripts/{script_id}"
    assert "按批注修改" in log.messages[-1]["body"]

    # 6) 再改稿 v3 → 提交 Q → 通过 → P 通过：关闭 P 待办，只给 owner 发站内信（不开待办）
    v3 = _save_version(client, owner["headers"], script_id, assignee["code"])
    q3 = _submit_q(client, owner["headers"], v3)
    _expect_ok(
        client.post(
            f"{SUBMISSIONS}/{q3['id']}/result",
            json={"result": "approved"},
            headers=compliance["headers"],
        )
    )
    p3_id = _review_id(client, compliance["headers"], v3)
    _expect_ok(client.post(f"{REVIEWS}/{p3_id}/claim", headers=reviewer["headers"]))
    _expect_ok(
        client.patch(
            f"{REVIEWS}/{p3_id}/gates",
            json={
                "gates": {"caseVideo": True, "framework": True, "script": True},
                "checklist": {
                    "caseValid": True,
                    "originalOk": True,
                    "frameworkMatch": True,
                    "audienceMatch": True,
                    "hook3s": True,
                    "ctaProduct": True,
                },
            },
            headers=reviewer["headers"],
        )
    )
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    _expect_ok(
        client.post(
            f"{REVIEWS}/{p3_id}/decision",
            json={"decision": "approved", "summaryNote": "通过"},
            headers=reviewer["headers"],
        )
    )
    assert any(item["ref_key"] == f"p:{p3_id}" for item in log.closed)
    assert log.todos == []
    assert len(log.messages) == 1
    assert log.messages[0]["user_ids"] == [owner["id"]]
    assert log.messages[0]["link_url"] == "/teardown/work-orders"

    # 7) 建 W（producer 操作）→ owner 收站内信；段执行人按名字匹配开派发待办
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    w = _expect_ok(
        client.post(
            WORK_ORDERS,
            json={"versionId": v3, "dueAt": "2027-01-10", "note": "按段备料"},
            headers=producer["headers"],
        ),
        201,
    )
    w_id = w["id"]
    owner_msgs = [m for m in log.messages if m["user_ids"] == [owner["id"]]]
    assert owner_msgs and owner_msgs[0]["link_url"] == f"/teardown/work-orders/{w_id}"
    dispatch_todos = [t for t in log.todos if t["ref_key"] == f"w:{w_id}:dispatch"]
    assert [t["user_id"] for t in dispatch_todos] == [assignee["id"]]
    assert dispatch_todos[0]["link_url"] == f"/teardown/work-orders/{w_id}"

    # 8) 改派执行人为建单人自己：执行人匹配不排除操作人；被换下的执行人待办按 user_id 关闭
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    seg_a = next(seg for seg in w["segments"] if seg["segmentKey"] == "A")
    _expect_ok(
        client.patch(
            f"{WORK_ORDERS}/{w_id}/segments",
            json={"segments": [{"id": seg_a["id"], "assigneeId": producer["code"]}]},
            headers=producer["headers"],
        )
    )
    added_todos = [t for t in log.todos if t["ref_key"] == f"w:{w_id}:dispatch"]
    assert [t["user_id"] for t in added_todos] == [producer["id"]]
    removed_close = [
        c
        for c in log.closed
        if c["ref_key"] == f"w:{w_id}:dispatch" and c["user_id"] == assignee["id"]
    ]
    assert removed_close

    # 9) 回填第一条成片 → W 自动已交片 → 关闭全部派发待办（不限定 user_id）
    log.closed.clear()
    _expect_ok(
        client.post(
            DELIVERABLES,
            json={
                "workOrderId": w_id,
                "linkUrl": "https://example.com/nt-final",
                "actualMethod": "mixcut",
            },
            headers=producer["headers"],
        ),
        201,
    )
    assert any(
        c["ref_key"] == f"w:{w_id}:dispatch" and c["user_id"] is None for c in log.closed
    )

    # 9b) 已交片后修改段位执行人：不再新建派发待办/站内信
    log.todos.clear()
    log.messages.clear()
    log.closed.clear()
    _expect_ok(
        client.patch(
            f"{WORK_ORDERS}/{w_id}/segments",
            json={"segments": [{"id": seg_a["id"], "assigneeId": reviewer["code"]}]},
            headers=producer["headers"],
        )
    )
    assert log.todos == []
    assert log.messages == []
    assert any(c["ref_key"] == f"w:{w_id}:dispatch" for c in log.closed)

    # 10) 取消 W 也会关闭派发待办（新开一张 W 走取消流程）
    # 先补一条成片已被拒绝？这里直接改状态更简单：建新 W 需要新版本，跳过；
    # 用 update_work_order 将已交片单再置 cancelled 会被允许（状态可改），仍触发关闭。
    log.closed.clear()
    _expect_ok(
        client.patch(
            f"{WORK_ORDERS}/{w_id}",
            json={"status": "cancelled"},
            headers=producer["headers"],
        )
    )
    assert any(
        c["ref_key"] == f"w:{w_id}:dispatch" and c["user_id"] is None for c in log.closed
    )


def test_remote_inbox_adapters_payload_token_and_neutral_degrade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.config import settings
    from modules.teardown.remote_inbox import (
        RemoteNotificationSender,
        RemoteTodoWriter,
        remote_recipients,
    )

    monkeypatch.setattr(settings, "inbox_remote_base_url", "http://cloud.example/api/v1")
    monkeypatch.setattr(settings, "inbox_service_token", "svc-token")
    monkeypatch.setattr(settings, "remote_proxy_timeout_sec", 5.0)

    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "path": request.url.path,
                "token": request.headers.get("x-inbox-service-token"),
                "json": request.read().decode("utf-8"),
            }
        )
        path = request.url.path
        if path.endswith("/inbox/notifications"):
            data = {"messageId": "m-1", "delivered": 2}
        elif path.endswith("/inbox/service/todos"):
            data = {"id": "todo-1"}
        elif path.endswith("/inbox/service/todos/close"):
            data = {"closed": 3}
        elif path.endswith("/inbox/service/recipients"):
            data = {"items": [{"id": "u_9", "name": "阿强", "username": "aq"}]}
        else:  # pragma: no cover
            return httpx.Response(404, json={"code": 40400, "message": "not found", "data": None})
        return httpx.Response(200, json={"code": 0, "message": "OK", "data": data})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    sender = RemoteNotificationSender(client=client)
    writer = RemoteTodoWriter(client=client)

    async def run() -> None:
        delivered = await sender.send(
            user_ids=["u_1", "u_1", "u_2"],
            title="待审稿",
            body="请处理",
            link_url="/teardown/reviews/p-1",
            source="teardown",
        )
        assert delivered == 2
        todo_id = await writer.open_todo(
            user_id="u_1",
            title="卡审待处理",
            body="说明",
            link_url="/teardown/compliance",
            source="teardown",
            ref_key="q:q-1",
        )
        assert todo_id == "todo-1"
        closed = await writer.close_ref_todos(
            "teardown", "q:q-1", user_id="u_1"
        )
        assert closed == 3
        closed_by_id = await writer.close_todo("todo-1", cancelled=True)
        assert closed_by_id == 3
        recipients = await remote_recipients(
            permission_codes=["teardown:review"],
            names=["阿强"],
            exclude_user_ids=["u_001"],
            client=client,
        )
        assert recipients is not None
        assert [(item.id, item.name) for item in recipients] == [("u_9", "阿强")]

    asyncio.run(run())
    assert [call["path"] for call in calls] == [
        "/api/v1/inbox/notifications",
        "/api/v1/inbox/service/todos",
        "/api/v1/inbox/service/todos/close",
        "/api/v1/inbox/service/todos/close",
        "/api/v1/inbox/service/recipients",
    ]
    assert all(call["token"] == "svc-token" for call in calls)
    import json as _json

    notify_body = _json.loads(calls[0]["json"])
    assert notify_body["recipientIds"] == ["u_1", "u_2"]
    assert notify_body["source"] == "teardown"
    assert notify_body["channels"] == ["inbox"]
    todo_body = _json.loads(calls[1]["json"])
    assert todo_body["userId"] == "u_1"
    assert todo_body["refKey"] == "q:q-1"
    assert todo_body["linkUrl"] == "/teardown/compliance"
    close_body = _json.loads(calls[2]["json"])
    assert close_body == {
        "source": "teardown",
        "refKey": "q:q-1",
        "cancelled": False,
        "userId": "u_1",
    }
    by_id_body = _json.loads(calls[3]["json"])
    assert by_id_body == {"todoId": "todo-1", "cancelled": True}
    rec_body = _json.loads(calls[4]["json"])
    assert rec_body == {
        "permissionCodes": ["teardown:review"],
        "names": ["阿强"],
        "excludeUserIds": ["u_001"],
    }

    # 失败降级：网络异常 / 非 200 一律返回中性值，不抛异常
    def failing(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/inbox/notifications"):
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(500, json={"code": 50000, "message": "boom", "data": None})

    bad_client = httpx.AsyncClient(transport=httpx.MockTransport(failing))
    bad_sender = RemoteNotificationSender(client=bad_client)
    bad_writer = RemoteTodoWriter(client=bad_client)

    async def run_bad() -> None:
        assert (
            await bad_sender.send(user_ids=["u_1"], title="x", source="teardown") == 0
        )
        assert (
            await bad_writer.open_todo(
                user_id="u_1", title="x", source="teardown", ref_key="k"
            )
            is None
        )
        assert await bad_writer.close_ref_todos("teardown", "k") == 0
        assert await bad_writer.close_todo("t-1") == 0
        assert (
            await remote_recipients(permission_codes=["teardown:review"], client=bad_client)
            == []
        )

    asyncio.run(run_bad())

    # 未配置 token：不发请求，直接中性返回
    monkeypatch.setattr(settings, "inbox_service_token", "")
    calls.clear()

    async def run_no_token() -> None:
        assert (
            await sender.send(user_ids=["u_1"], title="x", source="teardown") == 0
        )
        assert (
            await writer.open_todo(
                user_id="u_1", title="x", source="teardown", ref_key="k"
            )
            is None
        )
        assert await remote_recipients(permission_codes=["teardown:review"]) == []

    asyncio.run(run_no_token())
    assert calls == []

    # 未配置远端 base：remote_recipients 返回 None（调用方回退本地端口）
    monkeypatch.setattr(settings, "inbox_remote_base_url", "")
    assert asyncio.run(remote_recipients(permission_codes=["teardown:review"])) is None

def test_segment_alias_change_same_user_keeps_todo(
    monkeypatch: pytest.MonkeyPatch,
    captured_ports: SimpleNamespace,
) -> None:
    from core.config import settings
    from modules.teardown import notifications

    monkeypatch.setattr(settings, "inbox_remote_base_url", "")

    async def fake_recipients(names: list[str], *, exclude_ids: tuple[str, ...] = ()) -> list[str]:
        return ["u-same"]

    monkeypatch.setattr(notifications, "_recipients_by_names", fake_recipients)
    work_order = SimpleNamespace(id="w-1", code="W0001", status="pending_dispatch")
    script = SimpleNamespace(id="s-1", title="通勤外套", owner_id="u-owner")
    version = SimpleNamespace(version_no=1)
    asyncio.run(
        notifications.notify_segments_dispatched(
            work_order,
            script,
            version,
            added_names=["ZhangSan"],
            removed_names=["zhangsan"],
        )
    )
    assert captured_ports.todos == []
    assert captured_ports.messages == []
    assert captured_ports.closed == []


def test_remote_notification_events_are_ordered_and_non_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.config import settings
    from core.ports import notifications as notif_port
    from core.ports import todos as todo_port
    from modules.inbox.notifications import LocalNotificationSender, LocalTodoWriter
    from modules.teardown import notifications

    monkeypatch.setattr(settings, "inbox_remote_base_url", "http://cloud.example/api/v1")

    async def scenario() -> None:
        await notifications.wait_for_pending_notifications()
        gate = asyncio.Event()
        events: list[tuple[str, str | None, str | None]] = []

        class OrderedTodoWriter:
            async def open_todo(self, **kwargs: object) -> str:
                events.append(
                    (
                        "open",
                        str(kwargs.get("ref_key") or ""),
                        str(kwargs.get("user_id") or ""),
                    )
                )
                await gate.wait()
                return "todo"

            async def close_step_todos(self, step_id: str, *, cancelled: bool = False) -> int:
                return 0

            async def close_order_todos(
                self, task_order_id: str, *, cancelled: bool = False
            ) -> int:
                return 0

            async def close_ref_todos(
                self,
                source: str,
                ref_key: str,
                *,
                user_id: str | None = None,
                cancelled: bool = False,
            ) -> int:
                events.append(("close", ref_key, user_id))
                return 1

            async def close_todo(self, todo_id: str, *, cancelled: bool = False) -> int:
                return 0

        class NoopSender:
            async def send(self, **kwargs: object) -> int:
                return len(kwargs["user_ids"])  # type: ignore[arg-type]

        async def fake_recipients(*args: object, **kwargs: object) -> list[SimpleNamespace]:
            return [SimpleNamespace(id="u_1", name="one")]

        todo_port.reset_todo_writer()
        notif_port.reset_notification_sender()
        todo_port.register_todo_writer(OrderedTodoWriter())
        notif_port.register_notification_sender(NoopSender())
        monkeypatch.setattr(notifications, "remote_recipients", fake_recipients)
        try:
            sub = SimpleNamespace(
                id="q-1",
                code="Q0001",
                platform="抖音",
                reject_text="",
                status="submitted",
            )
            rejected = SimpleNamespace(
                id="q-1",
                code="Q0001",
                platform="抖音",
                reject_text="改稿",
                status="rejected",
            )
            script = SimpleNamespace(id="s-1", title="通勤外套", owner_id="u-owner")
            version = SimpleNamespace(version_no=1)
            await asyncio.wait_for(
                notifications.notify_submission_created("u-owner", sub, script, version),
                timeout=0.2,
            )
            await asyncio.wait_for(
                notifications.notify_submission_result(
                    "u-comp", rejected, script, version, None
                ),
                timeout=0.2,
            )
            await asyncio.sleep(0)
            # 第一条通知已关闭旧返工待办并阻塞在 q 待办的 open_todo；
            # 第二条必须等它完成，不能抢先 close q
            assert events == [
                ("close", "rework:s-1", None),
                ("open", "q:q-1", "u_1"),
            ]
            gate.set()
            await asyncio.wait_for(notifications.wait_for_pending_notifications(), timeout=1)
            assert events == [
                ("close", "rework:s-1", None),
                ("open", "q:q-1", "u_1"),
                ("close", "q:q-1", None),
                ("open", "rework:s-1", "u-owner"),
            ]
        finally:
            gate.set()
            await notifications.wait_for_pending_notifications()
            todo_port.reset_todo_writer()
            notif_port.reset_notification_sender()
            todo_port.register_todo_writer(LocalTodoWriter())
            notif_port.register_notification_sender(LocalNotificationSender())

    asyncio.run(scenario())

