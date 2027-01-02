"""制作单（V9.2 05）：可下单版本、建单锁版本、整单/段位派发更新与权限。"""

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
    TeardownWorkOrder,
    TeardownWorkOrderSegment,
)

ORDERS = "/api/v1/teardown/work-orders"
ELIGIBLE = ORDERS + "/eligible-versions"
SCRIPTS = "/api/v1/teardown/content-scripts"
SUBMISSIONS = "/api/v1/teardown/card-submissions"
REVIEWS = "/api/v1/teardown/review-orders"
TITLE_PREFIX = "wo-test-"


def _segment(key: str, content: str, *, mode: str = "", assignee: str | None = None) -> dict:
    return {
        "key": key,
        "benchmark": [],
        "content": content,
        "visual": f"{key} 画面",
        "subtitle": f"{key} 字幕",
        "assign": {"mode": mode, "assigneeId": assignee},
    }


@pytest.fixture()
def clean_work_orders() -> Iterator[None]:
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
                work_ids = list(
                    await session.scalars(
                        select(TeardownWorkOrder.id).where(
                            TeardownWorkOrder.script_id.in_(script_ids)
                        )
                    )
                )
                if work_ids:
                    await session.execute(
                        delete(TeardownWorkOrderSegment).where(
                            TeardownWorkOrderSegment.work_order_id.in_(work_ids)
                        )
                    )
                    await session.execute(
                        delete(TeardownWorkOrder).where(TeardownWorkOrder.id.in_(work_ids))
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
    code = "worole" + suffix()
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


def _create_script(client: TestClient, headers: dict[str, str], title: str) -> dict:
    resp = client.post(
        SCRIPTS,
        json={
            "title": TITLE_PREFIX + title,
            "segments": [
                _segment("A", "早上出门最怕外套一坐就皱。", mode="live", assignee="阿强"),
                _segment("C", "一件外套三套都能穿。", mode="aigc", assignee="阿柯"),
                _segment("D", "通勤清单放下面，点开对照。", mode="existing"),
            ],
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def _approve_version(client: TestClient, headers: dict[str, str], version_id: str) -> str:
    """把版本走完 Q 通过 + P 通过，返回 P 的 id。"""
    q = client.post(
        SUBMISSIONS,
        json={"versionId": version_id, "platform": "抖音", "account": "小店账号"},
        headers=headers,
    )
    assert q.status_code == 201, q.text
    qid = q.json()["data"]["id"]
    result = client.post(
        f"{SUBMISSIONS}/{qid}/result", json={"result": "approved"}, headers=headers
    )
    assert result.status_code == 200, result.text
    order = client.get(REVIEWS, params={"versionId": version_id}, headers=headers).json()[
        "data"
    ]["items"][0]
    pid = order["id"]
    claim = client.post(f"{REVIEWS}/{pid}/claim", headers=headers)
    assert claim.status_code == 200, claim.text
    gates = client.patch(
        f"{REVIEWS}/{pid}/gates",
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
    assert gates.status_code == 200, gates.text
    decided = client.post(
        f"{REVIEWS}/{pid}/decision",
        json={"decision": "approved"},
        headers=headers,
    )
    assert decided.status_code == 200, decided.text
    return pid


def test_create_work_order_requires_latest_double_approved_version(
    client: TestClient, clean_work_orders: None
) -> None:
    admin = admin_headers(client)
    script = _create_script(client, admin, "通勤外套制作单")
    script_id = script["id"]
    v1 = script["currentVersion"]["id"]

    # 还没有任何通过审稿的版本：可下单为空，直接建单被拒
    eligible0 = client.get(ELIGIBLE, headers=admin)
    assert eligible0.status_code == 200, eligible0.text
    assert eligible0.json()["data"] == []
    early = client.post(ORDERS, json={"versionId": v1}, headers=admin)
    assert early.status_code == 409, early.text
    assert "审稿尚未通过" in early.json()["message"]

    # Q 通过但审稿未通过：仍不可下单
    q = client.post(
        SUBMISSIONS,
        json={"versionId": v1, "platform": "抖音"},
        headers=admin,
    )
    assert q.status_code == 201, q.text
    assert (
        client.post(
            f"{SUBMISSIONS}/{q.json()['data']['id']}/result",
            json={"result": "approved"},
            headers=admin,
        ).status_code
        == 200
    )
    assert client.get(ELIGIBLE, headers=admin).json()["data"] == []
    assert client.post(ORDERS, json={"versionId": v1}, headers=admin).status_code == 409

    # 审稿通过后进入可下单列表
    pid = _approve_version(client, admin, v1)
    eligible = client.get(ELIGIBLE, headers=admin)
    assert eligible.status_code == 200, eligible.text
    rows = eligible.json()["data"]
    assert len(rows) == 1
    row = rows[0]
    assert row["scriptId"] == script_id
    assert row["versionId"] == v1
    assert row["versionNo"] == 1
    assert row["frameworkCode"] == "A+C+D"
    assert row["qCode"].startswith("Q")
    assert row["pId"] == pid
    assert row["pCode"].startswith("P")
    assert row["segmentKeys"] == ["A", "C", "D"]
    assert row["ownerName"]

    # 建单：锁版本 + 复制段位清单（带出脚本里已选的做法与执行人）
    created = client.post(
        ORDERS,
        json={"versionId": v1, "dueAt": "2027-01-10", "note": "按段备料"},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    w = created.json()["data"]
    assert w["code"].startswith("W")
    assert len(w["code"]) == 5
    assert w["status"] == "pending_dispatch"
    assert w["scriptId"] == script_id
    assert w["scriptTitle"] == TITLE_PREFIX + "通勤外套制作单"
    assert w["versionId"] == v1
    assert w["versionNo"] == 1
    assert w["frameworkCode"] == "A+C+D"
    assert w["qCode"].startswith("Q")
    assert w["pCode"].startswith("P")
    assert w["pId"] == pid
    assert w["dueAt"] == "2027-01-10"
    assert w["note"] == "按段备料"
    assert w["ownerName"]
    assert w["progress"] == {
        "total": 3,
        "pending": 3,
        "inProgress": 0,
        "delivered": 0,
        "accepted": 0,
    }
    segments = w["segments"]
    assert [item["segmentKey"] for item in segments] == ["A", "C", "D"]
    assert [item["seq"] for item in segments] == [1, 2, 3]
    assert [item["title"] for item in segments] == ["开头钩子", "卖点口播", "活动 CTA"]
    assert segments[0]["content"] == "早上出门最怕外套一坐就皱。"
    assert segments[0]["visual"] == "A 画面"
    assert segments[0]["subtitle"] == "A 字幕"
    assert segments[0]["method"] == "live"
    assert segments[0]["assigneeId"] == "阿强"
    assert segments[1]["method"] == "aigc"
    assert segments[1]["assigneeId"] == "阿柯"
    assert segments[2]["method"] == "existing"
    assert segments[2]["assigneeId"] == ""
    assert all(item["status"] == "pending" and item["dueAt"] == "" for item in segments)
    assert all(item["effectiveDueAt"] == "2027-01-10" for item in segments)
    assert all(item["libraryAssetId"] == "" and item["materialId"] == "" for item in segments)
    w_id = w["id"]

    # 同一版本已有有效制作单：重复下单被拒，且不再出现在可下单列表
    dup = client.post(ORDERS, json={"versionId": v1}, headers=admin)
    assert dup.status_code == 409, dup.text
    assert "已有有效的制作单" in dup.json()["message"]
    assert client.get(ELIGIBLE, headers=admin).json()["data"] == []

    # 列表与详情
    listed = client.get(ORDERS, params={"status": "pending_dispatch"}, headers=admin)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] >= 1
    assert page["counts"]["pendingDispatch"] >= 1
    item = next(entry for entry in page["items"] if entry["id"] == w_id)
    assert item["code"] == w["code"]
    assert item["progress"]["total"] == 3
    assert client.get(f"{ORDERS}/{w_id}", headers=admin).status_code == 200
    assert client.get(f"{ORDERS}/missing", headers=admin).status_code == 404

    # 脚本改新版本后：旧版本不可再下单；旧制作单仍绑定旧版本快照
    saved = client.post(
        f"{SCRIPTS}/{script_id}/versions",
        json={
            "segments": [
                _segment("A", "新版本开头", mode="live"),
                _segment("C", "新版本卖点", mode="aigc"),
            ]
        },
        headers=admin,
    )
    assert saved.status_code == 201, saved.text
    v2 = saved.json()["data"]["currentVersion"]["id"]
    old_create = client.post(ORDERS, json={"versionId": v1}, headers=admin)
    assert old_create.status_code == 409, old_create.text
    assert "最新版本" in old_create.json()["message"]
    new_create = client.post(ORDERS, json={"versionId": v2}, headers=admin)
    assert new_create.status_code == 409, new_create.text
    assert "审稿尚未通过" in new_create.json()["message"]
    detail = client.get(f"{ORDERS}/{w_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["versionNo"] == 1
    assert [item["segmentKey"] for item in data["segments"]] == ["A", "C", "D"]
    assert data["segments"][1]["content"] == "一件外套三套都能穿。"


def test_update_work_order_and_segments_with_permissions(
    client: TestClient, clean_work_orders: None
) -> None:
    admin = admin_headers(client)
    reader = _user_headers(
        client, admin, ["teardown:read", "page:teardown-work-orders"]
    )
    producer = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:produce", "page:teardown-work-orders"],
    )
    script = _create_script(client, admin, "派发更新演示")
    v1 = script["currentVersion"]["id"]
    _approve_version(client, admin, v1)
    created = client.post(
        ORDERS,
        json={"versionId": v1, "dueAt": "2027-01-10"},
        headers=producer,
    )
    assert created.status_code == 201, created.text
    w = created.json()["data"]
    w_id = w["id"]
    a_seg = w["segments"][0]
    c_seg = w["segments"][1]
    d_seg = w["segments"][2]

    # 只读权限可看列表/可下单版本/详情，但不能建单或修改
    assert client.get(ORDERS, headers=reader).status_code == 200
    assert client.get(ELIGIBLE, headers=reader).status_code == 200
    assert client.get(f"{ORDERS}/{w_id}", headers=reader).status_code == 200
    # 列表支持按制作单编号 / 脚本标题搜索
    by_code = client.get(ORDERS, params={"q": w["code"]}, headers=reader)
    assert by_code.status_code == 200, by_code.text
    assert [item["id"] for item in by_code.json()["data"]["items"]] == [w_id]
    by_title = client.get(
        ORDERS, params={"q": TITLE_PREFIX + "派发更新演示"}, headers=reader
    )
    assert by_title.status_code == 200, by_title.text
    assert w_id in [item["id"] for item in by_title.json()["data"]["items"]]
    missed = client.get(ORDERS, params={"q": "不存在的制作单关键字"}, headers=reader)
    assert missed.json()["data"]["total"] == 0
    assert (
        client.post(ORDERS, json={"versionId": v1}, headers=reader).status_code == 403
    )
    assert (
        client.patch(
            f"{ORDERS}/{w_id}", json={"status": "preparing"}, headers=reader
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{ORDERS}/{w_id}/segments",
            json={"segments": [{"id": a_seg["id"], "status": "in_progress"}]},
            headers=reader,
        ).status_code
        == 403
    )

    # 整单更新：状态/交期/备注
    updated = client.patch(
        f"{ORDERS}/{w_id}",
        json={"status": "preparing", "dueAt": "2027-01-12", "note": "已开始备料"},
        headers=producer,
    )
    assert updated.status_code == 200, updated.text
    ud = updated.json()["data"]
    assert ud["status"] == "preparing"
    assert ud["dueAt"] == "2027-01-12"
    assert ud["note"] == "已开始备料"
    bad_date = client.patch(
        f"{ORDERS}/{w_id}", json={"dueAt": "2027/01/12-bad"}, headers=producer
    )
    assert bad_date.status_code in (400, 422), bad_date.text
    assert (
        client.patch(
            f"{ORDERS}/{w_id}", json={"dueAt": "2027/01/12"}, headers=producer
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"{ORDERS}/{w_id}", json={"status": "unknown"}, headers=producer
        ).status_code
        == 422
    )

    # 段位派发：已有素材引用资产库 ID；非已有素材段不能挂素材；改做法会清空引用
    seg_updated = client.patch(
        f"{ORDERS}/{w_id}/segments",
        json={
            "segments": [
                {
                    "id": d_seg["id"],
                    "method": "existing",
                    "libraryAssetId": "asset-123",
                    "assigneeId": "阿杰",
                    "dueAt": "2027-01-11",
                    "status": "in_progress",
                    "note": "选整套 look 素材",
                },
                {"id": a_seg["id"], "status": "accepted"},
            ]
        },
        headers=producer,
    )
    assert seg_updated.status_code == 200, seg_updated.text
    sd = seg_updated.json()["data"]
    assert sd["progress"] == {
        "total": 3,
        "pending": 1,
        "inProgress": 1,
        "delivered": 0,
        "accepted": 1,
    }
    d_out = next(item for item in sd["segments"] if item["id"] == d_seg["id"])
    assert d_out["method"] == "existing"
    assert d_out["libraryAssetId"] == "asset-123"
    assert d_out["assigneeId"] == "阿杰"
    assert d_out["dueAt"] == "2027-01-11"
    assert d_out["status"] == "in_progress"
    assert d_out["note"] == "选整套 look 素材"
    assert d_out["materialId"] == ""
    a_out = next(item for item in sd["segments"] if item["id"] == a_seg["id"])
    assert a_out["status"] == "accepted"

    # 非已有素材段挂资产 ID -> 400
    bad_asset = client.patch(
        f"{ORDERS}/{w_id}/segments",
        json={
            "segments": [
                {"id": c_seg["id"], "method": "aigc", "libraryAssetId": "asset-x"}
            ]
        },
        headers=producer,
    )
    assert bad_asset.status_code == 400, bad_asset.text
    # 非法交期 / 非法段状态 / 不存在段位
    bad_due = client.patch(
        f"{ORDERS}/{w_id}/segments",
        json={"segments": [{"id": a_seg["id"], "dueAt": "2027/01/11"}]},
        headers=producer,
    )
    assert bad_due.status_code == 400, bad_due.text
    bad_status = client.patch(
        f"{ORDERS}/{w_id}/segments",
        json={"segments": [{"id": c_seg["id"], "status": "mystery"}]},
        headers=producer,
    )
    assert bad_status.status_code == 422, bad_status.text
    missing_seg = client.patch(
        f"{ORDERS}/{w_id}/segments",
        json={"segments": [{"id": "nope", "status": "pending"}]},
        headers=producer,
    )
    assert missing_seg.status_code == 404, missing_seg.text

    # 把已有素材段改成剪辑混剪：自动清空 libraryAssetId
    cleared = client.patch(
        f"{ORDERS}/{w_id}/segments",
        json={"segments": [{"id": d_seg["id"], "method": "edit", "status": "delivered"}]},
        headers=producer,
    )
    assert cleared.status_code == 200, cleared.text
    d_cleared = next(
        item for item in cleared.json()["data"]["segments"] if item["id"] == d_seg["id"]
    )
    assert d_cleared["method"] == "edit"
    assert d_cleared["libraryAssetId"] == ""
    assert d_cleared["status"] == "delivered"

    # 列表状态筛选：整单推进到已交片后按状态筛选
    marked = client.patch(
        f"{ORDERS}/{w_id}", json={"status": "delivered"}, headers=producer
    )
    assert marked.status_code == 200, marked.text
    delivered = client.get(ORDERS, params={"status": "delivered"}, headers=producer)
    assert delivered.status_code == 200, delivered.text
    assert any(item["id"] == w_id for item in delivered.json()["data"]["items"])
    pending_only = client.get(
        ORDERS, params={"status": "waiting_material"}, headers=producer
    )
    assert all(
        item["status"] == "waiting_material"
        for item in pending_only.json()["data"]["items"]
    )

    # 取消制作单后不能再修改；取消后可重新为同一版本建单
    cancelled = client.patch(
        f"{ORDERS}/{w_id}", json={"status": "cancelled"}, headers=producer
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "cancelled"
    assert (
        client.patch(f"{ORDERS}/{w_id}", json={"note": "不能再改"}, headers=producer).status_code
        == 409
    )
    assert (
        client.patch(
            f"{ORDERS}/{w_id}/segments",
            json={"segments": [{"id": a_seg["id"], "status": "pending"}]},
            headers=producer,
        ).status_code
        == 409
    )
    eligible_again = client.get(ELIGIBLE, headers=producer)
    assert any(item["versionId"] == v1 for item in eligible_again.json()["data"])
    recreated = client.post(ORDERS, json={"versionId": v1}, headers=producer)
    assert recreated.status_code == 201, recreated.text
    assert recreated.json()["data"]["code"] != w["code"]


def test_active_work_order_unique_index_blocks_same_version(
    client: TestClient, clean_work_orders: None
) -> None:
    from sqlalchemy.exc import IntegrityError

    admin = admin_headers(client)
    script = _create_script(client, admin, "有效单唯一约束")
    v1 = script["currentVersion"]["id"]
    _approve_version(client, admin, v1)
    created = client.post(ORDERS, json={"versionId": v1}, headers=admin)
    assert created.status_code == 201, created.text

    async def insert_duplicate() -> bool:
        async with get_session_factory()() as session:
            session.add(
                TeardownWorkOrder(
                    code="W9999",
                    script_id=script["id"],
                    version_id=v1,
                    q_id="",
                    p_id="",
                    owner_id="u_001",
                    due_at="",
                    note="",
                    status="pending_dispatch",
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return True
        return False

    assert asyncio.run(insert_duplicate()) is True
