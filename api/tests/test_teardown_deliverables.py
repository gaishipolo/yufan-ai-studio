"""成片（V9.2 06）：上传/回填多条成片、自动已交片、修改、文件读取、谱系与权限。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from urllib.parse import quote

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
    TeardownDeliverable,
    TeardownReviewComment,
    TeardownReviewEvent,
    TeardownReviewOrder,
    TeardownWorkOrder,
    TeardownWorkOrderSegment,
)

DELIVERABLES = "/api/v1/teardown/deliverables"
UPLOAD = DELIVERABLES + "/upload"
WORK_ORDERS = "/api/v1/teardown/work-orders"
SCRIPTS = "/api/v1/teardown/content-scripts"
SUBMISSIONS = "/api/v1/teardown/card-submissions"
REVIEWS = "/api/v1/teardown/review-orders"
TITLE_PREFIX = "dv-test-"

BENCH_A = {
    "reportId": "rep-1",
    "itemId": "item-1",
    "segmentIndex": 0,
    "shotId": "sh-6",
    "label": "场景钩子",
    "itemTitle": "通勤外套",
    "startSec": 0,
    "endSec": 4,
    "excerpt": "一坐下就皱",
}
BENCH_C = {
    "reportId": "rep-2",
    "itemId": "item-2",
    "segmentIndex": 1,
    "shotId": "sh-2",
    "label": "卖点口播",
    "itemTitle": "通勤外套",
    "startSec": 4,
    "endSec": 24,
    "excerpt": "一件外套三套都能穿",
}


def _segment(key: str, content: str, *, benchmark: list[dict] | None = None) -> dict:
    return {
        "key": key,
        "benchmark": benchmark or [],
        "content": content,
        "visual": f"{key} 画面",
        "subtitle": f"{key} 字幕",
        "assign": {"mode": "live" if key == "A" else "aigc", "assigneeId": "阿强"},
    }


@pytest.fixture()
def clean_deliverables() -> Iterator[None]:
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
    code = "dvrole" + suffix()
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
            "category": "口播",
            "segments": [
                _segment("A", "早上出门最怕外套一坐就皱。", benchmark=[BENCH_A]),
                _segment("C", "一件外套三套都能穿。", benchmark=[BENCH_C]),
                _segment("D", "通勤清单放下面，点开对照。"),
            ],
            # 顶层也放一份 A，用于验证谱系引用去重
            "references": [BENCH_A],
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def _approve_version(client: TestClient, headers: dict[str, str], version_id: str) -> None:
    q = client.post(
        SUBMISSIONS,
        json={"versionId": version_id, "platform": "抖音", "account": "小店账号"},
        headers=headers,
    )
    assert q.status_code == 201, q.text
    result = client.post(
        f"{SUBMISSIONS}/{q.json()['data']['id']}/result",
        json={"result": "approved"},
        headers=headers,
    )
    assert result.status_code == 200, result.text
    order = client.get(REVIEWS, params={"versionId": version_id}, headers=headers).json()[
        "data"
    ]["items"][0]
    pid = order["id"]
    assert client.post(f"{REVIEWS}/{pid}/claim", headers=headers).status_code == 200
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
        json={"decision": "approved", "summaryNote": "内容通过"},
        headers=headers,
    )
    assert decided.status_code == 200, decided.text


def test_deliverable_backfill_multi_upload_and_lineage(
    client: TestClient, clean_deliverables: None
) -> None:
    admin = admin_headers(client)
    script = _create_script(client, admin, "通勤外套成片")
    script_id = script["id"]
    v1 = script["currentVersion"]["id"]
    _approve_version(client, admin, v1)
    work = client.post(
        WORK_ORDERS, json={"versionId": v1, "dueAt": "2027-01-10"}, headers=admin
    )
    assert work.status_code == 201, work.text
    w = work.json()["data"]
    w_id = w["id"]

    assert client.get(DELIVERABLES, params={"workOrderId": w_id}, headers=admin).json()["data"][
        "total"
    ] == 0

    # 上传成片文件到现有存储
    video_bytes = b"fake-mp4-bytes-for-deliverable"
    uploaded = client.post(
        UPLOAD,
        content=video_bytes,
        headers={
            **admin,
            "Content-Type": "video/mp4",
            "X-File-Name": quote("成片 初版.mp4"),
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    up = uploaded.json()["data"]
    assert up["storageKey"].startswith("teardown/deliverables/")
    assert up["storageKey"].endswith(".mp4")
    assert up["fileName"] == "成片 初版.mp4"
    assert up["sizeBytes"] == len(video_bytes)

    # 回填成片 F1（链接 + 文件都有）；第一条成片自动把制作单置为已交片
    created = client.post(
        DELIVERABLES,
        json={
            "workOrderId": w_id,
            "linkUrl": "https://example.com/f1",
            "storageKey": up["storageKey"],
            "fileName": up["fileName"],
            "actualMethod": "mixcut",
            "durationSec": 31.5,
            "note": "第一版成片",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    f1 = created.json()["data"]
    assert f1["code"].startswith("F")
    assert len(f1["code"]) == 5
    assert f1["workOrderId"] == w_id
    assert f1["workOrderCode"] == w["code"]
    assert f1["scriptTitle"] == TITLE_PREFIX + "通勤外套成片"
    assert f1["versionId"] == v1
    assert f1["versionNo"] == 1
    assert f1["frameworkCode"] == "A+C+D"
    assert f1["linkUrl"] == "https://example.com/f1"
    assert f1["storageKey"] == up["storageKey"]
    assert f1["fileName"] == "成片 初版.mp4"
    assert f1["actualMethod"] == "mixcut"
    assert f1["durationSec"] == 31.5
    assert f1["note"] == "第一版成片"
    assert f1["deliveredByName"]
    assert f1["deliveredAt"]
    assert f1["recheckStatus"] is None
    f1_id = f1["id"]
    w_after = client.get(f"{WORK_ORDERS}/{w_id}", headers=admin).json()["data"]
    assert w_after["status"] == "delivered"

    # 详情谱系：F → W → P → Q → S·v → 对标引用（去重）
    detail = client.get(f"{DELIVERABLES}/{f1_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    lineage = data["lineage"]
    assert lineage["workOrder"]["code"] == w["code"]
    assert lineage["workOrder"]["status"] == "delivered"
    assert [s["segmentKey"] for s in lineage["workOrder"]["segments"]] == ["A", "C", "D"]
    assert lineage["workOrder"]["segments"][0]["assigneeId"] == "阿强"
    assert lineage["reviewOrder"]["status"] == "approved"
    assert lineage["reviewOrder"]["summaryNote"] == "内容通过"
    assert lineage["reviewOrder"]["comments"] == []
    assert lineage["submission"]["status"] == "approved"
    assert lineage["submission"]["platform"] == "抖音"
    assert lineage["submission"]["account"] == "小店账号"
    assert lineage["script"]["id"] == script_id
    assert lineage["script"]["title"] == TITLE_PREFIX + "通勤外套成片"
    assert lineage["script"]["category"] == "口播"
    assert lineage["version"]["id"] == v1
    assert lineage["version"]["versionNo"] == 1
    assert lineage["version"]["frameworkCode"] == "A+C+D"
    assert [s["key"] for s in lineage["version"]["segments"]] == ["A", "C", "D"]
    refs = lineage["references"]
    assert len(refs) == 2
    assert {ref["reportId"] for ref in refs} == {"rep-1", "rep-2"}
    bench_a = next(ref for ref in refs if ref["reportId"] == "rep-1")
    assert bench_a["itemId"] == "item-1"
    assert bench_a["shotId"] == "sh-6"
    assert bench_a["startSec"] == 0
    assert bench_a["endSec"] == 4
    assert bench_a["excerpt"] == "一坐下就皱"

    # 上传文件可读取
    file_resp = client.get(f"{DELIVERABLES}/{f1_id}/file", headers=admin)
    assert file_resp.status_code == 200, file_resp.text
    assert file_resp.content == video_bytes
    assert "video/mp4" in file_resp.headers.get("content-type", "")

    # 同一制作单回填第二条成片（只填链接）；不重复改制作单状态
    second = client.post(
        DELIVERABLES,
        json={
            "workOrderId": w_id,
            "linkUrl": "https://example.com/f2",
            "actualMethod": "live",
            "note": "实拍备选",
        },
        headers=admin,
    )
    assert second.status_code == 201, second.text
    f2 = second.json()["data"]
    assert int(f2["code"][1:]) > int(f1["code"][1:])
    assert f2["storageKey"] == ""
    assert f2["fileName"] == ""
    assert f2["durationSec"] is None
    assert f2["workOrderId"] == w_id
    assert client.get(f"{DELIVERABLES}/{f2['id']}/file", headers=admin).status_code == 404

    # 列表与筛选/分页
    listed = client.get(DELIVERABLES, params={"workOrderId": w_id}, headers=admin)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 2
    assert {item["id"] for item in page["items"]} == {f1_id, f2["id"]}
    by_script = client.get(DELIVERABLES, params={"scriptId": script_id}, headers=admin)
    assert by_script.json()["data"]["total"] == 2
    first_page = client.get(
        DELIVERABLES, params={"workOrderId": w_id, "pageSize": 1}, headers=admin
    )
    assert len(first_page.json()["data"]["items"]) == 1
    assert client.get(f"{DELIVERABLES}/missing", headers=admin).status_code == 404

    # 修改成片：只留文件清空链接、改实际做法/时长/备注
    patched = client.patch(
        f"{DELIVERABLES}/{f1_id}",
        json={
            "linkUrl": "",
            "actualMethod": "other",
            "durationSec": None,
            "note": "只留上传文件",
        },
        headers=admin,
    )
    assert patched.status_code == 200, patched.text
    patched_data = patched.json()["data"]
    assert patched_data["linkUrl"] == ""
    assert patched_data["storageKey"] == up["storageKey"]
    assert patched_data["actualMethod"] == "other"
    assert patched_data["durationSec"] is None
    assert patched_data["note"] == "只留上传文件"
    assert client.get(f"{DELIVERABLES}/{f1_id}/file", headers=admin).content == video_bytes


def test_deliverable_validation_and_permissions(
    client: TestClient, clean_deliverables: None
) -> None:
    admin = admin_headers(client)
    reader = _user_headers(
        client, admin, ["teardown:read", "page:teardown-deliverables"]
    )
    producer = _user_headers(
        client,
        admin,
        [
            "teardown:read",
            "teardown:produce",
            "page:teardown-deliverables",
            "page:teardown-work-orders",
        ],
    )
    script = _create_script(client, admin, "权限与校验演示")
    v1 = script["currentVersion"]["id"]
    _approve_version(client, admin, v1)
    work = client.post(WORK_ORDERS, json={"versionId": v1}, headers=admin)
    assert work.status_code == 201, work.text
    w = work.json()["data"]
    w_id = w["id"]

    # 空上传 / 缺链接与文件 / 非法做法 / 非法存储 key
    assert (
        client.post(
            UPLOAD,
            content=b"",
            headers={**producer, "X-File-Name": quote("空.mp4")},
        ).status_code
        == 400
    )
    assert (
        client.post(
            DELIVERABLES,
            json={"workOrderId": w_id, "actualMethod": "live"},
            headers=producer,
        ).status_code
        == 400
    )
    assert (
        client.post(
            DELIVERABLES,
            json={
                "workOrderId": w_id,
                "linkUrl": "https://example.com/x",
                "actualMethod": "unknown",
            },
            headers=producer,
        ).status_code
        == 422
    )
    bad_key = client.post(
        DELIVERABLES,
        json={
            "workOrderId": w_id,
            "storageKey": "other/key.mp4",
            "actualMethod": "aigc",
        },
        headers=producer,
    )
    assert bad_key.status_code == 400, bad_key.text
    missing_work = client.post(
        DELIVERABLES,
        json={
            "workOrderId": "nope",
            "linkUrl": "https://example.com/x",
            "actualMethod": "aigc",
        },
        headers=producer,
    )
    assert missing_work.status_code == 404, missing_work.text

    # 只读账号可看列表/详情/文件但不可上传/回填/修改
    created = client.post(
        DELIVERABLES,
        json={
            "workOrderId": w_id,
            "linkUrl": "https://example.com/ok",
            "actualMethod": "aigc",
        },
        headers=producer,
    )
    assert created.status_code == 201, created.text
    fid = created.json()["data"]["id"]
    assert client.get(DELIVERABLES, headers=reader).status_code == 200
    assert client.get(f"{DELIVERABLES}/{fid}", headers=reader).status_code == 200
    assert (
        client.post(
            UPLOAD,
            content=b"bytes",
            headers={**reader, "X-File-Name": quote("只读.mp4")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            DELIVERABLES,
            json={
                "workOrderId": w_id,
                "linkUrl": "https://example.com/reader",
                "actualMethod": "live",
            },
            headers=reader,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{DELIVERABLES}/{fid}",
            json={"note": "只读不能改"},
            headers=reader,
        ).status_code
        == 403
    )

    # 修改时清空链接且无文件 -> 400；非法 key -> 400
    assert (
        client.patch(
            f"{DELIVERABLES}/{fid}", json={"linkUrl": ""}, headers=producer
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"{DELIVERABLES}/{fid}",
            json={"storageKey": "teardown/other/x.mp4"},
            headers=producer,
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"{DELIVERABLES}/{fid}",
            json={"linkUrl": "", "storageKey": "", "file_name": ""},
            headers=producer,
        ).status_code
        == 400
    )

    # 已取消制作单不能回填成片
    cancelled = client.patch(
        f"{WORK_ORDERS}/{w_id}", json={"status": "cancelled"}, headers=admin
    )
    assert cancelled.status_code == 200, cancelled.text
    blocked = client.post(
        DELIVERABLES,
        json={
            "workOrderId": w_id,
            "linkUrl": "https://example.com/after-cancel",
            "actualMethod": "live",
        },
        headers=producer,
    )
    assert blocked.status_code == 409, blocked.text
    assert "已取消" in blocked.json()["message"]


def test_locked_documents_keep_version_framework_code(
    client: TestClient, clean_deliverables: None
) -> None:
    admin = admin_headers(client)
    script = _create_script(client, admin, "锁版本框架码")
    script_id = script["id"]
    v1 = script["currentVersion"]["id"]
    _approve_version(client, admin, v1)
    work = client.post(WORK_ORDERS, json={"versionId": v1}, headers=admin)
    assert work.status_code == 201, work.text
    w = work.json()["data"]
    w_id = w["id"]
    assert w["frameworkCode"] == "A+C+D"
    created = client.post(
        DELIVERABLES,
        json={
            "workOrderId": w_id,
            "linkUrl": "https://example.com/framework",
            "actualMethod": "mixcut",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    f_id = created.json()["data"]["id"]

    # 保存 v2 改成 A+B：脚本当前框架码更新，但旧 P/W/F/谱系必须保持 v1 的 A+C+D
    saved = client.post(
        f"{SCRIPTS}/{script_id}/versions",
        json={
            "segments": [_segment("A", "新版 A"), _segment("B", "新版 B")],
            "references": [],
        },
        headers=admin,
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["data"]["frameworkCode"] == "A+B"

    order = client.get(
        REVIEWS, params={"versionId": v1}, headers=admin
    ).json()["data"]["items"][0]
    assert order["frameworkCode"] == "A+C+D"
    p_detail = client.get(f"{REVIEWS}/{order['id']}", headers=admin)
    assert p_detail.json()["data"]["frameworkCode"] == "A+C+D"
    w_after = client.get(f"{WORK_ORDERS}/{w_id}", headers=admin)
    assert w_after.json()["data"]["frameworkCode"] == "A+C+D"
    d_item = client.get(DELIVERABLES, params={"workOrderId": w_id}, headers=admin)
    assert d_item.json()["data"]["items"][0]["frameworkCode"] == "A+C+D"
    d_detail = client.get(f"{DELIVERABLES}/{f_id}", headers=admin)
    lineage = d_detail.json()["data"]["lineage"]
    assert lineage["version"]["frameworkCode"] == "A+C+D"
