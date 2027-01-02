"""审稿台（V9.2 11）：Q 通过自动建 P、认领/三关/检查单/批注、通过冻结/退回、复审轮次与权限。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownComplianceCheck,
    TeardownComplianceHit,
    TeardownContentScript,
    TeardownContentScriptVersion,
    TeardownReviewComment,
    TeardownReviewEvent,
    TeardownReviewOrder,
)

ORDERS = "/api/v1/teardown/review-orders"
SUBMISSIONS = "/api/v1/teardown/card-submissions"
SCRIPTS = "/api/v1/teardown/content-scripts"
TITLE_PREFIX = "rv-test-"


def _segment(key: str = "A", content: str = "通勤外套一件搞定，版型利落。") -> dict:
    return {
        "key": key,
        "benchmark": [],
        "content": content,
        "visual": "上身展示",
        "subtitle": "通勤外套",
        "assign": {"mode": "", "assigneeId": None},
    }


@pytest.fixture()
def clean_reviews() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            script_ids = list(
                await session.scalars(
                    select(TeardownContentScript.id).where(
                        TeardownContentScript.title.like(TITLE_PREFIX + "%")
                    )
                )
            )
            if script_ids:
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
                    delete(TeardownContentScript).where(TeardownContentScript.id.in_(script_ids))
                )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _user_headers(
    client: TestClient, admin: dict[str, str], perms: list[str]
) -> dict[str, str]:
    code = "rvrole" + suffix()
    role = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert role.status_code == 201, role.text
    role_id = role.json()["data"]["id"]
    created = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role_id],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    return login(client, code, "pass-12345")


def _create_script(
    client: TestClient, headers: dict[str, str], title: str, *, key: str = "A"
) -> dict:
    resp = client.post(
        SCRIPTS,
        json={"title": TITLE_PREFIX + title, "segments": [_segment(key)]},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def _new_version(
    client: TestClient, headers: dict[str, str], script_id: str, content: str
) -> str:
    resp = client.post(
        f"{SCRIPTS}/{script_id}/versions",
        json={"segments": [_segment("C", content)]},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]["currentVersion"]["id"]


def _submit_q(
    client: TestClient, headers: dict[str, str], version_id: str
) -> dict:
    resp = client.post(
        SUBMISSIONS,
        json={"versionId": version_id, "platform": "抖音", "account": "小店账号"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def _set_q_result(
    client: TestClient,
    headers: dict[str, str],
    submission_id: str,
    result: str,
) -> dict:
    body: dict = {"result": result}
    if result == "rejected":
        body["rejectText"] = "驳回原文"
    resp = client.post(
        f"{SUBMISSIONS}/{submission_id}/result", json=body, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_q_approved_auto_creates_review_orders_with_rounds(
    client: TestClient, clean_reviews: None
) -> None:
    admin = admin_headers(client)
    script = _create_script(client, admin, "通勤外套自动建单")
    script_id = script["id"]
    v1 = script["currentVersion"]["id"]

    # Q 驳回不生成 P
    q1 = _submit_q(client, admin, v1)
    _set_q_result(client, admin, q1["id"], "rejected")
    empty = client.get(ORDERS, params={"scriptId": script_id}, headers=admin)
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"]["total"] == 0

    # Q 通过自动生成 P0001（第 1 轮 · 待审）
    q2 = _submit_q(client, admin, v1)
    _set_q_result(client, admin, q2["id"], "approved")
    listed = client.get(ORDERS, params={"scriptId": script_id}, headers=admin)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 1
    assert page["counts"] == {
        "total": 1,
        "pending": 1,
        "recheck": 0,
        "returned": 0,
        "approved": 0,
    }
    p1 = page["items"][0]
    assert p1["code"].startswith("P")
    assert len(p1["code"]) == 5
    assert p1["roundNo"] == 1
    assert p1["status"] == "pending"
    assert p1["qId"] == q2["id"]
    assert p1["qCode"] == q2["code"]
    assert p1["versionId"] == v1
    assert p1["versionNo"] == 1
    assert p1["scriptTitle"] == TITLE_PREFIX + "通勤外套自动建单"
    assert p1["frameworkCode"] == "A"
    assert p1["submittedByName"]
    assert p1["assigneeId"] == ""
    p1_id = p1["id"]

    # 同一版本重复送审并通过不会重复建 P
    q3 = _submit_q(client, admin, v1)
    _set_q_result(client, admin, q3["id"], "approved")
    again = client.get(ORDERS, params={"scriptId": script_id}, headers=admin)
    assert again.json()["data"]["total"] == 1

    # 新版本 Q 通过 -> 第 2 轮复审中；队列筛选与详情历史
    v2 = _new_version(client, admin, script_id, "新版本文案")
    q4 = _submit_q(client, admin, v2)
    _set_q_result(client, admin, q4["id"], "approved")
    all_orders = client.get(ORDERS, params={"scriptId": script_id}, headers=admin)
    all_page = all_orders.json()["data"]
    assert all_page["total"] == 2
    assert all_page["counts"]["pending"] == 1
    assert all_page["counts"]["recheck"] == 1
    codes = [item["code"] for item in all_page["items"]]
    assert codes[0] == p1["code"]
    assert int(codes[1][1:]) > int(codes[0][1:])
    p2_code = codes[1]
    p2 = all_page["items"][1]
    assert p2["roundNo"] == 2
    assert p2["status"] == "recheck"
    assert p2["versionId"] == v2
    assert p2["versionNo"] == 2

    recheck = client.get(
        ORDERS, params={"scriptId": script_id, "only": "recheck"}, headers=admin
    )
    assert [item["code"] for item in recheck.json()["data"]["items"]] == [p2_code]
    pending = client.get(
        ORDERS, params={"scriptId": script_id, "only": "pending"}, headers=admin
    )
    assert [item["code"] for item in pending.json()["data"]["items"]] == [p1["code"]]

    detail = client.get(f"{ORDERS}/{p1_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["gates"] == {"caseVideo": False, "framework": False, "script": False}
    assert data["checklist"] == {
        "caseValid": False,
        "originalOk": False,
        "frameworkMatch": False,
        "audienceMatch": False,
        "hook3s": False,
        "ctaProduct": False,
    }
    assert data["version"]["id"] == v1
    assert data["version"]["segments"][0]["key"] == "A"
    assert data["comments"] == []
    assert [item["code"] for item in data["history"]] == [p2_code, p1["code"]]
    assert client.get(f"{ORDERS}/missing", headers=admin).status_code == 404


def test_review_claim_gates_comments_decision_and_recheck(
    client: TestClient, clean_reviews: None
) -> None:
    admin = admin_headers(client)
    reader = _user_headers(
        client,
        admin,
        ["teardown:read", "page:teardown-reviews"],
    )
    reviewer = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:review", "page:teardown-reviews"],
    )
    other = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:review", "page:teardown-reviews"],
    )

    script = _create_script(client, admin, "审稿闭环演示", key="C")
    script_id = script["id"]
    v1 = script["currentVersion"]["id"]
    q1 = _submit_q(client, admin, v1)
    _set_q_result(client, admin, q1["id"], "approved")
    order = client.get(ORDERS, params={"versionId": v1}, headers=admin).json()["data"][
        "items"
    ][0]
    pid = order["id"]

    # 只读角色可看队列与详情，但不能认领/勾选/批注/结论
    assert client.get(ORDERS, headers=reader).status_code == 200
    assert client.get(f"{ORDERS}/{pid}", headers=reader).status_code == 200
    assert client.post(f"{ORDERS}/{pid}/claim", headers=reader).status_code == 403
    assert (
        client.patch(
            f"{ORDERS}/{pid}/gates", json={"gates": {"framework": True}}, headers=reader
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{ORDERS}/{pid}/comments",
            json={"segmentKey": "C", "field": "voiceover", "issue": "x"},
            headers=reader,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{ORDERS}/{pid}/decision", json={"decision": "approved"}, headers=reader
        ).status_code
        == 403
    )

    # 认领：进入审阅中，记录审稿人；被认领后其他人只读
    claimed = client.post(f"{ORDERS}/{pid}/claim", headers=reviewer)
    assert claimed.status_code == 200, claimed.text
    claimed_data = claimed.json()["data"]
    assert claimed_data["status"] == "in_review"
    assert claimed_data["assigneeId"]
    assert claimed_data["assigneeName"]
    assert claimed_data["firstOpenedAt"]
    assert client.post(f"{ORDERS}/{pid}/claim", headers=other).status_code == 403
    assert (
        client.patch(
            f"{ORDERS}/{pid}/gates", json={"gates": {"framework": True}}, headers=other
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{ORDERS}/{pid}/comments",
            json={"segmentKey": "C", "field": "voiceover", "issue": "别人不能批注"},
            headers=other,
        ).status_code
        == 403
    )

    # 三关 / 检查单部分更新并持久化
    g1 = client.patch(
        f"{ORDERS}/{pid}/gates",
        json={"gates": {"caseVideo": True, "framework": True}},
        headers=reviewer,
    )
    assert g1.status_code == 200, g1.text
    assert g1.json()["data"]["gates"] == {
        "caseVideo": True,
        "framework": True,
        "script": False,
    }
    g2 = client.patch(
        f"{ORDERS}/{pid}/gates",
        json={
            "checklist": {
                "caseValid": True,
                "originalOk": True,
                "frameworkMatch": True,
                "audienceMatch": True,
                "hook3s": True,
            }
        },
        headers=reviewer,
    )
    assert g2.status_code == 200, g2.text
    assert g2.json()["data"]["checklist"]["ctaProduct"] is False
    assert g2.json()["data"]["gates"]["script"] is False

    # 三关/检查单未全绿：通过被拒绝；无段+字段批注：退回被拒绝
    assert (
        client.post(
            f"{ORDERS}/{pid}/decision", json={"decision": "approved"}, headers=reviewer
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{ORDERS}/{pid}/decision", json={"decision": "returned"}, headers=reviewer
        ).status_code
        == 409
    )

    # 只挂案例/框架关的批注不算段+字段，仍不能退回
    case_comment = client.post(
        f"{ORDERS}/{pid}/comments",
        json={
            "segmentKey": "",
            "field": "framework",
            "issue": "框架段位缺转折",
            "suggestion": "补 B 段",
        },
        headers=reviewer,
    )
    assert case_comment.status_code == 201, case_comment.text
    assert case_comment.json()["data"]["comments"][0]["authorName"]
    assert (
        client.post(
            f"{ORDERS}/{pid}/decision", json={"decision": "returned"}, headers=reviewer
        ).status_code
        == 409
    )
    # 段+字段批注必须合法段位；非法段位 400
    bad = client.post(
        f"{ORDERS}/{pid}/comments",
        json={"segmentKey": "E", "field": "voiceover", "issue": "非法段位"},
        headers=reviewer,
    )
    assert bad.status_code == 400, bad.text

    # 合法段+字段批注；其他审稿人不能删，作者可删
    added = client.post(
        f"{ORDERS}/{pid}/comments",
        json={
            "segmentKey": "C",
            "field": "voiceover",
            "issue": "卖点不聚焦",
            "suggestion": "改成见客户、开会等具体场合",
        },
        headers=reviewer,
    )
    assert added.status_code == 201, added.text
    comments = added.json()["data"]["comments"]
    assert len(comments) == 2
    segment_comment = next(item for item in comments if item["segmentKey"] == "C")
    assert segment_comment["field"] == "voiceover"
    assert segment_comment["suggestion"] == "改成见客户、开会等具体场合"
    assert (
        client.delete(
            f"{ORDERS}/{pid}/comments/{segment_comment['id']}", headers=other
        ).status_code
        == 403
    )
    deleted = client.delete(
        f"{ORDERS}/{pid}/comments/{segment_comment['id']}", headers=reviewer
    )
    assert deleted.status_code == 200, deleted.text
    assert [item["id"] for item in deleted.json()["data"]["comments"]] == [
        case_comment.json()["data"]["comments"][0]["id"]
    ]
    readd = client.post(
        f"{ORDERS}/{pid}/comments",
        json={
            "segmentKey": "C",
            "field": "voiceover",
            "issue": "卖点不聚焦",
            "suggestion": "改成具体场合",
        },
        headers=reviewer,
    )
    assert readd.status_code == 201, readd.text
    assert len(readd.json()["data"]["comments"]) == 2

    # 退回修改：至少一条段+字段批注即可；结论后冻结不可再操作
    returned = client.post(
        f"{ORDERS}/{pid}/decision",
        json={"decision": "returned", "summaryNote": "请按批注修改"},
        headers=reviewer,
    )
    assert returned.status_code == 200, returned.text
    ret = returned.json()["data"]
    assert ret["status"] == "returned"
    assert ret["summaryNote"] == "请按批注修改"
    assert ret["finishedAt"]
    assert (
        client.patch(
            f"{ORDERS}/{pid}/gates",
            json={"gates": {"script": True}},
            headers=reviewer,
        ).status_code
        == 409
    )
    assert client.post(f"{ORDERS}/{pid}/claim", headers=reviewer).status_code == 409
    assert (
        client.post(
            f"{ORDERS}/{pid}/comments",
            json={"segmentKey": "C", "field": "voiceover", "issue": "结束后不能加"},
            headers=reviewer,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{ORDERS}/{pid}/decision", json={"decision": "approved"}, headers=reviewer
        ).status_code
        == 409
    )

    # 改稿新版本 -> Q 通过 -> 第 2 轮复审中；整份审稿通过并冻结
    v2 = _new_version(client, admin, script_id, "按批注改写后的卖点")
    q2 = _submit_q(client, admin, v2)
    _set_q_result(client, admin, q2["id"], "approved")
    p2_list = client.get(ORDERS, params={"versionId": v2}, headers=admin).json()["data"]
    assert p2_list["total"] == 1
    p2 = p2_list["items"][0]
    assert p2["roundNo"] == 2
    assert p2["status"] == "recheck"
    pid2 = p2["id"]
    detail2 = client.get(f"{ORDERS}/{pid2}", headers=reader)
    assert detail2.status_code == 200, detail2.text
    assert [item["code"] for item in detail2.json()["data"]["history"]] == [
        p2["code"],
        order["code"],
    ]

    # 复审未认领时首次勾选自动认领（状态保持 recheck）
    first_toggle = client.patch(
        f"{ORDERS}/{pid2}/gates",
        json={"gates": {"caseVideo": True, "framework": True, "script": True}},
        headers=reviewer,
    )
    assert first_toggle.status_code == 200, first_toggle.text
    assert first_toggle.json()["data"]["assigneeName"]
    assert first_toggle.json()["data"]["status"] == "recheck"
    all_green = client.patch(
        f"{ORDERS}/{pid2}/gates",
        json={
            "checklist": {
                "caseValid": True,
                "originalOk": True,
                "frameworkMatch": True,
                "audienceMatch": True,
                "hook3s": True,
                "ctaProduct": True,
            }
        },
        headers=reviewer,
    )
    assert all_green.status_code == 200, all_green.text
    approved = client.post(
        f"{ORDERS}/{pid2}/decision",
        json={"decision": "approved", "summaryNote": "内容与框架通过"},
        headers=reviewer,
    )
    assert approved.status_code == 200, approved.text
    app = approved.json()["data"]
    assert app["status"] == "approved"
    assert app["summaryNote"] == "内容与框架通过"
    assert app["finishedAt"]
    # 通过后冻结：任何写操作都 409
    assert (
        client.post(
            f"{ORDERS}/{pid2}/decision", json={"decision": "returned"}, headers=reviewer
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{ORDERS}/{pid2}/comments",
            json={"segmentKey": "C", "field": "voiceover", "issue": "不能再加"},
            headers=reviewer,
        ).status_code
        == 409
    )
    # 同一版本再通过一次 Q 不重复建 P
    q3 = _submit_q(client, admin, v2)
    _set_q_result(client, admin, q3["id"], "approved")
    final_list = client.get(ORDERS, params={"scriptId": script_id}, headers=admin)
    assert final_list.json()["data"]["total"] == 2
    assert final_list.json()["data"]["counts"]["approved"] == 1
    assert final_list.json()["data"]["counts"]["returned"] == 1


def _pending_review(client: TestClient, admin: dict[str, str], title: str) -> str:
    script = _create_script(client, admin, title)
    q = _submit_q(client, admin, script["currentVersion"]["id"])
    _set_q_result(client, admin, q["id"], "approved")
    listed = client.get(ORDERS, params={"scriptId": script["id"]}, headers=admin)
    assert listed.status_code == 200, listed.text
    return listed.json()["data"]["items"][0]["id"]


def _me_actor(client: TestClient, headers: dict[str, str], permissions: set[str]):
    from core.context import CurrentUser

    me = client.get("/api/v1/identity/me", headers=headers)
    assert me.status_code == 200, me.text
    data = me.json()["data"]
    return CurrentUser(
        id=data["id"],
        name=data.get("displayName") or data.get("username") or "",
        permissions=frozenset(permissions),
    )


def test_concurrent_review_claim_only_one_reviewer_wins(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    clean_reviews: None,
) -> None:
    from core.exceptions import Forbidden, StateChanged
    from modules.teardown import review_order_service
    from modules.teardown.models import TeardownReviewOrder

    admin = admin_headers(client)
    p_id = _pending_review(client, admin, "并发认领")
    h1 = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:review", "page:teardown-reviews"],
    )
    h2 = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:review", "page:teardown-reviews"],
    )
    perms = {"teardown:read", "teardown:review", "page:teardown-reviews"}
    actor1 = _me_actor(client, h1, perms)
    actor2 = _me_actor(client, h2, perms)

    async def scenario() -> None:
        sf = get_session_factory()
        async with sf() as s1, sf() as s2:
            stale = [
                await s1.get(TeardownReviewOrder, p_id),
                await s2.get(TeardownReviewOrder, p_id),
            ]

            async def fake_load(session: object, review_id: str) -> TeardownReviewOrder:
                assert review_id == p_id
                return stale.pop(0)

            monkeypatch.setattr(review_order_service, "_load_order_for_update", fake_load)
            await review_order_service.claim_review_order(s1, actor1, p_id)
            with pytest.raises((Forbidden, StateChanged)):
                await review_order_service.claim_review_order(s2, actor2, p_id)

    asyncio.run(scenario())
    detail = client.get(f"{ORDERS}/{p_id}", headers=admin).json()["data"]
    assert detail["assigneeId"] == actor1.id


def test_concurrent_review_gates_stale_update_is_rejected(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    clean_reviews: None,
) -> None:
    from core.exceptions import StateChanged
    from modules.teardown import review_order_service
    from modules.teardown.models import TeardownReviewOrder
    from modules.teardown.review_order_schema import (
        ReviewGatesPatchIn,
        ReviewOrderGatesUpdateIn,
    )

    admin = admin_headers(client)
    p_id = _pending_review(client, admin, "并发勾选")
    claimed = client.post(f"{ORDERS}/{p_id}/claim", headers=admin)
    assert claimed.status_code == 200, claimed.text
    actor = _me_actor(client, admin, {"*"})

    async def scenario() -> None:
        sf = get_session_factory()
        async with sf() as s1, sf() as s2:
            stale = [
                await s1.get(TeardownReviewOrder, p_id),
                await s2.get(TeardownReviewOrder, p_id),
            ]

            async def fake_load(session: object, review_id: str) -> TeardownReviewOrder:
                assert review_id == p_id
                return stale.pop(0)

            monkeypatch.setattr(review_order_service, "_load_order_for_update", fake_load)
            await review_order_service.update_gates(
                s1,
                actor,
                p_id,
                ReviewOrderGatesUpdateIn(gates=ReviewGatesPatchIn(case_video=True)),
            )
            with pytest.raises(StateChanged):
                await review_order_service.update_gates(
                    s2,
                    actor,
                    p_id,
                    ReviewOrderGatesUpdateIn(gates=ReviewGatesPatchIn(framework=True)),
                )

    asyncio.run(scenario())
    detail = client.get(f"{ORDERS}/{p_id}", headers=admin).json()["data"]
    assert detail["gates"] == {"caseVideo": True, "framework": False, "script": False}
