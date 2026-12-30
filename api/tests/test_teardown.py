"""创意拆解最小闭环：内置词表/模板、上传校验、报告创建与改标签、流水线归一与模型选择。"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.exceptions import BadRequest
from db.session import get_session_factory
from infra.llm import LlmImagePart, LlmTextPart
from infra.llm.providers.openai_compatible import wire_content
from modules.teardown import pipeline, worker
from modules.teardown.builtin import G_FORM, G_STRUCTURE
from modules.teardown.models import (
    TeardownItem,
    TeardownReport,
    TeardownReportOriginal,
    TeardownScript,
)


def _add_item(item_id: str, *, import_status: str = "ready") -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="测试视频",
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status=import_status,
                )
            )
            await session.commit()

    asyncio.run(run())


def _add_report(
    report_id: str, item_id: str, *, status: str, result: dict[str, Any] | None = None
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="参考图式创意拆解",
                    template_snapshot=pipeline_spec(),
                    status=status,
                    stage="done" if status in ("succeeded", "failed") else "preflight",
                    result=result,
                    warnings=[],
                )
            )
            await session.commit()

    asyncio.run(run())


def pipeline_spec() -> dict[str, Any]:
    from modules.teardown.builtin import builtin_template_spec

    return builtin_template_spec()


def _report_result() -> dict[str, Any]:
    return {
        "transcript_language": "zh",
        "translated": True,
        "transcript_segments": [],
        "shots": [
            {
                "index": 1,
                "start_sec": 0.0,
                "end_sec": 10.0,
                "segment_index": 0,
                "transcript_original": "",
                "transcript_zh": "",
                "on_screen_text": [],
                "proven_selling_points": "",
                "function_tags": [{"tag_id": "t-34", "name": "产品展示"}],
                "fields": {"visual": "画面"},
                "keyframe_seed": "s1",
            }
        ],
        "structure_segments": [
            {
                "index": 0,
                "start_sec": 0.0,
                "end_sec": 10.0,
                "tag_id": "t-04",
                "label": "引出产品",
                "stage": "opening",
            }
        ],
        "video_fields": [],
        "video_tags": [
            {
                "group_id": G_FORM,
                "group_name": "创意形式",
                "selection_mode": "multi",
                "ai_selectable": True,
                "tags": [],
            }
        ],
        "warnings": [],
    }


def _cleanup(item_id: str, report_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownReportOriginal).where(
                    TeardownReportOriginal.report_id == report_id
                )
            )
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    asyncio.run(run())


def test_report_feedback_upsert_edit_cancel_and_visibility(
    client: TestClient, api: str
) -> None:
    """报告反馈：点踩 + 选填评价，可修改/取消；所有能看结果的用户可见。"""
    from library_support import make_user

    from modules.teardown.models import TeardownReportFeedback

    item_id = "tdtestitem00000000000000000072"
    report_id = "tdtestreport000000000000000072"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownReportFeedback).where(TeardownReportFeedback.item_id == item_id)
            )
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    url = api + f"/teardown/reports/{report_id}/feedback"
    try:
        empty = client.get(url)
        assert empty.status_code == 200, empty.text
        assert empty.json()["data"] == {"items": [], "total": 0, "likeTotal": 0}

        # 点踩 + 评价
        created = client.put(url, json={"comment": "镜头分错了"})
        assert created.status_code == 200, created.text
        data = created.json()["data"]
        assert data["total"] == 1
        assert data["items"][0]["comment"] == "镜头分错了"
        assert data["items"][0]["userId"]
        assert data["items"][0]["userName"]

        # 再次提交是修改评价，不新增第二条
        edited = client.put(url, json={"comment": "结构不对"})
        data = edited.json()["data"]
        assert data["total"] == 1
        assert data["items"][0]["comment"] == "结构不对"

        # 另一个用户只点踩不写评价：两条，各自只能改自己的
        login = client.post(
            f"{api}/identity/login",
            json={"username": "admin", "password": "admin@12345"},
        )
        assert login.status_code == 200, login.text
        admin_headers = {
            "Authorization": "Bearer " + login.json()["data"]["accessToken"]
        }
        other, other_headers = make_user(client, admin_headers, ["teardown:read"])
        added = client.put(url, json={"comment": ""}, headers=other_headers)
        assert added.status_code == 200, added.text
        data = added.json()["data"]
        assert data["total"] == 2
        assert any(
            item["userId"] == other["id"] and item["comment"] == ""
            for item in data["items"]
        )
        # 只读用户也能看到全部评价
        listed = client.get(url, headers=other_headers)
        assert listed.json()["data"]["total"] == 2
        # 自己那条仍是自己的评价，没被别人覆盖
        assert any(item["comment"] == "结构不对" for item in data["items"])

        # 取消自己的点踩：只删自己那条
        cleared = client.delete(url, headers=other_headers)
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["data"]["total"] == 1
        # 幂等：再取消一次仍成功
        again = client.delete(url, headers=other_headers)
        assert again.status_code == 200
        assert again.json()["data"]["total"] == 1

        # 评价超过 1000 字被拒绝
        too_long = client.put(url, json={"comment": "字" * 1001})
        assert too_long.status_code == 422

        # 不存在的报告 404
        missing = client.get(api + "/teardown/reports/not-found/feedback")
        assert missing.status_code == 404
    finally:
        asyncio.run(cleanup())


def test_report_feedback_like_dislike_are_mutually_exclusive(
    client: TestClient, api: str
) -> None:
    """点赞/点踩互斥：同一用户同一报告只保留一条，可切换；点赞不保存评价。"""
    from modules.teardown.models import TeardownReportFeedback

    item_id = "tdtestitem00000000000000000073"
    report_id = "tdtestreport000000000000000073"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownReportFeedback).where(TeardownReportFeedback.item_id == item_id)
            )
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    url = api + f"/teardown/reports/{report_id}/feedback"
    try:
        liked = client.put(url, json={"kind": "like", "comment": "应被忽略"})
        assert liked.status_code == 200, liked.text
        data = liked.json()["data"]
        assert data["likeTotal"] == 1 and data["total"] == 0
        assert data["items"][0]["kind"] == "like"
        assert data["items"][0]["comment"] == ""

        # 切换为点踩：同一条记录改类型，带评价
        disliked = client.put(url, json={"kind": "dislike", "comment": "分镜理解错了"})
        data = disliked.json()["data"]
        assert data["likeTotal"] == 0 and data["total"] == 1
        assert len(data["items"]) == 1
        assert data["items"][0]["kind"] == "dislike"
        assert data["items"][0]["comment"] == "分镜理解错了"

        # 再切回点赞：评价清空
        again = client.put(url, json={"kind": "like"})
        data = again.json()["data"]
        assert data["likeTotal"] == 1 and data["total"] == 0
        assert data["items"][0]["comment"] == ""

        # 非法类型 422
        bad = client.put(url, json={"kind": "love"})
        assert bad.status_code == 422

        # 取消：整条删除
        cleared = client.delete(url)
        data = cleared.json()["data"]
        assert data["likeTotal"] == 0 and data["total"] == 0 and data["items"] == []
    finally:
        asyncio.run(cleanup())


def test_report_feedback_ops_queue_and_handle(client: TestClient, api: str) -> None:
    """运维闭环：点踩队列按处理状态筛选，标记已处理带备注与处理人，可重新打开。"""
    from library_support import make_user

    from modules.teardown.models import TeardownReportFeedback

    item_id = "tdtestitem00000000000000000074"
    report_id = "tdtestreport000000000000000074"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownReportFeedback).where(TeardownReportFeedback.item_id == item_id)
            )
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    feedback_url = api + f"/teardown/reports/{report_id}/feedback"
    ops_url = api + "/teardown/feedback"
    try:
        # 默认账号（演示超管）点踩；另一条点赞不进入处理队列
        resp = client.put(feedback_url, json={"kind": "dislike", "comment": "整体结构不对"})
        mine = resp.json()["data"]
        fb_id = mine["items"][0]["id"]

        login = client.post(
            f"{api}/identity/login",
            json={"username": "admin", "password": "admin@12345"},
        )
        admin_headers = {"Authorization": "Bearer " + login.json()["data"]["accessToken"]}
        # 没有 page:ops 的普通只读账号：看报告反馈可以，进运维队列 403
        _plain, plain_headers = make_user(client, admin_headers, ["teardown:read"])
        denied = client.get(ops_url, headers=plain_headers)
        assert denied.status_code == 403
        assert "page:ops" in denied.json()["message"]
        # 带 page:ops 的账号可以处理
        ops_user, ops_headers = make_user(client, admin_headers, ["page:ops", "teardown:read"])

        listed = client.get(ops_url, params={"status": "open"}, headers=ops_headers)
        assert listed.status_code == 200, listed.text
        data = listed.json()["data"]
        row = next(item for item in data["items"] if item["id"] == fb_id)
        assert row["itemTitle"] == "测试视频"
        assert row["comment"] == "整体结构不对"
        assert row["handled"] is False and row["handledNote"] == ""
        assert data["openTotal"] >= 1

        handled = client.put(
            f"{api}/teardown/feedback/{fb_id}/handle",
            json={"handled": True, "note": "已调整拆解提示词"},
            headers=ops_headers,
        )
        assert handled.status_code == 200, handled.text
        row = handled.json()["data"]
        assert row["handled"] is True
        assert row["handledNote"] == "已调整拆解提示词"
        assert row["handledBy"] == ops_user["id"]
        assert row["handledByName"]
        assert row["handledAt"]

        # 已处理队列里有它，待处理队列里没有
        handled_list = client.get(ops_url, params={"status": "handled"}, headers=ops_headers)
        assert any(item["id"] == fb_id for item in handled_list.json()["data"]["items"])
        open_list = client.get(ops_url, params={"status": "open"}, headers=ops_headers)
        assert all(item["id"] != fb_id for item in open_list.json()["data"]["items"])

        # 用户改了评价 → 处理结论作废，重新回到待处理
        edited = client.put(
            feedback_url, json={"kind": "dislike", "comment": "补充：逐镜头也有问题"}
        )
        assert edited.status_code == 200
        open_list = client.get(ops_url, params={"status": "open"}, headers=ops_headers)
        row = next(item for item in open_list.json()["data"]["items"] if item["id"] == fb_id)
        assert row["handled"] is False and row["handledNote"] == ""

        # 重新标记后可以撤销处理（重新打开）
        client.put(
            f"{api}/teardown/feedback/{fb_id}/handle",
            json={"handled": True, "note": "已处理"},
            headers=ops_headers,
        )
        reopened = client.put(
            f"{api}/teardown/feedback/{fb_id}/handle",
            json={"handled": False},
            headers=ops_headers,
        )
        assert reopened.status_code == 200
        assert reopened.json()["data"]["handled"] is False
        assert reopened.json()["data"]["handledNote"] == ""

        # 不存在的反馈 404；非法状态 400
        missing = client.put(
            api + "/teardown/feedback/nope/handle", json={"handled": True}, headers=ops_headers
        )
        assert missing.status_code == 404
        assert client.get(ops_url, params={"status": "xx"}, headers=ops_headers).status_code == 400
    finally:
        asyncio.run(cleanup())


def test_builtin_taxonomy_and_template_registered(client: TestClient, api: str) -> None:
    groups = client.get(api + "/teardown/tag-groups")
    assert groups.status_code == 200
    data = groups.json()["data"]
    assert len(data) == 7
    structure = next(g for g in data if g["id"] == G_STRUCTURE)
    assert structure["selectionMode"] == "single"
    assert {t["stage"] for t in structure["tags"]} == {"opening", "middle", "ending"}
    assert sum(len(g["tags"]) for g in data) == 40

    templates = client.get(api + "/teardown/templates")
    assert templates.status_code == 200
    builtin = next(t for t in templates.json()["data"] if t["id"] == "builtin")
    assert builtin["builtIn"] is True
    assert [f["key"] for f in builtin["spec"]["videoFields"]] == [
        "hook_5s",
        "mid_selling_points",
        "ending_guide",
        "price_mechanism",
        "audience",
        "viral_attribution",
        "content_direction",
        "product_info",
        "core_selling_points",
        "pain_points",
        "trust_evidence",
    ]
    by_key = {f["key"]: f for f in builtin["spec"]["videoFields"]}
    assert by_key["core_selling_points"]["type"] == "list"
    for key in ("content_direction", "product_info", "pain_points", "trust_evidence"):
        assert by_key[key]["type"] == "text"


def test_upload_rejects_empty_and_invalid_video(client: TestClient, api: str) -> None:
    empty = client.post(
        api + "/teardown/creative/upload", content=b"", headers={"X-File-Name": "a.mp4"}
    )
    assert empty.status_code == 400
    bad = client.post(
        api + "/teardown/creative/upload", content=b"not a video", headers={"X-File-Name": "a.mp4"}
    )
    assert bad.status_code == 400
    message = bad.json()["message"]
    assert "视频无法解析" in message
    assert "AppData" not in message and "upload.bin" not in message


def test_creative_item_exposes_owner_name(client: TestClient, api: str) -> None:
    """创意库列表与详情返回归属用户（display_name，空则退回用户名）。"""
    from modules.identity.models import User

    item_id = "tdtestitem00000000000000000099"
    user_id = "tdtestowner000000000000000099"

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                User(
                    id=user_id,
                    username="owner_demo",
                    display_name="归属测试员",
                    password_hash="scrypt$1024$8$1$00$00",
                )
            )
            session.add(
                TeardownItem(
                    id=item_id,
                    owner_id=user_id,
                    title="归属测试视频",
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                )
            )
            await session.commit()

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.execute(delete(User).where(User.id == user_id))
            await session.commit()

    asyncio.run(seed())
    try:
        listed = client.get(api + "/teardown/creative/items")
        assert listed.status_code == 200, listed.text
        rows = listed.json()["data"]
        row = next(item for item in rows if item["id"] == item_id)
        assert row["ownerId"] == user_id
        assert row["ownerName"] == "归属测试员"

        detail = client.get(api + f"/teardown/creative/items/{item_id}")
        assert detail.status_code == 200, detail.text
        item = detail.json()["data"]
        assert item["ownerId"] == user_id
        assert item["ownerName"] == "归属测试员"
    finally:
        asyncio.run(cleanup())


def test_creative_library_pagination_and_facets(client: TestClient, api: str) -> None:
    """分页列表：limit/offset、服务端筛选、分面/归属计数与对比统计；不影响旧列表接口。"""
    keyword = "分页测试关键词xyz"
    ids = [
        "tdtestlib00000000000000000001",
        "tdtestlib00000000000000000002",
        "tdtestlib00000000000000000003",
    ]
    report_id = "tdtestlibrep00000000000000001"

    async def seed() -> None:
        async with get_session_factory()() as session:
            for index, iid in enumerate(ids):
                session.add(
                    TeardownItem(
                        id=iid,
                        title=f"分页测试素材{index + 1}",
                        duration_sec=10.0,
                        storage_key=f"teardown/uploads/{iid}.mp4",
                        cover_seed=f"up-{iid[:8]}",
                        import_status="ready",
                        search_text=keyword,
                    )
                )
            result = _report_result()
            result["video_tags"] = [
                {
                    "group_id": "g-form",
                    "group_name": "创意形式",
                    "tags": [{"tag_id": "t-14", "name": "口播"}],
                },
                {
                    "group_id": "g-tech-open",
                    "group_name": "开头手法",
                    "tags": [{"tag_id": "t-34", "name": "产品展示"}],
                },
            ]
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=ids[0],
                    template_id="builtin",
                    template_revision=1,
                    template_name="参考图式创意拆解",
                    template_snapshot=pipeline_spec(),
                    status="succeeded",
                    stage="done",
                    result=result,
                    warnings=[],
                )
            )
            await session.commit()

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(ids)))
            await session.commit()

    asyncio.run(seed())
    try:
        first = client.get(
            api + "/teardown/creative/library",
            params={"q": keyword, "owner": "all", "limit": 2, "offset": 0},
        )
        assert first.status_code == 200, first.text
        data = first.json()["data"]
        assert data["total"] == 3 and data["scopeTotal"] == 3 and len(data["items"]) == 2
        assert data["facets"]["product"]["__none__"] == 3
        assert data["facets"]["form"]["口播"] == 1
        assert data["facets"]["technique"]["产品展示"] == 1
        assert data["ownerCounts"]["all"] == 3
        assert data["compare"]["product"][0]["count"] == 3
        assert data["compare"]["product"][0]["avgDuration"] == 10.0

        second = client.get(
            api + "/teardown/creative/library",
            params={"q": keyword, "owner": "all", "limit": 2, "offset": 2},
        )
        assert second.status_code == 200, second.text
        page2 = second.json()["data"]
        assert len(page2["items"]) == 1
        seen = {item["id"] for item in data["items"]} | {item["id"] for item in page2["items"]}
        assert seen == set(ids)

        filtered = client.get(
            api + "/teardown/creative/library",
            params={"q": keyword, "owner": "all", "formTags": "口播"},
        )
        assert filtered.status_code == 200, filtered.text
        fdata = filtered.json()["data"]
        assert fdata["total"] == 1 and [i["id"] for i in fdata["items"]] == [ids[0]]
        assert fdata["items"][0]["tags"]["form"] == ["口播"]
        assert fdata["facets"]["form"]["口播"] == 1  # 分面排除自身筛选

        legacy = client.get(api + "/teardown/creative/items")
        assert legacy.status_code == 200 and isinstance(legacy.json()["data"], list)
    finally:
        asyncio.run(cleanup())


def test_report_lifecycle_and_tag_update(client: TestClient, api: str) -> None:
    item_id = "tdtestitem00000000000000000001"
    report_id = "tdtestreport000000000000000001"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())
    try:
        listed = client.get(api + f"/teardown/creative/items/{item_id}")
        assert listed.status_code == 200
        item = listed.json()["data"]
        assert item["status"] == "completed"
        assert item["shotCount"] == 1
        assert item["structureFormula"] == "引出产品(0.0-10.0s)"

        updated = client.put(
            api + f"/teardown/reports/{report_id}/tags",
            json={
                "videoTags": [{"groupId": G_FORM, "tagIds": ["t-14"]}],
                "shotFunctionTags": [{"shotIndex": 1, "tagIds": ["t-34", "t-35"]}],
                "segmentTags": [{"segmentIndex": 0, "tagId": "t-05"}],
            },
        )
        assert updated.status_code == 200
        result = updated.json()["data"]["result"]
        assert result["structureSegments"][0]["label"] == "实测演示"
        assert result["structureSegments"][0]["stage"] == "middle"
        assert [t["name"] for t in result["shots"][0]["functionTags"]] == ["产品展示", "使用演示"]
        assert result["videoTags"][0]["tags"] == [{"tagId": "t-14", "name": "口播"}]

        invalid = client.put(
            api + f"/teardown/reports/{report_id}/tags",
            json={"videoTags": [{"groupId": G_FORM, "tagIds": ["t-01"]}]},
        )
        assert invalid.status_code == 400

        cleared = client.put(
            api + f"/teardown/reports/{report_id}/tags",
            json={"segmentTags": [{"segmentIndex": 0, "tagId": None}]},
        )
        assert cleared.status_code == 200
        cleared_result = cleared.json()["data"]["result"]
        assert cleared_result["structureSegments"][0]["tagId"] is None
        assert any("结构段落缺少" in w for w in cleared_result["warnings"])
    finally:
        _cleanup(item_id, report_id)


def test_report_edits_refresh_item_feature_and_delete_cleans_it(
    client: TestClient, api: str
) -> None:
    """人工改标签 / 修订 / 恢复 / 删除后，成片级特征表跟着刷新或清理（复盘池读它）。"""
    from modules.teardown.features import build_item_feature, upsert_item_feature
    from modules.teardown.models import TeardownItemFeature

    item_id = "tdtestitem00000000000000000201"
    report_id = "tdtestreport000000000000000201"
    _add_item(item_id)
    result = _report_result()
    result["video_fields"] = [
        {
            "key": "hook_5s",
            "label": "5秒钩子",
            "type": "text",
            "source": "text",
            "badge": "",
            "value": "旧钩子",
        }
    ]
    _add_report(report_id, item_id, status="succeeded", result=result)

    async def seed_feature() -> None:
        async with get_session_factory()() as session:
            await upsert_item_feature(
                session,
                build_item_feature(
                    item_id=item_id,
                    yyt_video_id="",
                    report_id="stale-report",
                    template_revision=0,
                    duration_sec=10.0,
                    result=None,
                ),
            )
            await session.commit()

    async def read_feature() -> dict[str, Any] | None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItemFeature, item_id)
            if row is None:
                return None
            return {
                "report_id": row.report_id,
                "form_tags": list(row.form_tags or []),
                "hook_5s": row.hook_5s,
            }

    async def drop_feature() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItemFeature, item_id)
            if row is not None:
                await session.delete(row)
                await session.commit()

    asyncio.run(seed_feature())
    try:
        base = api + f"/teardown/reports/{report_id}"
        # 改整条标签 → 特征 form_tags 跟着变
        tagged = client.put(
            base + "/tags",
            json={"videoTags": [{"groupId": G_FORM, "tagIds": ["t-14"]}]},
        )
        assert tagged.status_code == 200, tagged.text
        after_tags = asyncio.run(read_feature())
        assert after_tags is not None
        assert after_tags["report_id"] == report_id
        assert after_tags["form_tags"] == ["口播"]

        # 修订整条字段 → 特征 hook_5s 跟着变
        revised = client.put(
            base + "/revision",
            json={"videoFields": [{"key": "hook_5s", "value": "新钩子"}]},
        )
        assert revised.status_code == 200, revised.text
        after_revise = asyncio.run(read_feature())
        assert after_revise is not None and after_revise["hook_5s"] == "新钩子"

        # 恢复 AI 原值 → 特征回到旧值
        restored = client.post(base + "/restore", json={"videoFields": ["hook_5s"]})
        assert restored.status_code == 200, restored.text
        after_restore = asyncio.run(read_feature())
        assert after_restore is not None and after_restore["hook_5s"] == "旧钩子"

        # 删除条目 → 特征行一起清掉
        deleted = client.delete(api + f"/teardown/creative/items/{item_id}")
        assert deleted.status_code == 200, deleted.text
        assert asyncio.run(read_feature()) is None
    finally:
        asyncio.run(drop_feature())
        _cleanup(item_id, report_id)


def test_report_creation_enqueues_for_ready_item(client: TestClient, api: str) -> None:
    item_id = "tdtestitem00000000000000000002"
    _add_item(item_id)
    report_id = ""
    try:
        blocked = client.post(
            api + f"/teardown/items/{item_id}/reports", json={"templateId": "builtin"}
        )
        # 测试环境 worker 不消费内存队列：返回 201 且停在 queued
        assert blocked.status_code == 201
        data = blocked.json()["data"]
        report_id = data["id"]
        assert data["status"] == "queued"
        assert data["templateSnapshot"]["name"] == "参考图式创意拆解"
        again = client.post(
            api + f"/teardown/items/{item_id}/reports", json={"templateId": "builtin"}
        )
        assert again.status_code == 409
    finally:
        _cleanup(item_id, report_id or "none")


def test_recover_interrupted_fails_queued_and_running_reports(client: TestClient) -> None:
    item_id = "tdtestitem00000000000000000003"
    queued_id = "tdtestreport000000000000000003"
    running_id = "tdtestreport000000000000000004"
    _add_item(item_id)
    _add_report(queued_id, item_id, status="queued")
    _add_report(running_id, item_id, status="running")
    try:
        asyncio.run(worker.recover_interrupted())
        statuses = client.get(api_prefix() + f"/teardown/items/{item_id}/reports").json()["data"]
        by_id = {r["id"]: r for r in statuses}
        assert by_id[queued_id]["status"] == "failed"
        assert by_id[running_id]["status"] == "failed"
        assert "中断" in by_id[queued_id]["errorMessage"]
    finally:
        _cleanup(item_id, queued_id)
        _cleanup(item_id, running_id)


def api_prefix() -> str:
    return "/api/v1"


def test_build_shots_covers_duration_and_splits_long_single_shot() -> None:
    shots = pipeline.build_shots([3.0, 7.5], 10.0)
    assert [(s.start_sec, s.end_sec) for s in shots] == [(0.0, 3.0), (3.0, 7.5), (7.5, 10.0)]
    assert [s.index for s in shots] == [1, 2, 3]

    split = pipeline.build_shots([], 30.0)
    assert len(split) == 2
    assert split[0].start_sec == 0.0
    assert split[-1].end_sec == 30.0
    assert all(a.end_sec == b.start_sec for a, b in zip(split, split[1:], strict=False))


def test_normalize_structure_tiles_and_drops_unknown_tag() -> None:
    tags = [
        {"id": "t-01", "name": "场景钩子", "stage": "opening"},
        {"id": "t-05", "name": "实测演示", "stage": "middle"},
    ]
    segments = pipeline._normalize_structure(
        [
            {"startSec": 4.0, "endSec": 8.0, "tagId": "t-05"},
            {"startSec": 0.5, "endSec": 3.0, "tagId": "nope"},
            {"startSec": 20.0, "endSec": 25.0, "tagId": "t-01"},
        ],
        10.0,
        tags,
    )
    assert segments[0]["start_sec"] == 0.0
    assert segments[0]["tag_id"] is None
    assert segments[-1]["end_sec"] == 10.0
    assert any(s["tag_id"] == "t-05" and s["label"] == "实测演示" for s in segments)
    assert all(s["end_sec"] > s["start_sec"] for s in segments)


def test_non_speech_marker_filter() -> None:
    assert pipeline._is_non_speech("Music")
    assert pipeline._is_non_speech("[音乐]")
    assert pipeline._is_non_speech("♪")
    assert not pipeline._is_non_speech("新聚拢款")


def test_select_models_prefers_chain_text_and_scans_image_capable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = {
        "LLM_ACME_BASE_URL": "https://example.com/v1",
        "LLM_ACME_API_KEY": "test-key",
        "LLM_ACME_MODELS": json.dumps(
            [
                {"id": "acme/text", "upstream": "t", "capabilities": ["text"]},
                {"id": "acme/vision", "upstream": "v", "capabilities": ["text", "image"]},
            ]
        ),
        "LLM_MODEL_CHAIN": json.dumps(["acme/text"]),
    }
    monkeypatch.setattr(pipeline, "get_resolver", lambda: SimpleNamespace(values=lambda: values))
    selection = pipeline.select_models()
    assert selection.text == "acme/text"
    assert selection.vision == "acme/vision"

    values["LLM_ACME_MODELS"] = json.dumps([{"id": "acme/text", "upstream": "t"}])
    with pytest.raises(pipeline.PipelineError, match="image"):
        pipeline.select_models()


def test_llm_image_part_wire_format_and_validation() -> None:
    parts = wire_content(
        (LlmTextPart(text="看图"), LlmImagePart(data=b"abc", media_type="image/png"))
    )
    assert parts[0] == {"type": "text", "text": "看图"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    with pytest.raises(BadRequest):
        wire_content((LlmImagePart(data=b"abc", media_type="image/gif"),))
    with pytest.raises(BadRequest):
        wire_content((LlmImagePart(data="YWJj", media_type="image/png"),))


def test_products_competitors_tags_templates_crud(client: TestClient, api: str) -> None:
    item_id = "tdtestitem00000000000000000004"
    _add_item(item_id)
    product_id = competitor_id = tag_id = template_id = duplicate_id = ""
    try:
        r = client.post(api + "/teardown/products", json={"name": "测试产品", "note": "n1"})
        assert r.status_code == 201
        product_id = r.json()["data"]["id"]
        assert client.post(api + "/teardown/products", json={"name": "测试产品"}).status_code == 409
        r = client.put(
            api + f"/teardown/products/{product_id}", json={"name": "测试产品改", "note": "n2"}
        )
        assert r.status_code == 200 and r.json()["data"]["name"] == "测试产品改"

        r = client.post(
            api + "/teardown/competitors", json={"name": "测试竞品", "shopAccount": "acc"}
        )
        assert r.status_code == 201
        competitor_id = r.json()["data"]["id"]
        assert (
            client.post(api + "/teardown/competitors", json={"name": "测试竞品"}).status_code == 409
        )
        r = client.put(api + f"/teardown/competitors/{competitor_id}", json={"name": "测试竞品改"})
        assert r.status_code == 200 and r.json()["data"]["name"] == "测试竞品改"

        r = client.put(
            api + f"/teardown/creative/items/{item_id}/classification",
            json={
                "productId": product_id,
                "ownershipKind": "competitor",
                "competitorId": competitor_id,
            },
        )
        assert r.status_code == 200
        item = r.json()["data"]
        assert item["competitorName"] == "测试竞品改" and item["productId"] == product_id

        products = client.get(api + "/teardown/products").json()["data"]
        assert any(p["id"] == product_id and p["creativeCount"] == 1 for p in products)
        competitors = client.get(api + "/teardown/competitors").json()["data"]
        assert any(c["id"] == competitor_id and c["creativeCount"] == 1 for c in competitors)

        r = client.post(
            api + f"/teardown/products/{product_id}/collect", json={"creativeIds": [item_id]}
        )
        assert r.status_code == 200 and r.json()["data"]["updated"] == 1
        assert client.delete(api + f"/teardown/products/{product_id}").status_code == 409

        r = client.delete(api + f"/teardown/competitors/{competitor_id}")
        assert r.status_code == 200 and r.json()["data"]["status"] == "archived"
        archived = client.put(
            api + f"/teardown/creative/items/{item_id}/classification",
            json={"productId": None, "ownershipKind": "competitor", "competitorId": competitor_id},
        )
        assert archived.status_code == 400

        r = client.post(api + "/teardown/tag-groups/g-custom/tags", json={"name": "测试标签"})
        assert r.status_code == 201
        tag_id = r.json()["data"]["id"]
        assert (
            client.post(
                api + "/teardown/tag-groups/g-custom/tags", json={"name": "测试标签"}
            ).status_code
            == 409
        )
        r = client.put(api + f"/teardown/tags/{tag_id}", json={"name": "测试标签改"})
        assert r.status_code == 200 and r.json()["data"]["name"] == "测试标签改"
        assert client.delete(api + f"/teardown/tags/{tag_id}").status_code == 200
        assert (
            client.post(
                api + "/teardown/tag-groups/g-custom/tags", json={"name": "测试标签改"}
            ).status_code
            == 201
        )

        spec = json.loads(json.dumps(pipeline_spec(), ensure_ascii=False))
        spec["name"] = "测试模板"
        r = client.post(
            api + "/teardown/templates",
            json={"name": "测试模板", "description": "d1", "spec": spec},
        )
        assert r.status_code == 201
        template_id = r.json()["data"]["id"]
        assert r.json()["data"]["builtIn"] is False
        r = client.post(api + "/teardown/templates/builtin/duplicate", json={})
        assert r.status_code == 201
        duplicate_id = r.json()["data"]["id"]
        spec["name"] = "测试模板改"
        r = client.put(
            api + f"/teardown/templates/{template_id}",
            json={"name": "测试模板改", "description": "d2", "spec": spec},
        )
        assert r.status_code == 200 and r.json()["data"]["revision"] == 2
        builtin_update = client.put(
            api + "/teardown/templates/builtin", json={"name": "x", "spec": spec}
        )
        assert builtin_update.status_code == 400
        assert client.delete(api + "/teardown/templates/builtin").status_code == 400
    finally:
        client.delete(api + f"/teardown/creative/items/{item_id}")
        if tag_id:
            client.delete(api + f"/teardown/tags/{tag_id}")
        if template_id:
            client.delete(api + f"/teardown/templates/{template_id}")
        if duplicate_id:
            client.delete(api + f"/teardown/templates/{duplicate_id}")
        if product_id:
            client.delete(api + f"/teardown/products/{product_id}")
        if competitor_id:
            client.delete(api + f"/teardown/competitors/{competitor_id}")


def test_lan_ip_ranking_prefers_physical_gateway() -> None:
    from modules.teardown.lan import rank_lan_ips

    adapters = [
        {
            "alias": "VMware Network Adapter VMnet8",
            "description": "VMware Virtual Ethernet Adapter for VMnet8",
            "ip": "192.168.159.1",
            "gateway": False,
        },
        {
            "alias": "以太网",
            "description": "Realtek Gaming 2.5GbE Family Controller",
            "ip": "192.168.77.144",
            "gateway": True,
        },
        {
            "alias": "vEthernet (WSL)",
            "description": "Hyper-V Virtual Ethernet Adapter",
            "ip": "172.21.112.1",
            "gateway": False,
        },
        {"alias": "Meta", "description": "Meta Tunnel", "ip": "198.18.0.1", "gateway": True},
    ]
    ranked = rank_lan_ips(adapters, ["192.168.159.1", "198.18.0.1", "192.168.77.144", "127.0.0.1"])
    assert ranked[0] == "192.168.77.144"
    assert "198.18.0.1" not in ranked
    assert "127.0.0.1" not in ranked
    # 只有主机名解析结果时：过滤回环与保留网段
    assert rank_lan_ips([], ["10.0.0.5", "127.0.0.1", "198.18.0.1"]) == ["10.0.0.5"]


def test_remake_youmi_and_lan_address(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.teardown import service as service_module
    from modules.teardown import youmi as youmi_module

    async def offline_status() -> str:
        return "disabled"

    async def auto_override(self: Any) -> str:
        return "auto"

    monkeypatch.setattr(service_module.TeardownService, "_youmi_override", auto_override)
    monkeypatch.setattr(youmi_module, "check_status", offline_status)
    monkeypatch.setattr(youmi_module, "ensure_session", offline_status)
    monkeypatch.setattr(youmi_module, "kick_session", lambda **_: False)
    item_id = "tdtestitem00000000000000000005"
    _add_item(item_id)
    try:
        r = client.post(api + "/teardown/remake-items", json={"creativeIds": [item_id]})
        assert r.status_code == 200 and r.json()["data"]["added"] == 1
        items = client.get(api + "/teardown/remake-items").json()["data"]
        assert any(x["creativeItemId"] == item_id and x["title"] == "测试视频" for x in items)
        again = client.post(api + "/teardown/remake-items", json={"creativeIds": [item_id]})
        assert again.json()["data"]["already"] == 1
        assert client.delete(api + f"/teardown/remake-items/{item_id}").status_code == 200
        assert (
            client.get(api + "/teardown/creative/youmi/status").json()["data"]["status"]
            == "disabled"
        )
        assert (
            client.put(
                api + "/teardown/creative/youmi/status", json={"status": "disabled"}
            ).status_code
            == 200
        )
        # 覆盖状态落 app_meta，而不是进程内全局变量（重启/多实例一致）。
        async def read_override() -> Any:
            from db.app_meta import get_json
            from db.session import get_session_factory
            from modules.teardown.service import _YOUMI_STATUS_KEY

            async with get_session_factory()() as session:
                return await get_json(session, _YOUMI_STATUS_KEY)

        assert asyncio.run(read_override()) == "disabled"
        assert (
            client.post(
                api + "/teardown/creative/youmi/search", json={"mode": "keyword", "query": "x"}
            ).status_code
            == 400
        )
        lan = client.get(api + "/teardown/lan-address", params={"path": "/teardown/library"})
        assert lan.status_code == 200
        assert lan.json()["data"]["url"].endswith("/teardown/library")
    finally:
        client.delete(api + f"/teardown/creative/items/{item_id}")


def test_youmi_status_returns_snapshot_while_connecting_in_background(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """status 接口不等 ensure_session：未连接时立刻回 starting，拉起/登录在后台跑。"""
    from modules.teardown import service as service_module
    from modules.teardown import youmi as youmi_module

    async def auto_override(self: Any) -> str:
        return "auto"

    monkeypatch.setattr(service_module.TeardownService, "_youmi_override", auto_override)

    async def snapshot() -> str:
        return "disabled"

    kicked: list[bool] = []
    busy = {"running": False}

    def kick(*, force: bool = False) -> bool:
        kicked.append(force)
        busy["running"] = True
        return True

    monkeypatch.setattr(youmi_module, "status_snapshot", snapshot)
    monkeypatch.setattr(youmi_module, "kick_session", kick)
    monkeypatch.setattr(youmi_module, "session_busy", lambda: busy["running"])

    first = client.get(api + "/teardown/creative/youmi/status")
    assert first.status_code == 200, first.text
    assert first.json()["data"]["status"] == "starting"
    assert kicked == [False]

    # 浏览器已连接：直接返回，不触发后台任务
    async def connected() -> str:
        return "connected"

    monkeypatch.setattr(youmi_module, "status_snapshot", connected)
    kicked.clear()
    second = client.get(api + "/teardown/creative/youmi/status")
    assert second.json()["data"]["status"] == "connected"
    assert kicked == []

    # 手动「重新检测」：强制立刻触发后台任务，并马上返回 starting
    monkeypatch.setattr(youmi_module, "status_snapshot", snapshot)
    third = client.put(
        api + "/teardown/creative/youmi/status", json={"status": "connected"}
    )
    assert third.status_code == 200, third.text
    assert third.json()["data"]["status"] == "starting"
    assert kicked == [True]

    # 启动中执行搜索：明确提示正在启动，而不是假装没事
    search = client.post(
        api + "/teardown/creative/youmi/search",
        json={"mode": "keyword", "query": "x"},
    )
    assert search.status_code == 400
    assert "正在启动" in search.json()["message"]


def test_youmi_import_auto_tags_matching_competitor(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """有米云竞品搜索导入：解析出的竞品名与启用中的竞品同名时自动归类；不匹配/关键词模式不标。"""
    from modules.teardown import service as service_module
    from modules.teardown import youmi as youmi_module

    competitor_name = "春瓷自动匹配"
    item_match = "tdtestitem00000000000000000201"
    item_other = "tdtestitem00000000000000000202"
    item_keyword = "tdtestitem00000000000000000203"
    item_existing = "tdtestitem00000000000000000204"
    for item_id in (item_match, item_other, item_keyword, item_existing):
        _add_item(item_id)

    async def mark_existing() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_existing)
            assert row is not None
            row.origin = "youmi_web"
            row.source_meta = {"externalId": "ext-existing"}
            await session.commit()

    asyncio.run(mark_existing())
    competitor_id = ""
    try:
        r = client.post(api + "/teardown/competitors", json={"name": competitor_name})
        assert r.status_code == 201, r.text
        competitor_id = r.json()["data"]["id"]

        async def ready(self: Any) -> None:
            return None

        async def fake_find(payload: Any, ext: str) -> Any:
            name = ""
            if payload.mode == "competitor":
                name = competitor_name if ext == "ext-match" else "其他竞品"
            return youmi_module.YoumiMaterial(
                external_id=ext,
                title="素材",
                duration_sec=5.0,
                author_name="作者",
                platform="抖音",
                cover_seed=ext,
                metrics="",
                source_url="",
                video_url="",
                competitor_name=name,
            )

        async def fake_download(material: Any, path: Any) -> None:
            path.write_bytes(b"fake")

        item_by_ext = {
            "ext-match": item_match,
            "ext-other": item_other,
            "ext-keyword": item_keyword,
        }

        async def fake_register(self: Any, actor: Any, **kwargs: Any) -> Any:
            ext = str(kwargs.get("file_name") or "").removesuffix(".mp4")
            return SimpleNamespace(id=item_by_ext[ext])

        async def fake_resolve_name(query: str, kind: str) -> str:
            return competitor_name if "春瓷" in query else ""

        monkeypatch.setattr(service_module.TeardownService, "_youmi_ready", ready)
        monkeypatch.setattr(service_module.TeardownService, "register_upload", fake_register)
        monkeypatch.setattr(youmi_module, "find_material", fake_find)
        monkeypatch.setattr(youmi_module, "download_video_to_path", fake_download)
        monkeypatch.setattr(youmi_module, "resolve_competitor_name", fake_resolve_name)

        r = client.post(
            api + "/teardown/creative/youmi/import",
            json={
                "items": [
                    {"externalId": "ext-match", "title": "春瓷素材1"},
                    {"externalId": "ext-other", "title": "春瓷素材2"},
                ],
                "mode": "competitor",
                "query": "春瓷",
                "type": "账号",
            },
        )
        assert r.status_code == 200, r.text
        assert [x["status"] for x in r.json()["data"]["results"]] == ["importing", "importing"]
        matched = client.get(api + f"/teardown/creative/items/{item_match}").json()["data"]
        assert matched["ownershipKind"] == "competitor"
        assert matched["competitorId"] == competitor_id
        assert matched["competitorName"] == competitor_name
        assert matched["sourceMeta"]["competitorName"] == competitor_name
        assert matched["sourceMeta"]["youmiMode"] == "competitor"
        other = client.get(api + f"/teardown/creative/items/{item_other}").json()["data"]
        assert other["ownershipKind"] == "" and other["competitorId"] is None

        r = client.post(
            api + "/teardown/creative/youmi/import",
            json={
                "items": [{"externalId": "ext-keyword", "title": "关键词素材"}],
                "mode": "keyword",
                "query": competitor_name,
            },
        )
        assert r.status_code == 200, r.text
        keyword = client.get(api + f"/teardown/creative/items/{item_keyword}").json()["data"]
        assert keyword["ownershipKind"] == "" and keyword["competitorId"] is None

        # 之前已导入但未归类的同条素材：再次导入时补打匹配到的竞品标签
        r = client.post(
            api + "/teardown/creative/youmi/import",
            json={
                "items": [{"externalId": "ext-existing", "title": "旧素材"}],
                "mode": "competitor",
                "query": "春瓷",
                "type": "账号",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["data"]["results"][0]["status"] == "already"
        existing = client.get(api + f"/teardown/creative/items/{item_existing}").json()["data"]
        assert existing["ownershipKind"] == "competitor"
        assert existing["competitorId"] == competitor_id
        assert existing["sourceMeta"]["competitorName"] == competitor_name
    finally:
        if competitor_id:
            client.delete(api + f"/teardown/competitors/{competitor_id}")
        for item_id in (item_match, item_other, item_keyword, item_existing):
            client.delete(api + f"/teardown/creative/items/{item_id}")


def test_remake_items_include_cover_url(client: TestClient, api: str) -> None:
    item_id = "tdtestitem00000000000000000006"
    _add_item(item_id)
    cover_key = f"teardown/covers/{item_id}.jpg"

    async def put_cover() -> None:
        from infra import get_storage

        await get_storage().put(cover_key, b"\xff\xd8\xff\xd9", "image/jpeg")

    try:
        client.post(api + "/teardown/remake-items", json={"creativeIds": [item_id]})
        before = client.get(api + "/teardown/remake-items").json()["data"]
        row = next(x for x in before if x["creativeItemId"] == item_id)
        assert row["coverUrl"] == ""
        assert row["coverSeed"] == f"up-{item_id[:8]}"

        asyncio.run(put_cover())
        after = client.get(api + "/teardown/remake-items").json()["data"]
        row = next(x for x in after if x["creativeItemId"] == item_id)
        assert f"/teardown/covers/{item_id}.jpg" in row["coverUrl"]
        assert "token=" in row["coverUrl"]
    finally:
        client.delete(api + f"/teardown/creative/items/{item_id}")


def test_media_proxy_urls_serve_cover_and_video(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """开启 STORAGE_MEDIA_PROXY：封面/视频地址改为同源签名地址，可直接取到字节（含 Range）。"""
    from core.config import settings
    from infra import get_storage

    monkeypatch.setattr(settings, "storage_media_proxy", True)
    item_id = "tdtestitem00000000000000000075"
    _add_item(item_id)
    cover_key = f"teardown/covers/{item_id}.jpg"
    video_key = f"teardown/uploads/{item_id}.mp4"

    async def seed() -> None:
        storage = get_storage()
        await storage.put(cover_key, b"\xff\xd8cover", "image/jpeg")
        await storage.put(video_key, b"video-bytes", "video/mp4")

    asyncio.run(seed())
    try:
        client.post(api + "/teardown/remake-items", json={"creativeIds": [item_id]})
        rows = client.get(api + "/teardown/remake-items").json()["data"]
        row = next(x for x in rows if x["creativeItemId"] == item_id)
        cover_url = row["coverUrl"]
        assert cover_url.startswith(f"{api}/media/{cover_key}?token=")
        cover = client.get(cover_url)
        assert cover.status_code == 200
        assert cover.content == b"\xff\xd8cover"
        assert cover.headers["content-type"] == "image/jpeg"

        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        video_url = detail["videoUrl"]
        assert video_url.startswith(f"{api}/media/{video_key}?token=")
        part = client.get(video_url, headers={"Range": "bytes=0-4"})
        assert part.status_code == 206
        assert part.content == b"video"
    finally:
        client.delete(api + f"/teardown/creative/items/{item_id}")


def test_normalize_comparison_and_script_helpers() -> None:
    from modules.teardown.compare import (
        build_blocks,
        normalize_conclusion,
        result_fingerprint,
    )
    from modules.teardown.script_gen import normalize_script, split_points

    result = {
        "video": {"duration": 12},
        "structure_segments": [
            {"index": 0, "label": "开头段", "stage": "opening"},
            {"index": 1, "label": "中段段", "stage": "middle"},
        ],
        "shots": [
            {
                "index": 1,
                "segment_index": 0,
                "start_sec": 0,
                "end_sec": 3,
                "transcript_zh": "第一句",
                "function_tags": [{"tag_id": "t-1", "name": "展示"}],
            },
            {
                "index": 2,
                "segment_index": 0,
                "start_sec": 3,
                "end_sec": 5,
                "function_tags": [{"tag_id": "t-1", "name": "展示"}],
            },
            {
                "index": 3,
                "segment_index": 0,
                "start_sec": 5,
                "end_sec": 7,
                "function_tags": [{"tag_id": "t-2", "name": "对比"}],
            },
            {
                "index": 4,
                "segment_index": 1,
                "start_sec": 7,
                "end_sec": 12,
                "function_tags": [{"tag_id": "t-2", "name": "对比"}],
            },
        ],
    }
    blocks_a, stats_a = build_blocks(result, "a")
    assert [b["id"] for b in blocks_a] == ["a-1", "a-2", "a-3"]
    assert [s["index"] for s in blocks_a[0]["shots"]] == [1, 2]
    assert blocks_a[0]["duration_sec"] == 5.0 and blocks_a[0]["covered_sec"] == 5.0
    assert blocks_a[0]["label"] == "开头段" and blocks_a[0]["stage"] == "opening"
    assert blocks_a[2]["stage"] == "middle" and blocks_a[2]["function_tags"] == ["对比"]
    assert stats_a["total_duration_sec"] == 12.0
    assert stats_a["shot_count"] == 4 and stats_a["block_count"] == 3
    assert stats_a["covered_sec"] == 12.0 and stats_a["coverage_ratio"] == 1.0
    assert stats_a["avg_block_duration_sec"] == 4.0
    stage_stats = {s["stage"]: s for s in stats_a["stage_stats"]}
    assert stage_stats["opening"]["duration_sec"] == 7.0
    assert stage_stats["middle"]["duration_sec"] == 5.0
    assert stage_stats["ending"]["duration_sec"] == 0.0
    assert stage_stats["opening"]["block_count"] == 2

    blocks_b, stats_b = build_blocks({"shots": [], "structure_segments": []}, "b")
    assert blocks_b == [] and stats_b["block_count"] == 0 and stats_b["coverage_ratio"] == 0.0

    concl = normalize_conclusion(
        {
            "summary": "对比总结",
            "differences": [
                {"aBlockId": "a-1", "bBlockId": "b-1", "diff": "开头差异"},
                {"aBlockId": "a-99", "bBlockId": None, "diff": "无效块丢弃"},
                {"aBlockId": "a-2", "bBlockId": None, "diff": "  "},
                "oops",
            ],
            "learnings": ["共性"],
            "suggestions": ["建议"],
        },
        blocks_a=blocks_a,
        blocks_b=blocks_b,
        stats_a=stats_a,
        stats_b=stats_b,
    )
    assert concl["summary"] == "对比总结"
    assert concl["blocks_a"] == blocks_a and concl["stats_a"] == stats_a
    assert concl["blocks_b"] == blocks_b and concl["stats_b"] == stats_b
    assert concl["differences"] == [
        {"a_block_id": "a-1", "b_block_id": None, "diff": "开头差异"}
    ]
    assert concl["learnings"] == ["共性"] and concl["suggestions"] == ["建议"]
    fallback = normalize_conclusion(
        {}, blocks_a=blocks_a, blocks_b=blocks_b, stats_a=stats_a, stats_b=stats_b
    )
    assert fallback["differences"] == [] and fallback["summary"]
    assert fallback["learnings"] and fallback["suggestions"]

    assert result_fingerprint(result) == result_fingerprint({**result})
    assert result_fingerprint(result) != result_fingerprint(
        {**result, "translated": False}
    )

    body = normalize_script(
        {
            "title": "标题",
            "summary": "说明",
            "shots": [
                {"index": 1, "durationSec": 2, "voiceover": "口播一", "visualPrompt": "画面一"},
                {"index": 2, "durationSec": 3, "voiceover": "口播二", "visualPrompt": "画面二"},
            ],
        },
        fallback_title="兜底标题",
        duration_sec=10,
    )
    assert [s["index"] for s in body["shots"]] == [1, 2]
    assert round(sum(s["duration_sec"] for s in body["shots"]), 1) == 10.0
    assert body["video_prompt"] == "" and body["reference_slots"] == []
    assert split_points("轻便、亮度高，长续航") == ["轻便", "亮度高", "长续航"]

    detailed = normalize_script(
        {
            "title": "详细脚本",
            "summary": "说明",
            "shots": [{"index": 1, "durationSec": 5, "voiceover": "口播", "visualPrompt": "画面"}],
            "videoPrompt": "【总体描述】真实手机随拍生活种草视频",
            "referenceSlots": [
                {"index": 7, "role": " 产品正面图 ", "note": " 锁定款式与配色 "},
                {"index": 8, "role": " 人物服装参考图 ", "note": ""},
                {"index": 9, "role": "", "note": ""},
            ],
        },
        fallback_title="兜底",
        duration_sec=5,
    )
    assert detailed["video_prompt"].startswith("【总体描述】")
    assert detailed["reference_slots"] == [
        {"index": 1, "role": "产品正面图", "note": "锁定款式与配色"},
        {"index": 2, "role": "人物服装参考图", "note": ""},
    ]
    from modules.teardown.script_gen import build_prompt_messages, build_script_messages

    script_msgs = build_script_messages(
        item_title="参考视频",
        result=_report_result(),
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=15,
        shot_indices=[1],
    )
    assert "videoPrompt" not in script_msgs[1].content
    prompt_msgs = build_prompt_messages(
        item_title="参考视频",
        result=_report_result(),
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=15,
        script={"title": "脚本", "summary": "说明", "shots": detailed["shots"]},
        shot_indices=[1],
    )
    prompt_user = prompt_msgs[1].content
    assert "videoPrompt" in prompt_user and "referenceSlots" in prompt_user
    assert "【总体描述】" in prompt_user and "产品适配" in prompt_user
    assert "参考图1（产品正面图）" in prompt_user
    assert "videoPrompt 必须自包含" in prompt_msgs[0].content
    assert "严格复刻参考视频" not in prompt_user
    assert "按参考报告的实际场景直接写出具体环境" in prompt_user
    assert "成片模型只看到这段提示词与参考图" in prompt_user
    assert "沿用拆解报告里的场景" in script_msgs[0].content
    # 对齐模板库固定模块式骨架 + 可一键封装的写法约束
    assert "无人出镜" in prompt_user and "单人出镜" in prompt_user and "双人出镜" in prompt_user
    assert "Wan 3.0，图文参考模式" in prompt_user
    assert "构图与机位总则" in prompt_user and "方括号时间块" in prompt_user
    assert "人物A｜画内（或画外）" in prompt_user
    assert "「声音：…」" in prompt_user
    assert "固定两行" in prompt_user
    assert "输出前自检" in prompt_user and "同序号的条目" in prompt_user
    assert "固定模块式" in prompt_msgs[0].content
    # system prompt 写入从模板库归纳的写作经验
    assert "写作经验" in prompt_msgs[0].content
    assert "构图与机位总则" in prompt_msgs[0].content
    assert "细节可拍可量化" in prompt_msgs[0].content
    assert "连续性底线" in prompt_msgs[0].content

    msgs = build_script_messages(
        item_title="参考视频",
        result=_report_result(),
        product_name="产品",
        points=["轻便"],
        audience="露营人群",
        extra="",
        duration_sec=15,
        insight_notes=["开场三秒抛利益点"],
        shot_indices=[1],
    )
    assert "insightNotes" in msgs[1].content and "开场三秒抛利益点" in msgs[1].content


def test_remake_prompts_defer_product_color_to_reference_image() -> None:
    """复刻提示词不写死产品颜色：产品配色以参考图1（产品正面图）为准（12-26 回归）。"""
    from modules.teardown.script_gen import build_prompt_messages, build_script_messages

    script_msgs = build_script_messages(
        item_title="参考视频",
        result=_report_result(),
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=15,
        shot_indices=[1],
    )
    prompt_msgs = build_prompt_messages(
        item_title="参考视频",
        result=_report_result(),
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=15,
        script={
            "title": "脚本",
            "summary": "",
            "shots": [
                {"index": 1, "duration_sec": 15, "voiceover": "口播", "visual_prompt": "画面"}
            ],
        },
        shot_indices=[1],
    )
    script_user = script_msgs[1].content
    system = prompt_msgs[0].content
    prompt_user = prompt_msgs[1].content

    assert "颜色等补充写在后面的句子里" not in prompt_user
    assert "材质与颜色只写有依据或参考可见的事实" not in system
    assert "产品外观与配色以产品参考图为准" in script_user
    assert "不要在正文写产品的具体颜色/色名" in prompt_user
    assert "产品配色一律以参考图1实际可见为准" in prompt_user
    assert "产品自身的颜色/色名不要写进提示词" in system
    assert "产品配色一律以参考图1（产品正面图）实际可见为准" in system


def test_compare_and_script_basic_validation(client: TestClient, api: str) -> None:
    r = client.post(
        api + "/teardown/compare", json={"leftReportId": "missing-a", "rightReportId": "missing-b"}
    )
    assert r.status_code == 400
    r = client.post(
        api + "/teardown/reports/missing/scripts",
        json={"productName": "x", "sellingPoints": "a"},
    )
    assert r.status_code == 404


def test_insights_aggregate_and_normalize_helpers() -> None:
    from modules.teardown.insights import (
        aggregate_insights,
        insight_fingerprint,
        normalize_insight,
    )

    r1 = _report_result()
    r1["shots"] = [
        {"index": 1, "function_tags": [{"tag_id": "t-34", "name": "产品展示"}]},
        {
            "index": 2,
            "function_tags": [
                {"tag_id": "t-34", "name": "产品展示"},
                {"tag_id": "t-35", "name": "使用演示"},
            ],
        },
    ]
    r1["video_tags"][0]["tags"] = [{"tag_id": "t-01", "name": "口播"}]
    r2 = _report_result()
    r2["structure_segments"] = [
        {"index": 0, "tag_id": "t-04", "label": "引出产品", "stage": "opening"},
        {"index": 1, "tag_id": "t-05", "label": "价格福利", "stage": "middle"},
    ]
    stats = aggregate_insights(
        [
            {
                "item_id": "i1",
                "report_id": "r1",
                "title": "视频A",
                "duration_sec": 10,
                "result": r1,
            },
            {
                "item_id": "i2",
                "report_id": "r2",
                "title": "视频B",
                "duration_sec": 12,
                "result": r2,
            },
        ]
    )
    assert stats["total_videos"] == 2
    assert stats["total_shots"] == 3
    assert stats["total_segments"] == 3
    stage_map = {s["stage"]: s["count"] for s in stats["stage_counts"]}
    assert stage_map == {"opening": 2, "middle": 1, "ending": 0, "unmarked": 0}
    seg_map = {(s["label"], s["stage"]): s["count"] for s in stats["segments"]}
    assert seg_map[("引出产品", "opening")] == 2
    formulas = {s["formula"]: s for s in stats["structures"]}
    assert formulas["引出产品（开头）"]["titles"] == ["视频A"]
    assert formulas["引出产品（开头） → 价格福利（中段）"]["titles"] == ["视频B"]
    assert stats["video_tags"][0]["tags"][0]["count"] == 1
    fn_map = {t["tag_id"]: t["count"] for t in stats["function_tags"]}
    assert fn_map["t-34"] == 3 and fn_map["t-35"] == 1

    fp1 = insight_fingerprint([("r1", "t1", {"a": 1})])
    fp2 = insight_fingerprint([("r1", "t2", {"a": 1})])
    fp3 = insight_fingerprint([("r1", "t1", {"a": 2})])
    assert fp1 != fp2 and fp1 != fp3

    # 名称/阶段按当前词表解析：改词表会反映到统计与指纹，词表删掉则回退报告快照
    vocab = {
        "tags": {
            "t-04": {"name": "改名段落", "stage": "ending", "group_id": "g-structure"},
            "t-34": {"name": "改名功能", "stage": None, "group_id": "g-function"},
            "t-01": {"name": "改名形式", "stage": None, "group_id": "g-form"},
        },
        "groups": {"g-form": "改名形式组"},
    }
    renamed = aggregate_insights(
        [
            {
                "item_id": "i1",
                "report_id": "r1",
                "title": "视频A",
                "duration_sec": 10,
                "result": r1,
            }
        ],
        vocab,
    )
    assert renamed["segments"][0]["label"] == "改名段落"
    assert renamed["segments"][0]["stage"] == "ending"
    assert renamed["structures"][0]["formula"] == "改名段落（结尾）"
    assert renamed["video_tags"][0]["group_name"] == "改名形式组"
    assert renamed["video_tags"][0]["tags"][0]["name"] == "改名形式"
    assert {t["tag_id"]: t["name"] for t in renamed["function_tags"]}["t-34"] == "改名功能"
    assert insight_fingerprint(
        [("r1", "t1", {"a": 1})], [{"id": "t-34", "name": "旧"}]
    ) != insight_fingerprint([("r1", "t1", {"a": 1})], [{"id": "t-34", "name": "新"}])
    assert insight_fingerprint(
        [("r1", "t1", {"a": 1})], None, {"productId": "p1"}
    ) != insight_fingerprint([("r1", "t1", {"a": 1})], None, {"productId": "p2"})
    # 未筛选（scope=None）保持与历史指纹一致
    assert insight_fingerprint([("r1", "t1", {"a": 1})]) == insight_fingerprint(
        [("r1", "t1", {"a": 1})], None, None
    )

    body = normalize_insight(
        {
            "summary": "共性总结",
            "patterns": [
                {
                    "title": "开头抛卖点",
                    "detail": "前三秒抛利益点",
                    "evidence": ["视频A", "不存在的视频"],
                }
            ],
            "learnings": ["先给结果再解释"],
        },
        valid_titles=["视频A", "视频B"],
    )
    assert body["patterns"][0]["evidence"] == ["视频A"]
    assert body["learnings"] == ["先给结果再解释"]
    with pytest.raises(ValueError):
        normalize_insight({"summary": "", "patterns": [], "learnings": []}, valid_titles=["视频A"])
    with pytest.raises(ValueError):
        normalize_insight({"summary": "x", "patterns": [], "learnings": []}, valid_titles=["视频A"])


def test_insights_api_aggregate_and_cache(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.teardown import service as service_module

    item_id = "tdtestitem00000000000000000006"
    report_id = "tdtestreport00000000000000006"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())
    calls: list[int] = []

    seen_vocab: list[Any] = []

    async def fake_generate(
        stats: Any,
        videos: Any,
        *,
        valid_titles: list[str],
        vocab: Any = None,
        llm_settings: Any = None,
    ) -> tuple[dict[str, Any], str]:
        calls.append(1)
        seen_vocab.append(vocab)
        return (
            {
                "summary": "这批视频以引出产品开场",
                "patterns": [
                    {"title": "直接引出", "detail": "开场即展示产品", "evidence": [valid_titles[0]]}
                ],
                "learnings": ["开头三秒给出核心利益"],
            },
            "fake/text-model",
        )

    monkeypatch.setattr(service_module, "generate_insight", fake_generate)
    try:
        r = client.get(api + "/teardown/insights")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["summary"] is None
        assert data["fingerprint"]
        mine = [v for v in data["stats"]["videos"] if v["reportId"] == report_id]
        assert mine and mine[0]["title"] == "测试视频"
        assert data["stats"]["totalVideos"] >= 1

        r = client.post(api + "/teardown/insights/summary", json={})
        assert r.status_code == 200
        summary = r.json()["data"]
        assert summary["summary"] == "这批视频以引出产品开场"
        assert summary["patterns"][0]["evidence"] == ["测试视频"]
        assert summary["model"] == "fake/text-model"
        assert len(calls) == 1
        assert seen_vocab[0]["tags"]["t-34"]["name"] == "产品展示"

        # 同指纹再次生成：命中缓存，不再调用模型
        r = client.post(api + "/teardown/insights/summary", json={})
        assert r.status_code == 200 and len(calls) == 1
        overview = client.get(api + "/teardown/insights").json()["data"]
        assert overview["summary"]["summary"] == "这批视频以引出产品开场"
        old_fp = overview["fingerprint"]

        # 词表变化（新增标签）也会让指纹失效；删回后指纹恢复、重新命中旧缓存
        from modules.teardown.builtin import G_CUSTOM

        tag_resp = client.post(
            api + f"/teardown/tag-groups/{G_CUSTOM}/tags", json={"name": "洞察测试标签"}
        )
        assert tag_resp.status_code == 201
        tag_id = tag_resp.json()["data"]["id"]
        overview = client.get(api + "/teardown/insights").json()["data"]
        assert overview["fingerprint"] != old_fp
        assert overview["summary"] is None
        assert client.delete(api + f"/teardown/tags/{tag_id}").status_code == 200
        overview = client.get(api + "/teardown/insights").json()["data"]
        assert overview["fingerprint"] == old_fp
        assert overview["summary"]["summary"] == "这批视频以引出产品开场"

        # 报告内容变化 → 指纹变化 → 旧缓存不再返回
        async def mutate() -> None:
            async with get_session_factory()() as session:
                row = await session.get(TeardownReport, report_id)
                assert row is not None
                changed = _report_result()
                changed["structure_segments"] = []
                row.result = changed
                await session.commit()

        asyncio.run(mutate())
        overview = client.get(api + "/teardown/insights").json()["data"]
        assert overview["fingerprint"] != old_fp
        assert overview["summary"] is None
        r = client.post(api + "/teardown/insights/summary", json={})
        assert r.status_code == 200 and len(calls) == 2
    finally:
        _cleanup(item_id, report_id)

        async def drop_cache() -> None:
            async with get_session_factory()() as session:
                from sqlalchemy import delete as sa_delete

                from modules.teardown.models import TeardownInsight

                await session.execute(
                    sa_delete(TeardownInsight).where(TeardownInsight.model == "fake/text-model")
                )
                await session.commit()

        asyncio.run(drop_cache())


def test_insights_filters_and_scope_cache(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.teardown import service as service_module

    item_id = "tdtestitem00000000000000000007"
    report_id = "tdtestreport00000000000000007"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())
    calls: list[int] = []

    async def fake_generate(
        stats: Any,
        videos: Any,
        *,
        valid_titles: list[str],
        vocab: Any = None,
        llm_settings: Any = None,
    ) -> tuple[dict[str, Any], str]:
        calls.append(1)
        return (
            {
                "summary": "筛选范围洞察",
                "patterns": [],
                "learnings": ["先给结果再解释"],
            },
            "fake/filter-model",
        )

    monkeypatch.setattr(service_module, "generate_insight", fake_generate)

    async def classify() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_id)
            assert row is not None
            row.product_id = "prod-filter-1"
            row.competitor_id = "comp-filter-1"
            row.ownership_kind = "self"
            await session.commit()

    asyncio.run(classify())
    try:
        base = client.get(api + "/teardown/insights").json()["data"]
        assert any(v["reportId"] == report_id for v in base["stats"]["videos"])

        scoped = client.get(
            api + "/teardown/insights", params={"productId": "prod-filter-1"}
        ).json()["data"]
        assert scoped["fingerprint"] != base["fingerprint"]
        assert [v["reportId"] for v in scoped["stats"]["videos"]] == [report_id]
        assert scoped["summary"] is None

        cases = [
            ({"productId": "prod-filter-1"}, True),
            ({"productId": "prod-none"}, False),
            ({"competitorId": "comp-filter-1"}, True),
            ({"competitorId": "comp-none"}, False),
            ({"ownershipKind": "self"}, True),
            ({"ownershipKind": "competitor"}, False),
            ({"productId": "prod-filter-1", "ownershipKind": "self"}, True),
            ({"productId": "prod-filter-1", "ownershipKind": "competitor"}, False),
        ]
        for params, should_include in cases:
            data = client.get(api + "/teardown/insights", params=params).json()["data"]
            ids = [v["reportId"] for v in data["stats"]["videos"]]
            assert (report_id in ids) is should_include, params

        bad = client.get(api + "/teardown/insights", params={"ownershipKind": "bogus"})
        assert bad.status_code == 400

        empty_post = client.post(
            api + "/teardown/insights/summary", params={"productId": "prod-none"}, json={}
        )
        assert empty_post.status_code == 400

        params = {"productId": "prod-filter-1"}
        r = client.post(api + "/teardown/insights/summary", params=params, json={})
        assert r.status_code == 200 and r.json()["data"]["summary"] == "筛选范围洞察"
        assert len(calls) == 1
        r = client.post(api + "/teardown/insights/summary", params=params, json={})
        assert r.status_code == 200 and len(calls) == 1
        scoped_after = client.get(api + "/teardown/insights", params=params).json()["data"]
        assert scoped_after["summary"]["summary"] == "筛选范围洞察"
        # 全局范围不受筛选范围缓存影响；同素材不同筛选条件缓存也彼此独立
        base_after = client.get(api + "/teardown/insights").json()["data"]
        assert base_after["summary"] is None
        other = client.get(api + "/teardown/insights", params={"ownershipKind": "self"}).json()[
            "data"
        ]
        assert other["summary"] is None
    finally:
        _cleanup(item_id, report_id)

        async def drop_cache() -> None:
            async with get_session_factory()() as session:
                from sqlalchemy import delete as sa_delete

                from modules.teardown.models import TeardownInsight

                await session.execute(
                    sa_delete(TeardownInsight).where(TeardownInsight.model == "fake/filter-model")
                )
                await session.commit()

        asyncio.run(drop_cache())


def test_report_manual_revision(client: TestClient, api: str) -> None:
    item_id = "tdtestitem00000000000000000008"
    report_id = "tdtestreport00000000000000008"
    running_report = "tdtestreport00000000000000008b"
    _add_item(item_id)
    result = _report_result()
    result["video_fields"] = [
        {
            "key": "scene",
            "label": "场景",
            "type": "text",
            "source": "text",
            "badge": "ai_guess",
            "value": "室内",
        },
        {
            "key": "points",
            "label": "卖点",
            "type": "list",
            "source": "text",
            "badge": "ai_draft",
            "value": ["旧卖点"],
        },
    ]
    _add_report(report_id, item_id, status="succeeded", result=result)
    _add_report(running_report, item_id, status="running", result=None)
    try:
        r = client.put(
            api + f"/teardown/reports/{report_id}/revision",
            json={
                "videoFields": [
                    {"key": "scene", "value": " 户外夜间 "},
                    {"key": "points", "value": [" 轻便 ", "亮度高", ""]},
                ],
                "shots": [
                    {
                        "shotIndex": 1,
                        "fields": {"visual": " 手持产品特写 "},
                        "provenSellingPoints": " 亮度高 ",
                        "onScreenText": [" 一开就亮 ", ""],
                    }
                ],
            },
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        fields = {f["key"]: f for f in data["videoFields"]}
        assert fields["scene"]["value"] == "户外夜间" and fields["scene"]["badge"] == "manual"
        assert fields["points"]["value"] == ["轻便", "亮度高"]
        assert fields["points"]["badge"] == "manual"
        shot = data["shots"][0]
        assert shot["fields"]["visual"] == "手持产品特写"
        assert shot["provenSellingPoints"] == "亮度高"
        assert shot["onScreenText"] == ["一开就亮"]
        edits = data["manualEdits"]
        assert edits["by"] and edits["at"]
        assert edits["videoFields"] == ["scene", "points"]
        assert edits["shots"] == [
            {
                "index": 1,
                "fields": ["visual"],
                "provenSellingPoints": True,
                "onScreenText": True,
                "segmentIndex": False,
                "transcriptSpeakers": [],
            }
        ]

        # 第二次只改卖点举证：人工修订标记合并保留
        r = client.put(
            api + f"/teardown/reports/{report_id}/revision",
            json={"shots": [{"shotIndex": 1, "provenSellingPoints": "更高亮度"}]},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        assert data["shots"][0]["provenSellingPoints"] == "更高亮度"
        assert data["manualEdits"]["videoFields"] == ["scene", "points"]
        assert data["manualEdits"]["shots"] == [
            {
                "index": 1,
                "fields": ["visual"],
                "provenSellingPoints": True,
                "onScreenText": True,
                "segmentIndex": False,
                "transcriptSpeakers": [],
            }
        ]

        base = api + f"/teardown/reports/{report_id}/revision"
        assert client.put(base, json={}).status_code == 400
        assert (
            client.put(base, json={"videoFields": [{"key": "missing", "value": "x"}]}).status_code
            == 400
        )
        assert (
            client.put(base, json={"videoFields": [{"key": "scene", "value": ["x"]}]}).status_code
            == 400
        )
        assert (
            client.put(
                base, json={"videoFields": [{"key": "points", "value": "不是列表"}]}
            ).status_code
            == 400
        )
        assert (
            client.put(
                base, json={"shots": [{"shotIndex": 99, "provenSellingPoints": "x"}]}
            ).status_code
            == 400
        )
        assert (
            client.put(
                base, json={"shots": [{"shotIndex": 1, "fields": {"nope": "x"}}]}
            ).status_code
            == 400
        )
        assert (
            client.put(
                api + "/teardown/reports/missing/revision",
                json={"shots": [{"shotIndex": 1, "provenSellingPoints": "x"}]},
            ).status_code
            == 404
        )
        assert (
            client.put(
                api + f"/teardown/reports/{running_report}/revision",
                json={"shots": [{"shotIndex": 1, "provenSellingPoints": "x"}]},
            ).status_code
            == 400
        )
    finally:
        _cleanup(item_id, report_id)
        _cleanup(item_id, running_report)


def test_report_revision_shot_segment_and_restore(client: TestClient, api: str) -> None:
    """逐镜头改段落：只允许改到已有段落，记录原值、重算段起止，恢复后结构还原。"""
    item_id = "tdtestitem00000000000000000154"
    report_id = "tdtestreport000000000000000154"
    _add_item(item_id)
    result = _report_result()
    shot_template = {
        "transcript_original": "",
        "transcript_zh": "",
        "on_screen_text": [],
        "proven_selling_points": "",
        "function_tags": [],
        "fields": {"visual": "画面"},
    }
    result["shots"] = [
        {**shot_template, "index": 1, "start_sec": 0.0, "end_sec": 4.0, "segment_index": 0},
        {**shot_template, "index": 2, "start_sec": 4.0, "end_sec": 7.0, "segment_index": 0},
        {**shot_template, "index": 3, "start_sec": 7.0, "end_sec": 10.0, "segment_index": 1},
    ]
    result["structure_segments"] = [
        {
            "index": 0,
            "start_sec": 0.0,
            "end_sec": 7.0,
            "tag_id": "t-04",
            "label": "引出产品",
            "stage": "opening",
        },
        {
            "index": 1,
            "start_sec": 7.0,
            "end_sec": 10.0,
            "tag_id": "t-05",
            "label": "产品展示",
            "stage": "middle",
        },
    ]
    _add_report(report_id, item_id, status="succeeded", result=result)
    try:
        base = api + f"/teardown/reports/{report_id}"

        # 目标段落不存在 → 400
        bad = client.put(base + "/revision", json={"shots": [{"shotIndex": 2, "segmentIndex": 99}]})
        assert bad.status_code == 400 and "结构段落不存在" in bad.text

        # 把镜头 2 从段落 0 改到段落 1，同时改卖点：记录原值、人工修订标记，段起止按成员镜头重算
        r = client.put(
            base + "/revision",
            json={"shots": [{"shotIndex": 2, "segmentIndex": 1, "provenSellingPoints": "轻便"}]},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        moved = next(s for s in data["shots"] if s["index"] == 2)
        assert moved["segmentIndex"] == 1 and moved["provenSellingPoints"] == "轻便"
        segs = {s["index"]: s for s in data["structureSegments"]}
        assert (segs[0]["startSec"], segs[0]["endSec"]) == (0.0, 4.0)
        assert (segs[1]["startSec"], segs[1]["endSec"]) == (4.0, 10.0)
        assert data["manualEdits"]["shots"] == [
            {
                "index": 2,
                "fields": [],
                "provenSellingPoints": True,
                "onScreenText": False,
                "segmentIndex": True,
                "transcriptSpeakers": [],
            }
        ]
        originals = client.get(base + "/originals").json()["data"]
        assert originals["shots"]["2"]["segmentIndex"] == 0
        assert originals["shots"]["2"]["provenSellingPoints"] == ""

        # 提交与当前相同的段落不算修订
        same = client.put(base + "/revision", json={"shots": [{"shotIndex": 2, "segmentIndex": 1}]})
        assert same.status_code == 400

        # 只恢复段落：镜头回到段落 0、段起止还原，卖点修订仍保留
        r = client.post(base + "/restore", json={"shots": [{"shotIndex": 2, "segmentIndex": True}]})
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        restored = next(s for s in data["shots"] if s["index"] == 2)
        assert restored["segmentIndex"] == 0 and restored["provenSellingPoints"] == "轻便"
        segs = {s["index"]: s for s in data["structureSegments"]}
        assert (segs[0]["startSec"], segs[0]["endSec"]) == (0.0, 7.0)
        assert (segs[1]["startSec"], segs[1]["endSec"]) == (7.0, 10.0)
        assert data["manualEdits"]["shots"] == [
            {
                "index": 2,
                "fields": [],
                "provenSellingPoints": True,
                "onScreenText": False,
                "segmentIndex": False,
                "transcriptSpeakers": [],
            }
        ]
        originals = client.get(base + "/originals").json()["data"]
        assert originals["shots"]["2"]["segmentIndex"] is None

        # 再恢复卖点：人工修订与原值都清空
        r = client.post(
            base + "/restore",
            json={"shots": [{"shotIndex": 2, "provenSellingPoints": True}]},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        assert data["manualEdits"] is None
        assert client.get(base + "/originals").json()["data"]["shots"] == {}

        # 段落被挪空也保留原段落记录（不删段落、不丢原值）
        r = client.put(base + "/revision", json={"shots": [{"shotIndex": 3, "segmentIndex": 0}]})
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        segs = {s["index"]: s for s in data["structureSegments"]}
        assert len(segs) == 2
        assert (segs[0]["startSec"], segs[0]["endSec"]) == (0.0, 10.0)
        assert (segs[1]["startSec"], segs[1]["endSec"]) == (7.0, 10.0)
    finally:
        _cleanup(item_id, report_id)


def test_batch_create_reports_skips_unavailable(client: TestClient, api: str) -> None:
    a = "tdtestitem00000000000000000009"
    b = "tdtestitem00000000000000000010"
    c = "tdtestitem00000000000000000011"
    d = "tdtestitem00000000000000000012"
    c_report = "tdtestreport000000000000000009"
    _add_item(a)
    _add_item(b, import_status="importing")
    _add_item(c)
    _add_report(c_report, c, status="running", result=None)
    report_a = ""
    try:
        r = client.post(
            api + "/teardown/reports/batch",
            json={"itemIds": [a, a, b, c, "missing", d], "templateId": "builtin"},
        )
        assert r.status_code == 201, r.text
        data = r.json()["data"]
        assert [x["itemId"] for x in data["created"]] == [a]
        assert data["created"][0]["status"] == "queued"
        report_a = data["created"][0]["id"]
        skipped = {x["itemId"]: x["reason"] for x in data["skipped"]}
        assert skipped[b] == "视频尚未导入完成"
        assert skipped[c] == "已有正在进行的拆解"
        assert skipped["missing"] == "视频不存在"
        assert skipped[d] == "视频不存在"
        reports = client.get(api + f"/teardown/items/{a}/reports").json()["data"]
        assert [x["id"] for x in reports] == [report_a]

        # 已有 queued 报告的视频再次批量会被跳过
        again = client.post(
            api + "/teardown/reports/batch", json={"itemIds": [a], "templateId": "builtin"}
        )
        assert again.status_code == 201
        assert again.json()["data"]["created"] == []
        assert again.json()["data"]["skipped"][0]["reason"] == "已有正在进行的拆解"

        assert (
            client.post(
                api + "/teardown/reports/batch", json={"itemIds": [], "templateId": "builtin"}
            ).status_code
            == 400
        )
        assert (
            client.post(
                api + "/teardown/reports/batch", json={"itemIds": [a], "templateId": "missing"}
            ).status_code
            == 400
        )
        too_many = [f"x{i}" for i in range(21)]
        assert (
            client.post(
                api + "/teardown/reports/batch",
                json={"itemIds": too_many, "templateId": "builtin"},
            ).status_code
            == 400
        )
    finally:
        _cleanup(a, report_a or "none")
        _cleanup(b, "none")
        _cleanup(c, c_report)


def test_script_draft_history_by_report(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module

    item_id = "tdtestitem00000000000000000013"
    report_id = "tdtestreport000000000000000013"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())
    calls: list[str] = []

    async def fake_generate(
        *,
        item_title: str,
        result: dict[str, Any],
        product_name: str,
        points: list[str],
        audience: str,
        extra: str,
        duration_sec: float,
        insight_notes: Any = (),
        shot_indices: Any = (),
        llm_settings: Any = None,
    ) -> tuple[dict[str, Any], str]:
        calls.append(product_name)
        n = len(calls)
        half = round(duration_sec / 2, 1)
        return (
            {
                "title": f"脚本{n}",
                "summary": "说明",
                "shots": [
                    {
                        "index": 1,
                        "duration_sec": half,
                        "voiceover": "口播一",
                        "visual_prompt": "画面一",
                    },
                    {
                        "index": 2,
                        "duration_sec": half,
                        "voiceover": "口播二",
                        "visual_prompt": "画面二",
                    },
                ],
                "video_prompt": f"【总体描述】脚本{n}，{duration_sec:.0f}秒",
                "reference_slots": [
                    {"index": 1, "role": "产品正面图", "note": "锁定款式、配色与结构"}
                ],
            },
            "fake/script-model",
        )

    monkeypatch.setattr(worker_module, "generate_script", fake_generate)
    script_ids: list[str] = []

    def run_job(script_id: str) -> None:
        asyncio.run(
            worker_module.generate_script_draft(
                Job(name="teardown.script", payload={"scriptId": script_id})
            )
        )

    try:
        empty = client.get(api + f"/teardown/reports/{report_id}/scripts")
        assert empty.status_code == 200 and empty.json()["data"] == []

        first = client.post(
            api + f"/teardown/reports/{report_id}/scripts",
            json={
                "productName": "产品A",
                "sellingPoints": "轻便",
                "durationSec": 15,
                "shotIndices": [1],
            },
        )
        assert first.status_code == 201, first.text
        first_data = first.json()["data"]
        id1 = first_data["id"]
        script_ids.append(id1)
        # 请求立即返回 queued，不再在接口里同步等模型
        assert first_data["status"] == "queued"
        assert first_data["script"]["title"] == ""
        assert calls == []

        # 生成中不允许重复发起，也不允许编辑空草稿
        duplicate = client.post(
            api + f"/teardown/reports/{report_id}/scripts",
            json={
                "productName": "产品B",
                "sellingPoints": "耐用",
                "durationSec": 15,
                "shotIndices": [1],
            },
        )
        assert duplicate.status_code == 409
        editing_queued = client.put(
            api + f"/teardown/scripts/{id1}",
            json={
                "script": {
                    "title": "x",
                    "summary": "",
                    "shots": [
                        {"index": 1, "durationSec": 5, "voiceover": "a", "visualPrompt": "b"}
                    ],
                }
            },
        )
        assert editing_queued.status_code == 400

        # worker 领取并完成生成
        run_job(id1)
        listed = client.get(api + f"/teardown/reports/{report_id}/scripts").json()["data"]
        assert len(listed) == 1
        assert listed[0]["status"] == "succeeded"
        assert listed[0]["finishedAt"]
        assert listed[0]["script"]["title"] == "脚本1"
        assert listed[0]["script"]["videoPrompt"] == "【总体描述】脚本1，15秒"

        second = client.post(
            api + f"/teardown/reports/{report_id}/scripts",
            json={
                "productName": "产品B",
                "sellingPoints": "耐用",
                "durationSec": 15,
                "shotIndices": [1],
            },
        )
        assert second.status_code == 201, second.text
        id2 = second.json()["data"]["id"]
        script_ids.append(id2)
        assert second.json()["data"]["status"] == "queued"
        run_job(id2)
        run_job(id2)  # 已成功的不再被重复领取

        listed = client.get(api + f"/teardown/reports/{report_id}/scripts").json()["data"]
        assert [x["id"] for x in listed] == [id2, id1]
        assert listed[0]["brief"]["productName"] == "产品B"
        assert listed[0]["brief"]["shotIndices"] == [1]
        assert listed[0]["script"]["title"] == "脚本2"
        assert listed[0]["script"]["videoPrompt"] == "【总体描述】脚本2，15秒"
        assert listed[0]["script"]["referenceSlots"] == [
            {"index": 1, "role": "产品正面图", "note": "锁定款式、配色与结构"}
        ]

        # 保存旧草稿后按更新时间排到最前，且不改动另一条草稿
        updated = client.put(
            api + f"/teardown/scripts/{id1}",
            json={
                "script": {
                    "title": "脚本1修订",
                    "summary": "s",
                    "shots": [
                        {
                            "index": 1,
                            "durationSec": 5,
                            "voiceover": "a",
                            "visualPrompt": "b",
                            "speaker": "女声",
                            "dialogue": [{"speaker": "女声", "text": "a"}],
                        }
                    ],
                    "videoPrompt": "【总体描述】修订后的详细提示词",
                    "referenceSlots": [{"index": 4, "role": " 产品正面图 ", "note": " 锁定外观 "}],
                }
            },
        )
        assert updated.status_code == 200, updated.text
        listed = client.get(api + f"/teardown/reports/{report_id}/scripts").json()["data"]
        assert [x["id"] for x in listed] == [id1, id2]
        assert listed[0]["script"]["title"] == "脚本1修订"
        assert listed[0]["script"]["videoPrompt"] == "【总体描述】修订后的详细提示词"
        assert listed[0]["script"]["referenceSlots"] == [
            {"index": 1, "role": "产品正面图", "note": "锁定外观"}
        ]
        assert listed[0]["script"]["shots"][0]["speaker"] == "女声"
        assert listed[0]["script"]["shots"][0]["dialogue"] == [
            {"speaker": "女声", "text": "a"}
        ]
        assert listed[1]["script"]["title"] == "脚本2"
        assert client.get(api + "/teardown/reports/missing/scripts").status_code == 404
    finally:

        async def cleanup_scripts() -> None:
            async with get_session_factory()() as session:
                from modules.teardown.models import TeardownScript

                if script_ids:
                    await session.execute(
                        delete(TeardownScript).where(TeardownScript.id.in_(script_ids))
                    )
                    await session.commit()

        asyncio.run(cleanup_scripts())
        _cleanup(item_id, report_id)


def test_script_job_failure_and_recover_interrupted(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module
    from modules.teardown.models import TeardownScript

    item_id = "tdtestitem00000000000000000017"
    report_id = "tdtestreport000000000000000017"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())

    async def boom(**kwargs: Any) -> tuple[dict[str, Any], str]:
        raise RuntimeError("模型调用超时")

    monkeypatch.setattr(worker_module, "generate_script", boom)
    script_ids: list[str] = []
    try:
        created = client.post(
            api + f"/teardown/reports/{report_id}/scripts",
            json={
                "productName": "产品C",
                "sellingPoints": "便携",
                "durationSec": 15,
                "shotIndices": [1],
            },
        )
        assert created.status_code == 201, created.text
        sid = created.json()["data"]["id"]
        script_ids.append(sid)
        asyncio.run(
            worker_module.generate_script_draft(
                Job(name="teardown.script", payload={"scriptId": sid})
            )
        )
        failed = client.get(api + f"/teardown/scripts/{sid}").json()["data"]
        assert failed["status"] == "failed"
        assert failed["errorMessage"] == "模型调用超时"
        assert failed["finishedAt"]
        # 失败草稿不可编辑；失败后允许重新发起
        edit_failed = client.put(
            api + f"/teardown/scripts/{sid}",
            json={
                "script": {
                    "title": "x",
                    "summary": "",
                    "shots": [
                        {"index": 1, "durationSec": 5, "voiceover": "a", "visualPrompt": "b"}
                    ],
                }
            },
        )
        assert edit_failed.status_code == 400
        retry = client.post(
            api + f"/teardown/reports/{report_id}/scripts",
            json={
                "productName": "产品C",
                "sellingPoints": "便携",
                "durationSec": 15,
                "shotIndices": [1],
            },
        )
        assert retry.status_code == 201, retry.text
        sid2 = retry.json()["data"]["id"]
        script_ids.append(sid2)
        asyncio.run(worker_module.recover_interrupted())
        interrupted = client.get(api + f"/teardown/scripts/{sid2}").json()["data"]
        assert interrupted["status"] == "failed"
        assert "中断" in interrupted["errorMessage"]
    finally:

        async def cleanup_scripts() -> None:
            async with get_session_factory()() as session:
                if script_ids:
                    await session.execute(
                        delete(TeardownScript).where(TeardownScript.id.in_(script_ids))
                    )
                    await session.commit()

        asyncio.run(cleanup_scripts())
        _cleanup(item_id, report_id)



def test_script_shot_selection_validation(client: TestClient, api: str) -> None:
    item_id = "tdtestitem00000000000000000076"
    report_id = "tdtestreport000000000000000076"
    result = _report_result()
    result["shots"] = [
        {**result["shots"][0], "index": 1, "start_sec": 0.0, "end_sec": 5.0},
        {**result["shots"][0], "index": 2, "start_sec": 5.0, "end_sec": 11.0},
        {**result["shots"][0], "index": 3, "start_sec": 11.0, "end_sec": 18.0},
        {**result["shots"][0], "index": 4, "start_sec": 18.0, "end_sec": 23.0},
    ]
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=result)
    base = {"productName": "产品", "sellingPoints": "轻便", "durationSec": 12}
    url = api + f"/teardown/reports/{report_id}/scripts"
    try:
        missing = client.post(url, json=base)
        assert missing.status_code == 400 and "请选择要复刻的镜头" in missing.text
        gap = client.post(url, json={**base, "shotIndices": [1, 3]})
        assert gap.status_code == 400 and "连续" in gap.text
        unknown = client.post(url, json={**base, "shotIndices": [9]})
        assert unknown.status_code == 400 and "不在拆解报告" in unknown.text
        over = client.post(url, json={**base, "shotIndices": [1, 2, 3]})
        assert over.status_code == 400 and "超过 15 秒上限" in over.text
        long_duration = client.post(url, json={**base, "shotIndices": [1], "durationSec": 16})
        assert long_duration.status_code == 400 and "目标时长" in long_duration.text
        short_duration = client.post(url, json={**base, "shotIndices": [1], "durationSec": 0.5})
        assert short_duration.status_code == 400 and "目标时长" in short_duration.text

        valid = client.post(url, json={**base, "shotIndices": [2, 3], "durationSec": 0})
        assert valid.status_code == 201, valid.text
        data = valid.json()["data"]
        assert data["status"] == "queued"
        assert data["brief"]["shotIndices"] == [2, 3]
        assert data["brief"]["durationSec"] == 13.0
        script_id = data["id"]
    finally:

        async def cleanup_script() -> None:
            async with get_session_factory()() as session:
                await session.execute(
                    delete(TeardownScript).where(TeardownScript.id == script_id)
                )
                await session.commit()

        if "script_id" in locals():
            asyncio.run(cleanup_script())
        _cleanup(item_id, report_id)


def test_script_shot_selection_filters_unselected_shots() -> None:
    from modules.teardown import script_gen

    result = _report_result()
    result["shots"] = [
        {
            "index": 1,
            "start_sec": 0.0,
            "end_sec": 5.0,
            "transcript_zh": "镜一台词",
            "fields": {"visual": "画面一"},
        },
        {
            "index": 2,
            "start_sec": 5.0,
            "end_sec": 12.0,
            "transcript_zh": "镜二台词",
            "fields": {"visual": "画面二"},
        },
        {
            "index": 3,
            "start_sec": 12.0,
            "end_sec": 18.0,
            "transcript_zh": "镜三台词",
            "fields": {"visual": "画面三"},
        },
    ]
    result["structure_segments"] = [
        {"index": 0, "start_sec": 0.0, "end_sec": 5.0, "label": "开头", "stage": "opening"},
        {"index": 1, "start_sec": 5.0, "end_sec": 18.0, "label": "中段", "stage": "middle"},
    ]
    assert script_gen.validate_shot_range(result, [2, 3]) == ([2, 3], 13.0)
    with pytest.raises(ValueError, match="连续"):
        script_gen.validate_shot_range(result, [1, 3])
    with pytest.raises(ValueError, match="超过 15 秒"):
        script_gen.validate_shot_range(result, [1, 2, 3])

    script_msgs = script_gen.build_script_messages(
        item_title="参考",
        result=result,
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=13,
        shot_indices=[2, 3],
        user_prompt_template="{{payload_json}}\u0000{{shot_count}}\u0000{{duration_sec}}",
    )
    payload_text, shot_count, duration_text = script_msgs[1].content.split("\u0000")
    payload = json.loads(payload_text)
    reference = payload["reference"]
    assert [shot["index"] for shot in reference["shots"]] == [2, 3]
    assert reference["selection"] == {
        "shotIndices": [2, 3],
        "startSec": 5.0,
        "endSec": 18.0,
        "durationSec": 13.0,
    }
    assert [segment["label"] for segment in reference["segments"]] == ["中段"]
    assert reference["videoFields"] == {} and reference["videoTags"] == {}
    assert "镜一台词" not in payload_text
    assert shot_count == "2" and duration_text == "13"

    prompt_msgs = script_gen.build_prompt_messages(
        item_title="参考",
        result=result,
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=13,
        script={
            "title": "脚本",
            "summary": "",
            "shots": [
                {"index": 1, "duration_sec": 13, "voiceover": "口播", "visual_prompt": "画面"}
            ],
        },
        shot_indices=[2, 3],
        user_prompt_template="{{payload_json}}",
    )
    prompt_payload = json.loads(prompt_msgs[1].content)
    assert [shot["index"] for shot in prompt_payload["reference"]["shots"]] == [2, 3]
    assert "镜一台词" not in prompt_msgs[1].content


def test_prompt_payload_scales_timeline_to_integer_and_carries_digest() -> None:
    """提示词阶段：时间边界按整秒总时长换算；参考摘要带全量镜头字段/OCR/整条字段/标签。"""
    from modules.teardown import script_gen

    result = _report_result()
    result["shots"] = [
        {
            "index": 1,
            "start_sec": 0.0,
            "end_sec": 3.44,
            "transcript_zh": "第一镜台词",
            "transcript_original": "第一镜台词",
            "on_screen_text": ["屏幕文字A"],
            "function_tags": [{"tag_id": "t-34", "name": "产品展示"}],
            "fields": {
                "visual": "手部展示产品",
                "scene": "室内木桌",
                "shot_size": "近景",
                "camera_move": "固定",
                "action": "翻转展示",
                "props": "红色文胸",
                "character": "仅手部出镜",
            },
        },
        {
            "index": 2,
            "start_sec": 3.44,
            "end_sec": 7.6,
            "transcript_zh": "第二镜台词",
            "transcript_original": "",
            "on_screen_text": [],
            "function_tags": [],
            "fields": {"visual": "上身展示", "scene": "室内木桌", "character": "年轻女性"},
        },
    ]
    result["video_fields"] = [
        {"key": "content_direction", "label": "内容方向", "value": "口播种草"},
        {"key": "audience", "label": "目标人群", "value": "年轻女性"},
        {"key": "product_info", "label": "产品信息", "value": "雨范塑形内衣"},
        {"key": "core_selling_points", "label": "核心卖点", "value": ["聚拢", "无痕"]},
    ]
    result["video_tags"] = [
        {
            "group_id": G_FORM,
            "group_name": "创意形式",
            "tags": [{"tag_id": "t-14", "name": "口播"}],
        }
    ]
    msgs = script_gen.build_prompt_messages(
        item_title="参考",
        result=result,
        product_name="产品",
        points=["轻便"],
        audience="人群",
        extra="",
        duration_sec=7.6,
        script={
            "title": "脚本",
            "summary": "",
            "shots": [
                {
                    "index": 1,
                    "duration_sec": 3.44,
                    "voiceover": "口播一",
                    "visual_prompt": "画面一",
                },
                {
                    "index": 2,
                    "duration_sec": 4.16,
                    "voiceover": "口播二",
                    "visual_prompt": "画面二",
                },
            ],
        },
        shot_indices=[1, 2],
        user_prompt_template="{{payload_json}}",
    )
    payload = json.loads(msgs[1].content)
    shots = payload["script"]["shots"]
    assert shots[0]["startSec"] == 0.0
    assert shots[0]["endSec"] == 3.6
    assert shots[1]["startSec"] == 3.6
    assert shots[-1]["endSec"] == 8.0  # 7.6 四舍五入取整
    ref_shots = payload["reference"]["shots"]
    assert set(ref_shots[0]["fields"]) == {
        "visual",
        "scene",
        "shot_size",
        "camera_move",
        "action",
        "props",
        "character",
    }
    assert ref_shots[0]["onScreenText"] == ["屏幕文字A"]
    assert ref_shots[0]["functionTags"] == ["产品展示"]
    assert payload["reference"]["videoFields"] == {
        "content_direction": "口播种草",
        "audience": "年轻女性",
    }
    assert payload["reference"]["videoTags"] == {"创意形式": ["口播"]}


def test_reference_digest_sanitizes_old_product_for_other_category() -> None:
    """换品 brief：参考摘要去旧品牌；非内衣 brief 把内衣词换成产品；未提促销时删旧促销句。"""
    from modules.teardown import script_gen

    result = _report_result()
    result["shots"] = [
        {
            "index": 1,
            "start_sec": 0.0,
            "end_sec": 5.0,
            "transcript_zh": "雨范年终大促全场一折买一送一，文胸只要这个数",
            "on_screen_text": ["语梵文胸"],
            "fields": {
                "visual": "女主播手持红色文胸展示",
                "character": "身穿黑色蕾丝内衣",
                "props": "红色文胸",
                "scene": "室内",
            },
        }
    ]
    result["video_fields"] = [
        {"key": "product_info", "label": "产品信息", "value": "雨范塑形内衣"},
        {"key": "content_direction", "label": "内容方向", "value": "活动促销"},
    ]

    def digest(product_name: str, points: list[str]) -> dict[str, Any]:
        msgs = script_gen.build_prompt_messages(
            item_title="参考",
            result=result,
            product_name=product_name,
            points=points,
            audience="人群",
            extra="",
            duration_sec=5,
            script={
                "title": "",
                "summary": "",
                "shots": [
                    {"index": 1, "duration_sec": 5, "voiceover": "", "visual_prompt": ""}
                ],
            },
            shot_indices=[1],
            user_prompt_template="{{payload_json}}",
        )
        return json.loads(msgs[1].content)["reference"]

    ref = digest("防晒喷雾", ["SPF50+"])
    blob = json.dumps(ref, ensure_ascii=False)
    shot = ref["shots"][0]
    assert "雨范" not in blob and "语梵" not in blob
    assert "文胸" not in shot["fields"]["visual"] and "产品" in shot["fields"]["visual"]
    assert "内衣" not in shot["fields"]["character"]
    assert "一折" not in shot["transcript"] and "买一送一" not in shot["transcript"]
    assert ref["videoFields"] == {"content_direction": "活动促销"}

    # 内衣 brief 且 brief 提到促销：保留内衣词与旧促销
    ref2 = digest("无痕文胸", ["买一送一"])
    blob2 = json.dumps(ref2, ensure_ascii=False)
    assert "雨范" not in blob2
    assert "文胸" in ref2["shots"][0]["fields"]["visual"]
    assert "一折" in ref2["shots"][0]["transcript"]


def test_script_tasks_list_retry_and_legacy_filter(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module

    item_id = "tdtestitem00000000000000000077"
    report_id = "tdtestreport000000000000000077"
    legacy_id = "tdtestscript000000000000000077"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())
    attempts = {"n": 0}

    async def fake_generate(**kwargs: Any) -> tuple[dict[str, Any], str]:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("模型调用超时")
        return (
            {
                "title": "复刻脚本",
                "summary": "",
                "shots": [
                    {"index": 1, "duration_sec": 10, "voiceover": "口播", "visual_prompt": "画面"}
                ],
                "video_prompt": "【总体描述】测试提示词",
                "reference_slots": [],
            },
            "fake/model",
        )

    monkeypatch.setattr(worker_module, "generate_script", fake_generate)

    async def seed_legacy() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownScript(
                    id=legacy_id,
                    report_id=report_id,
                    item_id=item_id,
                    brief={"selling_points": "旧"},
                    script={},
                    model="",
                    status="succeeded",
                    error_message="",
                )
            )
            await session.commit()

    asyncio.run(seed_legacy())
    script_ids = [legacy_id]
    try:
        created = client.post(
            api + f"/teardown/reports/{report_id}/scripts",
            json={
                "productName": "产品A",
                "sellingPoints": "轻便",
                "durationSec": 10,
                "shotIndices": [1],
            },
        )
        assert created.status_code == 201, created.text
        sid = created.json()["data"]["id"]
        script_ids.append(sid)
        asyncio.run(
            worker_module.generate_script_draft(
                Job(name="teardown.script", payload={"scriptId": sid})
            )
        )
        failed = client.get(api + f"/teardown/scripts/{sid}").json()["data"]
        assert failed["status"] == "failed" and failed["errorMessage"] == "模型调用超时"

        tasks = client.get(api + "/teardown/scripts").json()["data"]
        by_id = {task["id"]: task for task in tasks}
        assert legacy_id not in by_id
        task = by_id[sid]
        assert task["itemTitle"] == "测试视频"
        assert task["videoUrl"]
        assert task["brief"]["shotIndices"] == [1]
        assert task["shots"] == [
            {
                "index": 1,
                "startSec": 0.0,
                "endSec": 10.0,
                "durationSec": 10.0,
                "transcript": "",
                "keyframeUrl": "",
            }
        ]

        retried = client.post(api + f"/teardown/scripts/{sid}/retry")
        assert retried.status_code == 200, retried.text
        assert retried.json()["data"]["status"] == "queued"
        asyncio.run(
            worker_module.generate_script_draft(
                Job(name="teardown.script", payload={"scriptId": sid})
            )
        )
        listed = client.get(api + "/teardown/scripts").json()["data"]
        done = {task["id"]: task for task in listed}[sid]
        assert done["status"] == "succeeded"
        assert done["script"]["videoPrompt"] == "【总体描述】测试提示词"

        again = client.post(api + f"/teardown/scripts/{sid}/retry")
        assert again.status_code == 200, again.text
        assert again.json()["data"]["status"] == "queued"
        busy = client.post(api + f"/teardown/scripts/{sid}/retry")
        assert busy.status_code == 400 and "只有已完成或失败" in busy.text
        asyncio.run(
            worker_module.generate_script_draft(
                Job(name="teardown.script", payload={"scriptId": sid})
            )
        )

        updated = client.put(
            api + f"/teardown/scripts/{sid}",
            json={
                "script": {
                    "title": "改后标题",
                    "summary": "",
                    "shots": [
                        {
                            "index": 1,
                            "durationSec": 10,
                            "voiceover": "口播改",
                            "visualPrompt": "画面改",
                        }
                    ],
                    "videoPrompt": "【总体描述】改后提示词",
                    "referenceSlots": [],
                }
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["data"]["script"]["videoPrompt"] == "【总体描述】改后提示词"
    finally:

        async def cleanup() -> None:
            async with get_session_factory()() as session:
                await session.execute(
                    delete(TeardownScript).where(TeardownScript.id.in_(script_ids))
                )
                await session.commit()

        asyncio.run(cleanup())
        _cleanup(item_id, report_id)


def test_compare_history_list_and_filters(client: TestClient, api: str) -> None:
    item_a = "tdtestitem00000000000000000014"
    item_b = "tdtestitem00000000000000000015"
    report_a = "tdtestreport000000000000000014"
    report_b = "tdtestreport000000000000000015"
    report_c = "tdtestreport000000000000000016"
    c_old = "tdtestcomp00000000000000000001"
    c_new = "tdtestcomp00000000000000000002"
    c_other = "tdtestcomp00000000000000000003"
    _add_item(item_a)
    _add_item(item_b)
    _add_report(report_a, item_a, status="succeeded", result=_report_result())
    _add_report(report_b, item_b, status="succeeded", result=_report_result())
    _add_report(report_c, item_a, status="succeeded", result=_report_result())

    async def setup() -> None:
        from modules.teardown.models import TeardownComparison

        async with get_session_factory()() as session:
            session.add(
                TeardownComparison(
                    id=c_old,
                    left_report_id=report_a,
                    right_report_id=report_b,
                    status="succeeded",
                    conclusion=None,
                    model="fake/model",
                )
            )
            await session.commit()
            await asyncio.sleep(0.01)
            session.add(
                TeardownComparison(
                    id=c_new,
                    left_report_id=report_b,
                    right_report_id=report_a,
                    status="failed",
                    conclusion=None,
                    model="",
                    error_message="模型失败",
                )
            )
            await session.commit()
            await asyncio.sleep(0.01)
            session.add(
                TeardownComparison(
                    id=c_other,
                    left_report_id=report_a,
                    right_report_id=report_c,
                    status="succeeded",
                    conclusion=None,
                    model="fake/model",
                )
            )
            await session.commit()

    asyncio.run(setup())
    try:
        listed = client.get(api + "/teardown/compare").json()["data"]
        by_id = {x["id"]: x for x in listed}
        assert {c_old, c_new, c_other} <= set(by_id)
        positions = {x["id"]: i for i, x in enumerate(listed)}
        assert positions[c_other] < positions[c_new] < positions[c_old]
        assert by_id[c_old]["leftTitle"] == "测试视频"
        assert by_id[c_old]["rightTitle"] == "测试视频"
        assert by_id[c_new]["status"] == "failed"
        assert by_id[c_new]["errorMessage"] == "模型失败"

        pair = client.get(
            api + "/teardown/compare",
            params={"leftReportId": report_a, "rightReportId": report_b},
        ).json()["data"]
        assert [x["id"] for x in pair] == [c_new, c_old]

        single = client.get(api + "/teardown/compare", params={"leftReportId": report_a}).json()[
            "data"
        ]
        assert [x["id"] for x in single] == [c_other, c_new, c_old]

        limited = client.get(
            api + "/teardown/compare", params={"leftReportId": report_a, "limit": 2}
        ).json()["data"]
        assert [x["id"] for x in limited] == [c_other, c_new]
    finally:

        async def cleanup() -> None:
            from sqlalchemy import delete as sa_delete

            from modules.teardown.models import TeardownComparison

            async with get_session_factory()() as session:
                await session.execute(
                    sa_delete(TeardownComparison).where(
                        TeardownComparison.id.in_([c_old, c_new, c_other])
                    )
                )
                await session.commit()

        asyncio.run(cleanup())
        _cleanup(item_a, report_a)
        _cleanup(item_b, report_b)
        _cleanup(item_a, report_c)


def test_comparison_source_updated_flag_and_blocks_payload(
    client: TestClient, api: str
) -> None:
    from modules.teardown.compare import build_blocks, normalize_conclusion, result_fingerprint
    from modules.teardown.models import TeardownComparison, TeardownReport

    item_a = "tdtestitem00000000000000000081"
    item_b = "tdtestitem00000000000000000082"
    report_a = "tdtestreport000000000000000081"
    report_b = "tdtestreport000000000000000082"
    comp_id = "tdtestcomp00000000000000000081"
    result_a = _report_result()
    result_b = _report_result()
    result_b["video"] = {"duration": 10}
    _add_item(item_a)
    _add_item(item_b)
    _add_report(report_a, item_a, status="succeeded", result=result_a)
    _add_report(report_b, item_b, status="succeeded", result=result_b)
    blocks_a, stats_a = build_blocks(result_a, "a")
    blocks_b, stats_b = build_blocks(result_b, "b")
    conclusion = normalize_conclusion(
        {
            "summary": "总结",
            "differences": [{"aBlockId": "a-1", "bBlockId": "b-1", "diff": "差异"}],
            "learnings": ["借鉴"],
            "suggestions": ["建议"],
        },
        blocks_a=blocks_a,
        blocks_b=blocks_b,
        stats_a=stats_a,
        stats_b=stats_b,
    )

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownComparison(
                    id=comp_id,
                    left_report_id=report_a,
                    right_report_id=report_b,
                    left_snapshot_hash=result_fingerprint(result_a),
                    right_snapshot_hash=result_fingerprint(result_b),
                    status="succeeded",
                    conclusion=conclusion,
                    model="fake/model",
                )
            )
            await session.commit()

    asyncio.run(seed())
    try:
        got = client.get(api + f"/teardown/compare/{comp_id}")
        assert got.status_code == 200, got.text
        data = got.json()["data"]
        assert data["sourceUpdated"] is False
        assert [b["id"] for b in data["conclusion"]["blocksA"]] == ["a-1"]
        assert data["conclusion"]["blocksA"][0]["shots"][0]["index"] == 1
        assert data["conclusion"]["blocksA"][0]["coveredSec"] == 10.0
        assert data["conclusion"]["statsB"]["totalDurationSec"] == 10.0
        assert data["conclusion"]["differences"] == [
            {"aBlockId": "a-1", "bBlockId": "b-1", "diff": "差异"}
        ]

        async def mutate() -> None:
            async with get_session_factory()() as session:
                rep = await session.get(TeardownReport, report_b)
                assert rep is not None and isinstance(rep.result, dict)
                changed = dict(rep.result)
                changed["translated"] = False
                rep.result = changed
                await session.commit()

        asyncio.run(mutate())
        updated = client.get(api + f"/teardown/compare/{comp_id}").json()["data"]
        assert updated["sourceUpdated"] is True
        latest = client.get(
            api + "/teardown/compare/latest",
            params={"leftReportId": report_a, "rightReportId": report_b},
        ).json()["data"]
        assert latest["id"] == comp_id and latest["sourceUpdated"] is True
    finally:

        async def cleanup() -> None:
            from sqlalchemy import delete as sa_delete

            async with get_session_factory()() as session:
                await session.execute(
                    sa_delete(TeardownComparison).where(TeardownComparison.id == comp_id)
                )
                await session.commit()

        asyncio.run(cleanup())
        _cleanup(item_a, report_a)
        _cleanup(item_b, report_b)


def test_generate_script_two_stage_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import script_gen
    from modules.teardown.pipeline import PipelineError

    monkeypatch.setattr(
        script_gen, "select_models", lambda **kwargs: SimpleNamespace(text="fake/text")
    )
    script_payload = {
        "title": "脚本",
        "summary": "说明",
        "shots": [{"index": 1, "durationSec": 5, "voiceover": "口播", "visualPrompt": "画面"}],
    }
    prompt_payload = {
        "videoPrompt": "【总体描述】测试",
        "referenceSlots": [{"index": 1, "role": "产品正面图", "note": "锁定外观"}],
    }
    calls: list[int] = []

    async def two_stage(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ):
        calls.append(max_tokens)
        return (script_payload if len(calls) % 2 == 1 else prompt_payload), 10

    monkeypatch.setattr(script_gen, "_call_json_retry", two_stage)
    body, model = asyncio.run(
        script_gen.generate_script(
            item_title="参考",
            result=_report_result(),
            product_name="产品",
            points=["轻便"],
            audience="人群",
            extra="",
            duration_sec=5,
            shot_indices=[1],
        )
    )
    assert model == "fake/text" and len(calls) == 2
    # 模型漏写【负面提示词】时 normalize_video_prompt 会补齐模板库固定两行
    assert body["video_prompt"] == (
        "【总体描述】测试\n\n【负面提示词】\n"
        "无字幕、无文字、无贴纸、无UI或水印；不出现平台文字或竞品品牌字样\n"
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；"
    )
    assert body["reference_slots"][0]["role"] == "产品正面图"

    async def second_fails(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ):
        calls.append(max_tokens)
        if len(calls) % 2 == 1:
            return script_payload, 10
        raise PipelineError("拆解超过总时长预算")

    monkeypatch.setattr(script_gen, "_call_json_retry", second_fails)
    body2, _ = asyncio.run(
        script_gen.generate_script(
            item_title="参考",
            result=_report_result(),
            product_name="产品",
            points=["轻便"],
            audience="人群",
            extra="",
            duration_sec=5,
            shot_indices=[1],
        )
    )
    assert body2["title"] == "脚本"
    assert body2["video_prompt"] == "" and body2["reference_slots"] == []


def test_youmi_helpers_parse_and_map() -> None:
    from modules.teardown import youmi as youmi_module

    assert youmi_module.parse_cn_number("511万") == 5_110_000
    assert youmi_module.parse_cn_number("82.5万") == 825_000
    assert youmi_module.parse_cn_number("2975") == 2975
    assert youmi_module.parse_cn_number("-") == 0
    item = {
        "material": {
            "id": "abc123",
            "slogan": "<em>雨</em>范新款文胸 #带货",
            "duration": 5,
            "impression_inc_2y": "72.5万",
            "impressionInc2yDefinite": "72.5万",
            "shareUrl": "https://link.youcloud.com?x=1",
            "cc_uids": ["2524912824882067"],
            "socialInfo": {
                "like": {"valueDefinite": "4100", "value": "4100"},
                "comment": {"valueDefinite": "109", "value": "109"},
            },
            "resource": [
                {
                    "url": "https://cdn.example/x.mp4?auth=1",
                    "type": "mp4",
                    "poster": "https://cdn.example/cover.jpg",
                }
            ],
        }
    }
    m = youmi_module._to_material(item, {"2524912824882067": "雨范内衣旗舰店"}, "")
    assert m is not None
    assert m.external_id == "abc123"
    assert m.title == "雨范新款文胸 #带货"
    assert m.duration_sec == 5
    assert m.author_name == "雨范内衣旗舰店"
    assert "曝光 72.5万" in m.metrics and "点赞 4100" in m.metrics
    assert m.video_url.startswith("https://cdn.example/x.mp4")
    assert m.source_url == "https://link.youcloud.com?x=1"
    assert m.cover_url == "https://cdn.example/cover.jpg"


def test_youmi_search_sorts_top10_and_keyword_category(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from modules.teardown import youmi as youmi_module

    items = []
    imps = [
        "10万", "72.5万", "511万", "3万", "82万", "1000",
        "20万", "8.8万", "65万", "51万", "40万", "0",
    ]
    for idx, imp in enumerate(imps):
        items.append(
            {
                "material": {
                    "id": f"m{idx:02d}",
                    "slogan": f"素材{idx}",
                    "duration": 5,
                    "impression_inc_2y": imp,
                    "impressionInc2yDefinite": imp,
                    "cc_uids": ["u1"],
                    "resource": [{"url": "https://cdn.example/v.mp4", "type": "mp4"}],
                }
            }
        )

    async def fake_fetch(payload):
        return items, {"author": "雨范内衣旗舰店", "total": 1845}

    async def fake_authors(_items):
        return {"u1": "雨范内衣旗舰店"}

    original_fetch = youmi_module._fetch_list
    monkeypatch.setattr(youmi_module, "_fetch_list", fake_fetch)
    monkeypatch.setattr(youmi_module, "_author_names", fake_authors)
    payload = SimpleNamespace(mode="competitor", query="雨范", type="账号", page=1, category="")
    res = asyncio.run(youmi_module.search(payload))
    assert len(res["items"]) == 10
    assert [x["externalId"] for x in res["items"]][:3] == ["m02", "m04", "m01"]
    assert res["hasMore"] is True
    assert res["items"][0]["authorName"] == "雨范内衣旗舰店"

    captured: dict[str, object] = {}

    async def fake_gql(operation: str, variables: dict[str, object]):
        captured["op"] = operation
        captured["vars"] = variables
        return {"globalMaterialList": {"data": [], "total": 0}}

    monkeypatch.setattr(youmi_module, "_fetch_list", original_fetch)
    monkeypatch.setattr(youmi_module, "_gql", fake_gql)
    asyncio.run(
        youmi_module._fetch_list(
            SimpleNamespace(mode="keyword", query="雨范", type="", page=1, category="120")
        )
    )
    assert captured["op"] == "getGlobalMaterialList"
    assert captured["vars"]["keyword"] == "雨范"
    assert captured["vars"]["category"] == "120"
    assert captured["vars"]["order"] == youmi_module.ORDER_EXPOSURE_DESC

    captured.clear()
    asyncio.run(
        youmi_module._fetch_list(
            SimpleNamespace(mode="keyword", query="雨范", type="", page=1, category="")
        )
    )
    assert "category" not in captured["vars"]


def test_youmi_resolve_competitor_maps_kol_and_brand(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import youmi as youmi_module

    search_payload = {
        "ysSearch": [
            {
                "type": "Kol",
                "list": [{"info": {"uid": "2524912824882067", "nickname": "雨范内衣旗舰店"}}],
            },
            {"type": "Brand", "list": [{"info": {"id": "5265942905027729374", "name": "雨范"}}]},
        ]
    }

    async def fake_gql(operation: str, variables: dict[str, object]):
        assert operation == "ysSearch"
        return search_payload

    monkeypatch.setattr(youmi_module, "_gql", fake_gql)
    kol = asyncio.run(youmi_module._resolve_competitor("雨范", "账号"))
    assert kol == {
        "op": "getKolGlobalMaterialList",
        "uid": "2524912824882067",
        "author": "雨范内衣旗舰店",
    }
    brand = asyncio.run(youmi_module._resolve_competitor("雨范", "品牌"))
    assert brand == {
        "op": "getGlobalMaterialList",
        "brandId": "5265942905027729374",
        "author": "雨范",
    }


def test_youmi_gql_retries_after_forced_relogin(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import youmi as youmi_module

    async def fake_cookies():
        return True, [{"name": "sessionId", "value": "v", "domain": ".youcloud.com"}]

    class FakeResponse:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    calls = {"n": 0, "relogin": 0}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResponse({"errors": [{"message": "expired"}]})
            return FakeResponse({"data": {"ok": 1}})

    async def fake_relogin() -> bool:
        calls["relogin"] += 1
        return True

    monkeypatch.setattr(youmi_module, "_read_cookies", fake_cookies)
    monkeypatch.setattr(youmi_module, "_has_credentials", lambda: True)
    monkeypatch.setattr(youmi_module, "_force_relogin", fake_relogin)
    monkeypatch.setattr(youmi_module.httpx, "AsyncClient", FakeClient)
    out = asyncio.run(youmi_module._gql("getGlobalMaterialList", {}))
    assert out == {"ok": 1}
    assert calls == {"n": 2, "relogin": 1}

# --------------------------------------------------------------------------- #
# 创意拆解 LLM 功能配置与调试台
# --------------------------------------------------------------------------- #


def _delete_meta_keys(keys: list[str]) -> None:
    async def run() -> None:
        from db.app_meta import AppMeta

        async with get_session_factory()() as session:
            await session.execute(delete(AppMeta).where(AppMeta.key.in_(keys)))
            await session.commit()

    asyncio.run(run())


def _llm_test_values() -> dict[str, str]:
    return {
        "LLM_TDTEST_BASE_URL": "https://example.com/v1",
        "LLM_TDTEST_API_KEY": "test-key",
        "LLM_TDTEST_MODELS": json.dumps(
            [
                {"id": "tdtest/text", "upstream": "t", "capabilities": ["text"]},
                {"id": "tdtest/vision", "upstream": "v", "capabilities": ["text", "image"]},
            ]
        ),
        "LLM_MODEL_CHAIN": json.dumps(["tdtest/text"]),
    }


def test_teardown_llm_settings_defaults_save_and_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import (
        FEATURES,
        FeatureSettings,
        FeatureState,
        read_all_feature_states,
        runtime_config,
        save_feature_state,
        validate_model_for_feature,
    )

    keys = [llm_settings.feature_meta_key(spec.key) for spec in FEATURES]
    _delete_meta_keys(keys)
    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    try:

        async def flow() -> None:
            async with get_session_factory()() as session:
                states = await read_all_feature_states(session)
                assert [spec.key for spec in FEATURES] == [
                    "translate",
                    "visual",
                    "macro",
                    "compare",
                    "insight",
                    "insight_agent",
                    "script",
                    "prompt",
                    "assemble",
                ]
                assert all(not s.customized and s.settings.model == "" for s in states.values())
                assert states["translate"].settings.system_prompt.startswith("你是翻译助手")
                assert "{{lines_json}}" in states["translate"].settings.user_prompt_template
                assert states["macro"].settings.max_tokens == 8000
                assert states["visual"].settings.concurrency == 6
                assert states["translate"].settings.concurrency == 1
                saved = await save_feature_state(
                    session,
                    "translate",
                    model="tdtest/text",
                    system_prompt="自定义翻译提示词",
                    user_prompt_template="自定义模板 {{lines_json}}",
                    temperature=0.6,
                    max_tokens=1234,
                    concurrency=2,
                    actor="tester",
                )
                assert saved.customized and saved.settings.model == "tdtest/text"
                again = (await read_all_feature_states(session))["translate"]
                assert again.customized
                assert again.settings.system_prompt == "自定义翻译提示词"
                assert again.settings.user_prompt_template == "自定义模板 {{lines_json}}"
                assert again.settings.temperature == 0.6
                assert again.settings.max_tokens == 1234
                assert again.settings.concurrency == 2

        asyncio.run(flow())

        with pytest.raises(ValueError, match="图片"):
            validate_model_for_feature("visual", "tdtest/text")
        assert validate_model_for_feature("visual", "tdtest/vision") == "tdtest/vision"
        assert validate_model_for_feature("translate", "") == ""
        with pytest.raises(ValueError):
            validate_model_for_feature("translate", "nope/missing")

        # 占位符校验与渲染
        with pytest.raises(ValueError, match="{{nope}}"):
            llm_settings.validate_user_prompt_template("translate", "x {{nope}}")
        assert (
            llm_settings.render_user_prompt("translate", "T {{lines_json}}", {"lines_json": "[1]"})
            == "T [1]"
        )

        cfg = runtime_config("translate", {}, auto_model="tdtest/text")
        assert cfg.model == "tdtest/text" and cfg.temperature == 0.2 and cfg.max_tokens == 3000
        assert "{{lines_json}}" in cfg.user_prompt_template
        saved_state = {
            "translate": FeatureState(
                FeatureSettings(
                    model="tdtest/vision",
                    system_prompt="S",
                    temperature=0.9,
                    max_tokens=99,
                ),
                True,
            )
        }
        cfg2 = runtime_config("translate", saved_state, auto_model="tdtest/text")
        assert cfg2.model == "tdtest/vision" and cfg2.system_prompt == "S"
        assert cfg2.temperature == 0.9 and cfg2.max_tokens == 99
        with pytest.raises(ValueError, match="没有可用"):
            runtime_config("compare", {}, auto_model="")

        async def bad_prompt() -> None:
            async with get_session_factory()() as session:
                with pytest.raises(BadRequest):
                    await save_feature_state(
                        session,
                        "translate",
                        model="",
                        system_prompt="   ",
                        user_prompt_template="{{lines_json}}",
                        temperature=0.2,
                        max_tokens=100,
                        actor="tester",
                    )
                with pytest.raises(BadRequest, match="未知占位符"):
                    await save_feature_state(
                        session,
                        "translate",
                        model="",
                        system_prompt="ok",
                        user_prompt_template="x {{nope}}",
                        temperature=0.2,
                        max_tokens=100,
                        actor="tester",
                    )
                with pytest.raises(BadRequest, match="并发数"):
                    await save_feature_state(
                        session,
                        "visual",
                        model="",
                        system_prompt="ok",
                        user_prompt_template=llm_settings.defaults_for(
                            "visual"
                        ).user_prompt_template,
                        temperature=0.2,
                        max_tokens=100,
                        concurrency=99,
                        actor="tester",
                    )

        asyncio.run(bad_prompt())
    finally:
        _delete_meta_keys(keys)


def test_teardown_llm_debug_options_save_and_run(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import base64

    from infra.llm import LlmResponse, LlmUsage
    from modules.teardown import llm_debug, llm_settings

    keys = [
        llm_settings.feature_meta_key("translate"),
        llm_settings.feature_meta_key("visual"),
    ]
    _delete_meta_keys(keys)
    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    captured: list[Any] = []

    async def fake_complete(request: Any, *, timeout_sec: float = 0.0) -> LlmResponse:
        captured.append(request)
        return LlmResponse(
            text=json.dumps({"translations": ["你好"], "summary": "ok"}, ensure_ascii=False),
            model="upstream-t",
            finish_reason="stop",
            usage=LlmUsage(prompt_tokens=5, completion_tokens=3, total_tokens=8),
            platform_model=request.model,
        )

    monkeypatch.setattr(llm_debug, "llm_complete", fake_complete)
    item_id = "tdtestitem00000000000000000031"
    report_id = "tdtestreport000000000000000031"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())
    try:
        r = client.get(api + "/teardown/llm-debug/options")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert [f["key"] for f in data["features"]] == [
            "translate",
            "visual",
            "macro",
            "compare",
            "insight",
            "insight_agent",
            "script",
            "prompt",
            "assemble",
        ]
        tr = data["features"][0]
        assert tr["customized"] is False and tr["model"] == "" and tr["requiresImage"] is False
        assert tr["defaultMaxTokens"] == 3000 and tr["defaultSystemPrompt"]
        assert "{{lines_json}}" in tr["defaultUserPromptTemplate"]
        assert tr["userPromptTemplate"] == tr["defaultUserPromptTemplate"]
        assert tr["placeholders"] == ["lines_json"]
        assert tr["placeholderDocs"][0]["name"] == "lines_json"
        assert "待翻译" in tr["placeholderDocs"][0]["description"]
        vis = data["features"][1]
        assert "shots_json" not in vis["placeholders"]
        assert "shot_fields" in vis["placeholders"]
        assert vis["requiresImage"] is True
        assert vis["defaultConcurrency"] == 6 and vis["concurrency"] == 6
        assert tr["defaultConcurrency"] == 1 and tr["concurrency"] == 1
        assert any(x["id"] == report_id for x in data["reports"])
        assert len(data["templates"]) >= 1

        bad = client.put(
            api + "/teardown/llm-debug/features/nope",
            json={
                "model": "",
                "systemPrompt": "x",
                "userPromptTemplate": "{{lines_json}}",
                "temperature": 0.2,
                "maxTokens": 100,
            },
        )
        assert bad.status_code == 400
        bad = client.put(
            api + "/teardown/llm-debug/features/visual",
            json={
                "model": "tdtest/text",
                "systemPrompt": "x",
                "userPromptTemplate": llm_settings.defaults_for(
                    "visual"
                ).user_prompt_template,
                "temperature": 0.2,
                "maxTokens": 100,
            },
        )
        assert bad.status_code == 400 and "图片" in bad.text
        bad = client.put(
            api + "/teardown/llm-debug/features/translate",
            json={
                "model": "",
                "systemPrompt": "x",
                "userPromptTemplate": "x {{nope}}",
                "temperature": 0.2,
                "maxTokens": 100,
            },
        )
        assert bad.status_code == 400 and "未知占位符" in bad.text

        saved = client.put(
            api + "/teardown/llm-debug/features/translate",
            json={
                "model": "tdtest/text",
                "systemPrompt": "SYS-SAVED",
                "userPromptTemplate": "SAVED-TPL {{lines_json}}",
                "temperature": 0.5,
                "maxTokens": 1500,
            },
        )
        assert saved.status_code == 200, saved.text
        saved_data = saved.json()["data"]
        assert saved_data["customized"] is True and saved_data["systemPrompt"] == "SYS-SAVED"
        assert saved_data["userPromptTemplate"] == "SAVED-TPL {{lines_json}}"
        assert saved_data["model"] == "tdtest/text" and saved_data["maxTokens"] == 1500
        again = client.get(api + "/teardown/llm-debug/options").json()["data"]["features"][0]
        assert again["customized"] is True and again["systemPrompt"] == "SYS-SAVED"
        assert again["userPromptTemplate"] == "SAVED-TPL {{lines_json}}"

        def run(payload: dict[str, Any]) -> dict[str, Any]:
            resp = client.post(api + "/teardown/llm-debug/run", json=payload)
            assert resp.status_code == 200, resp.text
            return resp.json()["data"]

        base_settings = {
            "model": "tdtest/text",
            "systemPrompt": "SYS-RUN",
            "temperature": 0.7,
            "maxTokens": 777,
        }

        def run_feature(
            feature: str, sample: dict[str, Any], **overrides: Any
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "feature": feature,
                **base_settings,
                "userPromptTemplate": llm_settings.defaults_for(
                    feature
                ).user_prompt_template,
                **sample,
                **overrides,
            }
            return run(payload)

        out = run_feature(
            "translate",
            {"lines": ["hello", "world"]},
            userPromptTemplate="TPL {{lines_json}}",
        )
        assert out["ok"] is True and out["parsed"]["translations"] == ["你好"]
        assert out["systemPrompt"] == "SYS-RUN"
        assert out["userPrompt"] == 'TPL ["hello", "world"]'
        assert out["usage"]["totalTokens"] == 8 and out["model"] == "tdtest/text"
        req = captured[-1]
        assert req.model == "tdtest/text"
        assert req.params == {"temperature": 0.7, "max_tokens": 777}
        assert req.messages[0].role == "system" and req.messages[0].content == "SYS-RUN"

        # 空行被忽略；没有任何行是输入错误 400
        empty = client.post(
            api + "/teardown/llm-debug/run",
            json={
                "feature": "translate",
                **base_settings,
                "userPromptTemplate": llm_settings.defaults_for(
                    "translate"
                ).user_prompt_template,
                "lines": ["  "],
            },
        )
        assert empty.status_code == 400
        # 未知占位符在调用模型前就被拒绝
        unknown = client.post(
            api + "/teardown/llm-debug/run",
            json={
                "feature": "translate",
                **base_settings,
                "userPromptTemplate": "x {{bad_placeholder}}",
                "lines": ["hi"],
            },
        )
        assert unknown.status_code == 400 and "未知占位符" in unknown.text

        brief = {
            "productName": "产品A",
            "sellingPoints": "轻便、防水",
            "durationSec": 12,
            "shotIndices": [1],
        }
        structured = [
            ("macro", {"reportId": report_id}, "逐镜头分析"),
            (
                "compare",
                {"leftReportId": report_id, "rightReportId": report_id},
                "differences",
            ),
            ("insight", {"reportIds": [report_id]}, "patterns"),
            ("script", {"reportId": report_id, "brief": brief}, "sellingPoints"),
            (
                "prompt",
                {
                    "reportId": report_id,
                    "brief": brief,
                    "scriptJson": json.dumps(
                        {
                            "title": "脚本",
                            "summary": "说明",
                            "shots": [
                                {
                                    "index": 1,
                                    "durationSec": 5,
                                    "voiceover": "口播",
                                    "visualPrompt": "画面",
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                },
                "videoPrompt",
            ),
        ]
        for feature, sample, marker in structured:
            out = run_feature(feature, sample)
            assert out["ok"] is True, (feature, out.get("error"))
            assert marker in out["userPrompt"], feature
            assert out["systemPrompt"] == "SYS-RUN", feature

        # 自定义用户指令模板：占位符按样例数据渲染
        out = run_feature(
            "macro",
            {"reportId": report_id},
            userPromptTemplate=(
                "CUSTOM {{shot_count}} 镜 {{duration_sec}}s\n"
                "{{structure_tags}}\n{{shots_json}}"
            ),
        )
        assert out["userPrompt"].startswith("CUSTOM 1 镜 10.00s")
        assert "t-01=场景钩子" in out["userPrompt"]
        assert '"functionTags": ["产品展示"]' in out["userPrompt"]

        image_b64 = base64.b64encode(b"fake-png-bytes").decode()
        out = run_feature(
            "visual",
            {"imageBase64": "data:image/png;base64," + image_b64, "transcript": "台词"},
            model="tdtest/vision",
        )
        assert out["ok"] is True and out["hasImage"] is True
        assert "[图片 image/png" in out["userPrompt"]
        last_req = captured[-1]
        parts = last_req.messages[1].content
        assert any(isinstance(part, LlmImagePart) for part in parts)

        # 解析失败是测试结果：HTTP 200 + ok=false + 原始输出
        async def bad_complete(request: Any, *, timeout_sec: float = 0.0) -> LlmResponse:
            return LlmResponse(
                text="not json",
                model="upstream-t",
                finish_reason="length",
                usage=LlmUsage(1, 2, 3),
                platform_model=request.model,
            )

        monkeypatch.setattr(llm_debug, "llm_complete", bad_complete)
        out = run_feature("translate", {"lines": ["hello"]})
        assert out["ok"] is False and out["rawOutput"] == "not json"
        assert "截断" in out["error"] and out["model"] == "tdtest/text"
    finally:
        _delete_meta_keys(keys)


def test_generate_script_uses_feature_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import llm_settings, script_gen
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        script_gen, "select_models", lambda **kwargs: SimpleNamespace(text="tdtest/text")
    )
    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    script_payload = {
        "title": "脚本",
        "summary": "说明",
        "shots": [{"index": 1, "durationSec": 5, "voiceover": "口播", "visualPrompt": "画面"}],
    }
    prompt_payload = {"videoPrompt": "【总体描述】测试", "referenceSlots": []}
    calls: list[tuple[str, Any, int, float]] = []

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        calls.append((model, messages, max_tokens, temperature))
        return (script_payload if len(calls) == 1 else prompt_payload), 10

    monkeypatch.setattr(script_gen, "_call_json_retry", fake_call)
    states = {
        "script": FeatureState(
            FeatureSettings(
                model="tdtest/text",
                system_prompt="SCRIPT-SYS",
                user_prompt_template="SCRIPT-TPL {{shot_count}};{{duration_sec}}",
                temperature=0.3,
                max_tokens=1111,
            ),
            True,
        ),
        "prompt": FeatureState(
            FeatureSettings(
                model="tdtest/vision",
                system_prompt="PROMPT-SYS",
                user_prompt_template="PROMPT-TPL {{payload_json}}",
                temperature=0.8,
                max_tokens=2222,
            ),
            True,
        ),
    }
    body, model = asyncio.run(
        script_gen.generate_script(
            item_title="参考",
            result=_report_result(),
            product_name="产品",
            points=["轻便"],
            audience="人群",
            extra="",
            duration_sec=5,
            shot_indices=[1],
            llm_settings=states,
        )
    )
    assert model == "tdtest/text"
    assert body["video_prompt"] == (
        "【总体描述】测试\n\n【负面提示词】\n"
        "无字幕、无文字、无贴纸、无UI或水印；不出现平台文字或竞品品牌字样\n"
        "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；"
    )
    assert calls[0][0] == "tdtest/text" and calls[0][2] == 1111 and calls[0][3] == 0.3
    assert calls[0][1][0].content == "SCRIPT-SYS"
    assert calls[0][1][1].content == "SCRIPT-TPL 1;5"
    assert calls[1][0] == "tdtest/vision" and calls[1][2] == 2222 and calls[1][3] == 0.8
    assert calls[1][1][0].content == "PROMPT-SYS"
    assert calls[1][1][1].content.startswith("PROMPT-TPL {")
    assert "referenceTitle" in calls[1][1][1].content


# --------------------------------------------------------------------------- #
# 并行视觉分析 / 检查点续跑
# --------------------------------------------------------------------------- #


def _pipeline_test_tag_groups() -> list[dict[str, Any]]:
    return [
        {
            "id": "g-structure",
            "name": "结构段落名",
            "purpose": "structure",
            "selection_mode": "single",
            "ai_selectable": True,
            "tags": [{"id": "t-01", "name": "场景钩子", "stage": "opening", "active": True}],
        },
        {
            "id": "g-function",
            "name": "功能标签",
            "purpose": "shot",
            "selection_mode": "multi",
            "ai_selectable": True,
            "tags": [{"id": "t-34", "name": "产品展示", "stage": None, "active": True}],
        },
        {
            "id": "g-form",
            "name": "创意形式",
            "purpose": "video",
            "selection_mode": "multi",
            "ai_selectable": True,
            "tags": [{"id": "t-14", "name": "口播", "stage": None, "active": True}],
        },
    ]


def _pipeline_test_spec() -> dict[str, Any]:
    return {
        "name": "测试模板",
        "analysis_guidance": "",
        "structure_instruction": "",
        "shot_fields": [{"key": "visual", "label": "画面", "type": "text", "instruction": "x"}],
        "video_fields": [
            {
                "key": "hook_5s",
                "label": "5秒钩子",
                "type": "text",
                "source": "text",
                "instruction": "x",
            }
        ],
        "video_tag_group_ids": ["g-form"],
        "shot_tag_group_id": "g-function",
    }


def _json_retry_stub(monkeypatch: Any, responses: list[tuple[str, str]]) -> list[Any]:
    """按顺序返回 (text, finish_reason) 的 llm_complete 桩；记录每次请求。"""
    from infra.llm import LlmResponse, LlmUsage

    calls: list[Any] = []

    async def fake_complete(
        request: Any, *, timeout_sec: float = 0.0, deadline: Any = None
    ) -> LlmResponse:
        calls.append(request)
        index = min(len(calls) - 1, len(responses) - 1)
        text, finish = responses[index]
        return LlmResponse(
            text=text,
            model="upstream-t",
            finish_reason=finish,
            usage=LlmUsage(prompt_tokens=5, completion_tokens=3, total_tokens=8),
            platform_model=request.model,
        )

    monkeypatch.setattr(pipeline, "llm_complete", fake_complete)
    return calls


def test_call_json_retry_retries_invalid_json_then_succeeds(monkeypatch: Any) -> None:
    import time

    calls = _json_retry_stub(
        monkeypatch,
        [("not json", "stop"), ('{"ok": true}', "stop")],
    )
    parsed, tokens = asyncio.run(
        pipeline._call_json_retry("p/m", [], max_tokens=100, deadline=time.monotonic() + 30)
    )
    assert parsed == {"ok": True}
    assert tokens == 8
    assert len(calls) == 2
    hint = calls[1].messages[-1]
    assert hint.role == "user"
    assert "不是合法 JSON" in str(hint.content)


def test_call_json_retry_treats_finish_reason_length_as_truncated(monkeypatch: Any) -> None:
    """finish_reason=length 即使 JSON 碰巧能解析，也按截断重试。"""
    import time

    calls = _json_retry_stub(
        monkeypatch,
        [('{"ok": true}', "length"), ('{"ok": true}', "stop")],
    )
    parsed, tokens = asyncio.run(
        pipeline._call_json_retry(
            "p/m",
            [],
            max_tokens=100,
            deadline=time.monotonic() + 30,
            retry_hint="请精简各字段文字。",
        )
    )
    assert parsed == {"ok": True}
    assert tokens == 8
    assert len(calls) == 2
    hint = str(calls[1].messages[-1].content)
    assert "截断" in hint and "请精简各字段文字。" in hint


def test_call_json_retry_caps_at_three_retries(monkeypatch: Any) -> None:
    """一直非法/截断时：首次 + 3 次重试 = 4 次调用后报错。"""
    import time

    assert pipeline.MAX_JSON_RETRIES == 3
    calls = _json_retry_stub(monkeypatch, [("bad json", "length")])
    with pytest.raises(ValueError, match="截断"):
        asyncio.run(
            pipeline._call_json_retry("p/m", [], max_tokens=100, deadline=time.monotonic() + 30)
        )
    assert len(calls) == 4


def test_视觉消息默认带低思考强度且文本消息不带(
    monkeypatch: Any,
) -> None:
    import time

    from infra.llm import LlmImagePart, LlmMessage, LlmTextPart

    calls = _json_retry_stub(monkeypatch, [('{"ok": true}', "stop")])
    image_messages = [
        LlmMessage(
            role="user",
            content=(LlmTextPart(text="看图"), LlmImagePart(data=b"x", media_type="image/jpeg")),
        )
    ]
    asyncio.run(
        pipeline._call_json_retry(
            "p/m", image_messages, max_tokens=4096, deadline=time.monotonic() + 30
        )
    )
    assert calls[0].params["reasoning_effort"] == "low"
    assert calls[0].params["max_tokens"] == 4096

    calls.clear()
    asyncio.run(
        pipeline._call_json_retry(
            "p/m", [LlmMessage("user", "你好")], max_tokens=1000, deadline=time.monotonic() + 30
        )
    )
    assert "reasoning_effort" not in calls[0].params


def test_截断重试时自动放大max_tokens并有上限(monkeypatch: Any) -> None:
    import time

    calls = _json_retry_stub(
        monkeypatch,
        [("bad", "length"), ("bad", "length"), ('{"ok": true}', "stop")],
    )
    parsed, _tokens = asyncio.run(
        pipeline._call_json_retry(
            "p/m", [], max_tokens=100, deadline=time.monotonic() + 30
        )
    )
    assert parsed == {"ok": True}
    assert [c.params["max_tokens"] for c in calls] == [100, 200, 400]

    calls.clear()
    calls_capped = _json_retry_stub(monkeypatch, [("bad", "length")])
    with pytest.raises(ValueError, match="截断"):
        asyncio.run(
            pipeline._call_json_retry(
                "p/m", [], max_tokens=6000, deadline=time.monotonic() + 30
            )
        )
    assert [c.params["max_tokens"] for c in calls_capped] == [6000, 8192, 8192, 8192]


def test_run_pipeline_parallel_and_resume_with_checkpoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    import re

    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    counters = {"probe": 0, "asr": 0}

    def fake_probe(path: Any) -> Any:
        counters["probe"] += 1
        return pipeline.VideoMeta(30.0, 1080, 1920, 30.0, True)

    def fake_transcribe(path: Any, lang: str) -> Any:
        counters["asr"] += 1
        return SimpleNamespace(
            language="zh",
            segments=[
                SimpleNamespace(start=i * 5.0, end=(i + 1) * 5.0, text=f"口播{i + 1}")
                for i in range(6)
            ],
        )

    monkeypatch.setattr(pipeline, "probe_video", fake_probe)
    monkeypatch.setattr(
        pipeline, "detect_boundaries", lambda path, dur: [5.0, 10.0, 15.0, 20.0, 25.0]
    )
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline, "get_transcriber", lambda: SimpleNamespace(transcribe=fake_transcribe)
    )

    state: dict[str, Any] = {"inflight": 0, "max": 0, "calls": [], "macro_fail": False}

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        state["inflight"] += 1
        state["max"] = max(state["max"], state["inflight"])
        try:
            content = messages[1].content
            if isinstance(content, tuple):
                text = content[0].text
                match = re.search(r"第 (\d+) 个镜头", text)
                index = int(match.group(1)) if match else 0
                await asyncio.sleep(0.05)
                state["calls"].append(("visual", index))
                return (
                    {
                        "fields": {"visual": f"画面{index}"},
                        "provenSellingPoints": "卖点",
                        "onScreenText": [],
                        "functionTags": ["t-34"],
                    },
                    7,
                )
            text = str(content)
            if "逐镜头分析" in text:
                if state["macro_fail"]:
                    raise ValueError("模型返回不是合法 JSON（输出被截断，finish_reason=length）")
                state["calls"].append(("macro", 0))
                return (
                    {
                        "structureSegments": [{"startSec": 0, "endSec": 30, "tagId": "t-01"}],
                        "videoFields": {"hook_5s": "钩子"},
                        "videoTags": {"g-form": ["t-14"]},
                    },
                    9,
                )
            raise AssertionError("unexpected prompt: " + text[:60])
        finally:
            state["inflight"] -= 1

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)

    states = {
        "visual": FeatureState(
            FeatureSettings(
                model="tdtest/vision",
                system_prompt="S",
                temperature=0.2,
                max_tokens=100,
                concurrency=3,
            ),
            True,
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100),
            True,
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100),
            True,
        ),
    }
    checkpoints: list[dict[str, Any]] = []
    stored_keys: dict[int, bytes] = {}

    async def save_checkpoint(data: dict[str, Any]) -> None:
        checkpoints.append(data)

    async def save_keyframe(index: int, data: bytes) -> str:
        stored_keys[index] = data
        return f"teardown/frames/rep/shot-{index}.jpg"

    progress: list[tuple[Any, ...]] = []

    async def on_progress(*args: Any) -> None:
        progress.append(args)

    kwargs = {
        "template_spec": _pipeline_test_spec(),
        "tag_groups": _pipeline_test_tag_groups(),
        "llm_settings": states,
    }

    async def run(resume: Any = None, collect: Any = False) -> Any:
        return await pipeline.run_pipeline(
            video,
            progress=on_progress,
            resume=resume,
            checkpoint=save_checkpoint if collect else None,
            store_keyframe=save_keyframe,
            **kwargs,
        )

    outcome = asyncio.run(run(collect=True))
    assert state["max"] == 3  # 6 个镜头、并发 3：不会超过 3 个同时调用
    shots = outcome.result["shots"]
    assert [s["index"] for s in shots] == [1, 2, 3, 4, 5, 6]
    assert [s["fields"]["visual"] for s in shots] == [f"画面{i}" for i in range(1, 7)]
    assert all(s["transcript_zh"] == f"口播{s['index']}" for s in shots)
    assert shots[2]["keyframe_key"] == "teardown/frames/rep/shot-3.jpg"
    assert set(stored_keys) == {1, 2, 3, 4, 5, 6}
    assert outcome.usage == 6 * 7 + 9
    last_cp = checkpoints[-1]
    assert len(last_cp["shots"]) == 6 and last_cp["asr_done"] is True
    assert last_cp["translated"] is True
    assert last_cp["usage"] == 6 * 7

    # 模拟「整条综合失败后继续拆解」：已完成 4 个镜头，只补最后 2 个 + 整条综合
    state["calls"].clear()
    state["max"] = 0
    counters["probe"] = 0
    counters["asr"] = 0
    resume_state = dict(last_cp)
    resume_state["shots"] = last_cp["shots"][:4]
    resume_state["usage"] = 4 * 7
    outcome2 = asyncio.run(run(resume=resume_state))
    assert counters == {"probe": 0, "asr": 0}  # 探视频 / 转写都没有重跑
    visual_indexes = sorted(i for kind, i in state["calls"] if kind == "visual")
    assert visual_indexes == [5, 6]
    assert [s["index"] for s in outcome2.result["shots"]] == [1, 2, 3, 4, 5, 6]
    assert outcome2.usage == 4 * 7 + 2 * 7 + 9

    # 整条综合解析失败：错误带阶段，且检查点里已保留全部 6 个镜头的结果
    state["macro_fail"] = True
    state["calls"].clear()
    checkpoints.clear()
    with pytest.raises(pipeline.PipelineError, match="整条综合失败"):
        asyncio.run(
            pipeline.run_pipeline(
                video,
                progress=on_progress,
                checkpoint=save_checkpoint,
                store_keyframe=save_keyframe,
                **kwargs,
            )
        )
    assert len(checkpoints[-1]["shots"]) == 6


def test_resume_refills_local_word_timing_when_checkpoint_has_no_words(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """续跑时检查点里没有词级时间（主 ASR 只给分段）→ 重新补本地 whisper 词级时间。"""
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    counters = {"transcribe": 0, "timing": 0}

    def fake_transcribe(path: Any, lang: str) -> Any:
        counters["transcribe"] += 1
        return SimpleNamespace(
            language="zh",
            provider="minimax",
            upstream_model="asr-1.0",
            model_version="http-test",
            degraded=False,
            segments=[
                SimpleNamespace(start=0.0, end=5.0, text="今天给你们看一个好物"),
                SimpleNamespace(start=5.0, end=10.0, text="价格真的很划算"),
            ],
        )

    async def fake_timing(
        path: Any, lang: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        counters["timing"] += 1
        return (
            [
                {"start_sec": 0.0, "end_sec": 1.0, "text": "今天"},
                {"start_sec": 1.0, "end_sec": 5.0, "text": "给你们看一个好物"},
                {"start_sec": 5.0, "end_sec": 6.0, "text": "价格"},
                {"start_sec": 6.0, "end_sec": 10.0, "text": "真的很划算"},
            ],
            [],
        )

    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(10.0, 1080, 1920, 30.0, True)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [5.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline, "get_transcriber", lambda: SimpleNamespace(transcribe=fake_transcribe)
    )
    monkeypatch.setattr(pipeline, "_local_word_timing", fake_timing)

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            return (
                {
                    "fields": {"visual": "画面"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": [],
                },
                1,
            )
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 10, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {},
            },
            1,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    checkpoints: list[dict[str, Any]] = []

    async def save_checkpoint(data: dict[str, Any]) -> None:
        checkpoints.append(data)

    kwargs: dict[str, Any] = {
        "template_spec": _pipeline_test_spec(),
        "tag_groups": _pipeline_test_tag_groups(),
        "llm_settings": states,
    }
    first = asyncio.run(pipeline.run_pipeline(video, checkpoint=save_checkpoint, **kwargs))
    assert first.evidence["asr"]["timingLevel"] == "word"
    assert first.evidence["asr"]["wordsSource"] == "local_whisper"
    saved = dict(checkpoints[-1])
    assert saved["words"] == [] and saved["asr_done"] is True

    # 模拟进程重启后继续拆解：主转写不重跑，但必须重新补本地 whisper 词级时间
    counters["transcribe"] = 0
    counters["timing"] = 0
    second = asyncio.run(pipeline.run_pipeline(video, resume=saved, **kwargs))
    assert counters["transcribe"] == 0
    assert counters["timing"] == 1
    assert second.evidence["asr"]["timingLevel"] == "word"
    assert second.evidence["asr"]["wordsSource"] == "local_whisper"
    assert second.evidence["asr"]["wordCount"] == 4


def test_中文口播ASR未返回语种时不调用LLM翻译(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    calls: list[str] = []
    spoken = "都几千块了？我在淘宝买的时候还更便宜。"

    def fake_probe(path: Any) -> Any:
        return pipeline.VideoMeta(10.0, 1080, 1920, 30.0, True)

    def fake_transcribe(path: Any, lang: str) -> Any:
        return SimpleNamespace(
            language="",
            provider="minimax",
            upstream_model="asr-1.0",
            model_version="http-test",
            degraded=False,
            segments=[SimpleNamespace(start=0.0, end=5.0, text=spoken)],
        )

    monkeypatch.setattr(pipeline, "probe_video", fake_probe)
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [5.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline, "get_transcriber", lambda: SimpleNamespace(transcribe=fake_transcribe)
    )

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        system = str(messages[0].content)
        if system == "TR":
            calls.append("translate")
            raise AssertionError("中文口播不应该调用翻译")
        if system == "MA":
            calls.append("macro")
            return {
                "structureSegments": [{"startSec": 0, "endSec": 10, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {"g-form": ["t-14"]},
            }, 7
        calls.append("visual")
        return {
            "fields": {"visual": "画面"},
            "provenSellingPoints": "",
            "onScreenText": [],
            "functionTags": [],
        }, 5

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=_pipeline_test_spec(),
            tag_groups=_pipeline_test_tag_groups(),
            llm_settings=states,
        )
    )
    assert "translate" not in calls
    assert calls == ["visual", "visual", "macro"]
    assert outcome.result["transcript_language"] == "zh"
    assert outcome.result["translated"] is True
    seg = outcome.result["transcript_segments"][0]
    assert seg["original"] == spoken
    assert seg["zh"] == spoken
    assert outcome.result["asr"]["provider"] == "minimax"


def test_report_resume_api_and_worker_checkpoint(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from db.app_meta import get_json, set_json
    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module

    item_id = "tdtestitem00000000000000000041"
    failed_id = "tdtestreport000000000000000041"
    stub_failed_id = "tdtestreport000000000000000042"
    ok_id = "tdtestreport000000000000000043"
    _add_item(item_id)
    _add_report(failed_id, item_id, status="failed", result=None)
    _add_report(stub_failed_id, item_id, status="failed", result=None)
    _add_report(ok_id, item_id, status="succeeded", result=_report_result())
    keys = [
        worker_module._checkpoint_key(failed_id),
        worker_module._checkpoint_key(stub_failed_id),
    ]
    _delete_meta_keys(keys)

    async def seed() -> None:
        await get_storage().put(f"teardown/uploads/{item_id}.mp4", b"video", "video/mp4")
        async with get_session_factory()() as session:
            await set_json(
                session,
                worker_module._checkpoint_key(stub_failed_id),
                {"version": 1, "shots": [{"index": 1, "marker": "cp"}], "usage": 3},
                detail="test",
            )
            await session.commit()

    asyncio.run(seed())

    seen: list[Any] = []

    async def fake_pipeline(
        video_path: Any,
        *,
        template_spec: Any,
        tag_groups: Any,
        progress: Any,
        coverage_id: Any,
        llm_settings: Any,
        resume: Any = None,
        checkpoint: Any = None,
        store_keyframe: Any = None,
        ownership: Any = "",
    ) -> Any:
        seen.append({"resume": resume, "llm_settings": llm_settings, "ownership": ownership})
        if checkpoint is not None:
            await checkpoint({"version": 1, "shots": [{"index": 1}], "usage": 5})
        key = ""
        if store_keyframe is not None:
            key = await store_keyframe(1, b"jpeg-data")
        result = _report_result()
        result["shots"][0]["fields"] = {"visual": "x"}
        if key:
            result["shots"][0]["keyframe_key"] = key
        return SimpleNamespace(
            result=result,
            models="视觉：v · 文本：t",
            usage=5,
            keyframes={},
        )

    monkeypatch.setattr(worker_module, "run_pipeline", fake_pipeline)
    try:
        r = client.post(api + f"/teardown/reports/{failed_id}/resume")
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == "queued"
        # 排队/进行中的报告不能再续跑
        assert client.post(api + f"/teardown/reports/{failed_id}/resume").status_code == 409
        # 已完成的报告不能续跑（要重跑请重新拆解）
        assert client.post(api + f"/teardown/reports/{ok_id}/resume").status_code == 400
        assert client.post(api + "/teardown/reports/nope/resume").status_code == 404

        asyncio.run(
            worker_module.analyze_report(
                Job(name="teardown.analyze", payload={"reportId": failed_id})
            )
        )
        assert seen[-1]["resume"] is None
        got = client.get(api + f"/teardown/reports/{failed_id}")
        assert got.status_code == 200, got.text
        done = got.json()["data"]
        assert done["status"] == "succeeded", done

        async def read_checkpoint() -> Any:
            async with get_session_factory()() as session:
                return await get_json(session, worker_module._checkpoint_key(failed_id))

        cp = asyncio.run(read_checkpoint())
        assert cp is None, "成功后的检查点应与报告状态一起清理"

        async def key_exists() -> bool:
            return await get_storage().exists(f"teardown/frames/{failed_id}/shot-1.jpg")

        assert asyncio.run(key_exists())

        # 有检查点的失败报告：续跑时把检查点交给 pipeline
        r = client.post(api + f"/teardown/reports/{stub_failed_id}/resume")
        assert r.status_code == 200 and r.json()["data"]["status"] == "queued"
        asyncio.run(
            worker_module.analyze_report(
                Job(name="teardown.analyze", payload={"reportId": stub_failed_id})
            )
        )
        assert seen[-1]["resume"] == {
            "version": 1,
            "shots": [{"index": 1, "marker": "cp"}],
            "usage": 3,
        }
        final = client.get(api + f"/teardown/reports/{stub_failed_id}").json()["data"]
        assert final["status"] == "succeeded"
    finally:
        _delete_meta_keys(keys)

def test_cancelled_jobs_mark_rows_failed(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """handler 被队列超时/停机取消（CancelledError）时也要把 running 行落 failed。"""
    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module
    from modules.teardown.models import TeardownComparison, TeardownScript

    item_id = "tdtestitem00000000000000000051"
    report_id = "tdtestreport000000000000000051"
    ok_report_id = "tdtestreport000000000000000053"
    other_item = "tdtestitem00000000000000000052"
    other_report = "tdtestreport000000000000000052"
    script_id = "tdtestscript000000000000000051"
    comparison_id = "tdtestcmp00000000000000000051"
    _add_item(item_id)
    _add_item(other_item)
    _add_report(report_id, item_id, status="queued", result=None)
    _add_report(ok_report_id, item_id, status="succeeded", result=_report_result())
    _add_report(other_report, other_item, status="succeeded", result=_report_result())

    async def seed_rows() -> None:
        await get_storage().put(f"teardown/uploads/{item_id}.mp4", b"video", "video/mp4")
        async with get_session_factory()() as session:
            session.add(
                TeardownScript(
                    id=script_id,
                    report_id=ok_report_id,
                    item_id=item_id,
                    brief={
                        "selling_points": "卖点一",
                        "shot_indices": [1],
                        "duration_sec": 10,
                    },
                    script={},
                    model="",
                    status="queued",
                    error_message="",
                )
            )
            session.add(
                TeardownComparison(
                    id=comparison_id,
                    left_report_id=ok_report_id,
                    right_report_id=other_report,
                    status="running",
                    conclusion=None,
                    model="",
                )
            )
            await session.commit()

    asyncio.run(seed_rows())

    async def cancelled(*args: Any, **kwargs: Any) -> Any:
        raise asyncio.CancelledError()

    monkeypatch.setattr(worker_module, "run_pipeline", cancelled)
    monkeypatch.setattr(worker_module, "generate_script", cancelled)
    monkeypatch.setattr(worker_module, "generate_conclusion", cancelled)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            worker_module.analyze_report(
                Job(name="teardown.analyze", payload={"reportId": report_id})
            )
        )
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            worker_module.generate_script_draft(
                Job(name="teardown.script", payload={"scriptId": script_id})
            )
        )
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            worker_module.compare_reports(
                Job(name="teardown.compare", payload={"comparisonId": comparison_id})
            )
        )

    async def statuses() -> tuple[str, str, str]:
        async with get_session_factory()() as session:
            rep = await session.get(TeardownReport, report_id)
            scr = await session.get(TeardownScript, script_id)
            cmp = await session.get(TeardownComparison, comparison_id)
            assert rep is not None and scr is not None and cmp is not None
            return rep.status, scr.status, cmp.status

    assert asyncio.run(statuses()) == ("failed", "failed", "failed")
    got = client.get(api + f"/teardown/reports/{report_id}").json()["data"]
    assert got["status"] == "failed"
    assert got["errorMessage"] == "拆解任务被中断，可点击继续拆解"


def test_delete_item_cleans_associations_and_gc_orphans(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """删除创意：脚本/对比/检查点一并清理；对象删除失败登记后由周期 GC 回收。"""
    from db.app_meta import get_json, set_json
    from infra import get_storage
    from modules.teardown import maintenance
    from modules.teardown import service as service_module
    from modules.teardown import worker as worker_module
    from modules.teardown.models import TeardownComparison, TeardownScript

    item_id = "tdtestitem00000000000000000053"
    report_id = "tdtestreport000000000000000054"
    script_id = "tdtestscript000000000000000053"
    comparison_id = "tdtestcmp00000000000000000053"
    upload_key = f"teardown/uploads/{item_id}.mp4"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_report_result())

    async def seed_rows() -> None:
        await get_storage().put(upload_key, b"video", "video/mp4")
        async with get_session_factory()() as session:
            session.add(
                TeardownScript(
                    id=script_id,
                    report_id=report_id,
                    item_id=item_id,
                    brief={},
                    script={},
                    model="",
                    status="succeeded",
                    error_message="",
                )
            )
            session.add(
                TeardownComparison(
                    id=comparison_id,
                    left_report_id=report_id,
                    right_report_id=report_id,
                    status="succeeded",
                    conclusion=None,
                    model="",
                )
            )
            await set_json(
                session,
                worker_module._checkpoint_key(report_id),
                {"version": 1, "shots": []},
                detail="test",
            )
            await session.commit()

    asyncio.run(seed_rows())
    real_storage = get_storage()

    class FailingDelete:
        async def delete(self, key: str) -> None:
            raise RuntimeError("storage down")

        def __getattr__(self, name: str) -> Any:
            return getattr(real_storage, name)

    with monkeypatch.context() as m:
        m.setattr(service_module, "get_storage", lambda: FailingDelete())
        r = client.delete(api + f"/teardown/creative/items/{item_id}")
    assert r.status_code == 200, r.text

    async def state() -> Any:
        async with get_session_factory()() as session:
            assert await session.get(TeardownItem, item_id) is None
            assert await session.get(TeardownReport, report_id) is None
            assert await session.get(TeardownScript, script_id) is None
            assert await session.get(TeardownComparison, comparison_id) is None
            assert await get_json(session, worker_module._checkpoint_key(report_id)) is None
            return await get_json(session, maintenance.ORPHAN_OBJECTS_KEY)

    pending = asyncio.run(state())
    assert isinstance(pending, list) and upload_key in pending

    # 周期 GC 重试删除：对象真正消失、待删列表清空
    asyncio.run(maintenance.reclaim_orphan_objects())

    async def after_gc() -> Any:
        async with get_session_factory()() as session:
            return await get_json(session, maintenance.ORPHAN_OBJECTS_KEY)

    assert asyncio.run(after_gc()) == []
    assert asyncio.run(get_storage().exists(upload_key)) is False


def test_delete_item_fails_queued_batch_item_and_updates_batch(
    client: TestClient, api: str
) -> None:
    """删除带排队中拆解报告的素材：批次条目不能永远停在 queued（审查 P2-8）。"""
    from sqlalchemy import select

    from modules.teardown.models import TeardownBatch, TeardownBatchEvent, TeardownBatchItem

    item_id = "tdtestitem00000000000000000081"
    report_id = "tdtestreport000000000000000081"
    batch_id = "tdtestbatch0000000000000000081"
    batch_item_id = "tdtestbaitem000000000000000081"
    _add_item(item_id)
    _add_report(report_id, item_id, status="queued")

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownBatch(
                    id=batch_id,
                    name="排队批次",
                    source="excel",
                    status="running",
                    created_by="tester",
                )
            )
            session.add(
                TeardownBatchItem(
                    id=batch_item_id,
                    batch_id=batch_id,
                    video_id="video-queued",
                    state="queued",
                    item_id=item_id,
                    report_id=report_id,
                    attempts=1,
                    total_attempts=1,
                )
            )
            await session.commit()

    asyncio.run(seed())
    try:
        deleted = client.delete(api + f"/teardown/creative/items/{item_id}")
        assert deleted.status_code == 200, deleted.text

        async def state() -> tuple[Any, Any, Any, list[str]]:
            async with get_session_factory()() as session:
                batch = await session.get(TeardownBatch, batch_id)
                batch_item = await session.get(TeardownBatchItem, batch_item_id)
                events = list(
                    await session.scalars(
                        select(TeardownBatchEvent).where(
                            TeardownBatchEvent.batch_id == batch_id
                        )
                    )
                )
                assert batch is not None and batch_item is not None
                return (
                    batch.status,
                    batch_item.state,
                    batch_item.error,
                    [event.event for event in events],
                )

        batch_status, item_state, item_error, events = asyncio.run(state())
        assert item_state == "failed", "排队中的批次条目不能继续停在 queued"
        assert "删除" in item_error
        assert batch_status == "partial_failed"
        assert "item_failed" in events
    finally:

        async def cleanup() -> None:
            async with get_session_factory()() as session:
                await session.execute(
                    delete(TeardownBatchEvent).where(TeardownBatchEvent.batch_id == batch_id)
                )
                await session.execute(
                    delete(TeardownBatchItem).where(TeardownBatchItem.batch_id == batch_id)
                )
                await session.execute(delete(TeardownBatch).where(TeardownBatch.id == batch_id))
                await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
                await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
                await session.commit()

        asyncio.run(cleanup())


def test_extract_shot_strip_builds_three_frame_jpeg(tmp_path: Any) -> None:
    """真实 ffmpeg 生成竖屏 MP4，三帧拼图应为 3×320px 宽（960px）的 JPEG。"""
    import subprocess

    import imageio_ffmpeg
    from PIL import Image

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    video = tmp_path / "strip-src.mp4"
    generated = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=360x640:rate=10",
            "-t",
            "3",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(video),
        ],
        capture_output=True,
        timeout=120,
    )
    assert generated.returncode == 0 and video.is_file(), generated.stderr
    target = tmp_path / "strip.jpg"
    data = pipeline.extract_shot_strip(video, 0.0, 3.0, target)
    assert data and target.is_file()
    with Image.open(target) as image:
        assert image.width == 3 * pipeline.STRIP_FRAME_WIDTH  # 每帧 320px 宽 × 3 横向拼接
        assert 480 <= image.height <= 660


def test_builtin_template_v5_has_lighting_and_wardrobe_fields_and_upgrades(
    client: TestClient, api: str
) -> None:
    """内置模板 v5 补光线与服装逐镜字段；旧 revision 的库内行会被 ensure_builtin 升级。"""
    from modules.teardown import builtin as builtin_module
    from modules.teardown.models import TeardownTemplate
    from modules.teardown.seed import ensure_builtin

    keys = [f["key"] for f in builtin_module.builtin_template_spec()["shot_fields"]]
    assert keys == [
        "visual",
        "shot_size",
        "camera_move",
        "action",
        "props",
        "scene",
        "lighting",
        "character",
        "wardrobe",
    ]
    assert builtin_module.TEMPLATES[0]["revision"] == 5

    async def downgrade_then_upgrade() -> Any:
        async with get_session_factory()() as session:
            row = await session.get(TeardownTemplate, "builtin")
            assert row is not None
            row.revision = 1
            row.spec = {"shot_fields": [{"key": "visual", "label": "画面"}]}
            await session.commit()
        async with get_session_factory()() as session:
            await ensure_builtin(session)
            await session.commit()
        async with get_session_factory()() as session:
            row = await session.get(TeardownTemplate, "builtin")
            assert row is not None
            return row.revision, [
                f["key"] for f in (row.spec or {}).get("shot_fields", [])
            ]

    revision, upgraded_keys = asyncio.run(downgrade_then_upgrade())
    assert revision == 5
    assert "camera_move" in upgraded_keys and "action" in upgraded_keys
    assert "lighting" in upgraded_keys and "wardrobe" in upgraded_keys

    listed = client.get(api + "/teardown/templates")
    assert listed.status_code == 200, listed.text
    builtin = next(t for t in listed.json()["data"] if t["id"] == "builtin")
    assert builtin["revision"] == 5
    assert "景别" in [f["label"] for f in builtin["spec"]["shotFields"]]
    video_keys = [f["key"] for f in builtin["spec"]["videoFields"]]
    for key in (
        "content_direction",
        "product_info",
        "core_selling_points",
        "pain_points",
        "trust_evidence",
    ):
        assert key in video_keys


def test_run_pipeline_uses_real_strip_and_strip_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """不 monkeypatch 抽帧：真实 ffmpeg 产出三帧拼图，视觉消息 frame_mode=strip。"""
    import subprocess

    import imageio_ffmpeg

    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    video = tmp_path / "pipeline-strip.mp4"
    generated = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=360x640:rate=10",
            "-t",
            "3",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(video),
        ],
        capture_output=True,
        timeout=120,
    )
    assert generated.returncode == 0 and video.is_file(), generated.stderr

    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_test_values()),
    )
    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(2.0, 360, 640, 10.0, False)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [1.0])

    modes: list[Any] = []
    original_messages = pipeline._visual_messages

    def capture_messages(*args: Any, **kwargs: Any) -> Any:
        modes.append(kwargs.get("frame_mode"))
        return original_messages(*args, **kwargs)

    monkeypatch.setattr(pipeline, "_visual_messages", capture_messages)

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            text = content[0].text
            assert "3 帧横向拼图" in text
            return (
                {
                    "fields": {
                        "visual": "画面",
                        "shot_size": "中景",
                        "camera_move": "推",
                        "action": "展示",
                        "props": "",
                    },
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": [],
                },
                5,
            )
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 2, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {"g-form": ["t-14"]},
            },
            7,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    spec = _pipeline_test_spec()
    spec["shot_fields"] = [
        {"key": "visual", "label": "画面", "type": "text", "instruction": "x"},
        {"key": "shot_size", "label": "景别", "type": "text", "instruction": "x"},
        {"key": "camera_move", "label": "运镜", "type": "text", "instruction": "x"},
        {"key": "action", "label": "动作", "type": "text", "instruction": "x"},
        {"key": "props", "label": "道具", "type": "text", "instruction": "x"},
    ]
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=spec,
            tag_groups=_pipeline_test_tag_groups(),
            llm_settings=states,
        )
    )
    assert modes and all(mode == "strip" for mode in modes)
    shots = outcome.result["shots"]
    assert len(shots) == 2
    assert shots[0]["fields"]["shot_size"] == "中景"
    assert shots[0]["fields"]["camera_move"] == "推"
    assert shots[0]["fields"]["action"] == "展示"


def test_run_pipeline_vision_failure_isolation_and_resume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """单镜头失败降级占位 + warning；全失败判失败；续跑只重跑 vision_failed 镜头。"""
    import re

    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_test_values()),
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    state: dict[str, Any] = {"fail": {2}, "calls": []}

    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(15.0, 1080, 1920, 30.0, True)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [5.0, 10.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)
    monkeypatch.setattr(
        pipeline,
        "get_transcriber",
        lambda: SimpleNamespace(
            transcribe=lambda path, lang: SimpleNamespace(language="zh", segments=[])
        ),
    )

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            text = content[0].text
            match = re.search(r"第 (\d+) 个镜头", text)
            index = int(match.group(1)) if match else 0
            state["calls"].append(("visual", index))
            if index in state["fail"]:
                raise ValueError("视觉模型不可用")
            return (
                {
                    "fields": {"visual": f"画面{index}"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": ["t-34"],
                },
                5,
            )
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 15, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {"g-form": ["t-14"]},
            },
            3,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    checkpoints: list[dict[str, Any]] = []

    async def save_checkpoint(data: dict[str, Any]) -> None:
        checkpoints.append(data)

    kwargs: dict[str, Any] = {
        "template_spec": _pipeline_test_spec(),
        "tag_groups": _pipeline_test_tag_groups(),
        "llm_settings": states,
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(video, checkpoint=save_checkpoint, **kwargs)
    )
    shots = outcome.result["shots"]
    assert [s["index"] for s in shots] == [1, 2, 3]
    assert shots[1].get("vision_failed") is True
    assert shots[1]["fields"] == {"visual": ""}
    assert shots[1]["function_tags"] == []
    assert shots[0]["fields"]["visual"] == "画面1"
    assert shots[2]["fields"]["visual"] == "画面3"
    assert any("第 2 个镜头视觉分析失败，字段为空" in w for w in outcome.result["warnings"])

    # 续跑：检查点里的 vision_failed 占位不算已完成，只重跑第 2 个镜头
    state["fail"] = set()
    state["calls"].clear()
    outcome2 = asyncio.run(
        pipeline.run_pipeline(video, resume=dict(checkpoints[-1]), **kwargs)
    )
    visual_calls = sorted(i for kind, i in state["calls"] if kind == "visual")
    assert visual_calls == [2]
    assert all(not s.get("vision_failed") for s in outcome2.result["shots"])
    assert outcome2.result["shots"][1]["fields"]["visual"] == "画面2"
    assert not any("视觉分析失败，字段为空" in w for w in outcome2.result["warnings"])

    # 全部失败：整份报告仍判失败
    state["fail"] = {1, 2, 3}
    state["calls"].clear()
    with pytest.raises(pipeline.PipelineError, match="逐镜头视觉分析失败过多"):
        asyncio.run(pipeline.run_pipeline(video, **kwargs))


def test_run_pipeline_tag_warnings_and_caps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """词表外标签记 warning；视觉标签 ≤3，整条多选组 ≤3（创意形式 ≤2）。"""
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_test_values()),
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(10.0, 1080, 1920, 30.0, False)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [5.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )

    groups = _pipeline_test_tag_groups()
    for group in groups:
        if group["id"] == "g-function":
            group["tags"] = [
                {"id": f"t-{i}", "name": f"功能{i}", "stage": None, "active": True}
                for i in range(34, 38)
            ]
        if group["id"] == "g-form":
            group["tags"] = [
                {"id": "t-14", "name": "口播", "stage": None, "active": True},
                {"id": "t-15", "name": "剧情", "stage": None, "active": True},
                {"id": "t-16", "name": "实测对比", "stage": None, "active": True},
            ]

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            return (
                {
                    "fields": {"visual": "画面"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": ["t-34", "t-35", "t-36", "t-37", "bad-tag"],
                },
                5,
            )
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 10, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {
                    "g-form": ["t-14", "t-15", "t-16", "bad-form"],
                    "g-unknown": ["x"],
                },
            },
            3,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=_pipeline_test_spec(),
            tag_groups=groups,
            llm_settings=states,
        )
    )
    shots = outcome.result["shots"]
    assert [t["tag_id"] for t in shots[0]["function_tags"]] == ["t-34", "t-35", "t-36"]
    warnings = outcome.result["warnings"]
    assert "功能标签「bad-tag」不在词表里，未采用" in warnings
    assert "功能标签超过 3 个，只保留前 3 个" in warnings
    assert "整条标签「bad-form」不在组「创意形式」词表里，未采用" in warnings
    assert "整条标签组「g-unknown」不在模板里，未采用" in warnings
    assert "组「创意形式」最多选 2 个，只保留前 2 个" in warnings
    form_group = next(g for g in outcome.result["video_tags"] if g["group_id"] == "g-form")
    assert [t["tag_id"] for t in form_group["tags"]] == ["t-14", "t-15"]


def test_run_pipeline_prompt_evidence_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """默认模板渲染 ASR 状态/语种/归属；ASR 失败不猜、竞品不写成我方。"""
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    llm_settings.validate_user_prompt_template(
        "visual", "{{transcript_status}} {{transcript_language}} {{ownership}}"
    )
    llm_settings.validate_user_prompt_template(
        "macro", "{{transcript_status}} {{transcript_language}} {{ownership}}"
    )
    monkeypatch.setattr(
        llm_settings,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: _llm_test_values()),
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    monkeypatch.setattr(
        pipeline, "probe_video", lambda path: pipeline.VideoMeta(10.0, 1080, 1920, 30.0, True)
    )
    monkeypatch.setattr(pipeline, "detect_boundaries", lambda path, dur: [5.0])
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, start, end, target, **kwargs: b"strip"
    )
    monkeypatch.setattr(pipeline, "extract_audio", lambda v, a, timeout=0.0: None)

    class BrokenTranscriber:
        def transcribe(self, path: str, lang: str) -> Any:
            raise RuntimeError("asr down")

    monkeypatch.setattr(pipeline, "get_transcriber", lambda: BrokenTranscriber())

    prompts: list[str] = []

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        content = messages[1].content
        if isinstance(content, tuple):
            prompts.append(content[0].text)
            return (
                {
                    "fields": {"visual": "画面"},
                    "provenSellingPoints": "",
                    "onScreenText": [],
                    "functionTags": [],
                },
                5,
            )
        prompts.append(str(content))
        return (
            {
                "structureSegments": [{"startSec": 0, "endSec": 10, "tagId": "t-01"}],
                "videoFields": {"hook_5s": "钩子"},
                "videoTags": {},
            },
            3,
        )

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "translate": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="TR", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    outcome = asyncio.run(
        pipeline.run_pipeline(
            video,
            template_spec=_pipeline_test_spec(),
            tag_groups=_pipeline_test_tag_groups(),
            llm_settings=states,
            ownership="competitor",
        )
    )
    visual_text = next(t for t in prompts if "这是视频的第 1 个镜头" in t)
    assert "语音状态：failed" in visual_text
    assert "内容归属：competitor" in visual_text
    assert "不要把翻译稿当原文" in visual_text
    assert "不要把它说成我方的" in visual_text
    macro_text = next(t for t in prompts if "逐镜头分析（JSON）" in t)
    assert "语音状态：failed" in macro_text
    assert "内容归属：competitor" in macro_text
    assert "不要把翻译稿当原文" in macro_text
    assert any("口播转写失败：asr down" in w for w in outcome.result["warnings"])


def test_report_transcript_speaker_revision_and_restore(client: TestClient, api: str) -> None:
    """逐句说话人可人工修改：记原值，空/不存在/未变化校验，恢复后回到 AI 标签。"""
    item_id = "tdtestitem00000000000000000198"
    report_id = "tdtestreport000000000000000198"
    _add_item(item_id)
    result = _report_result()
    shot = result["shots"][0]
    shot["transcript_lines"] = [
        {
            "start_sec": 0.0,
            "end_sec": 1.5,
            "original": "你好",
            "zh": "你好",
            "speaker": "S1",
            "voice": "女声",
            "speaker_label": "S1·女声",
        },
        {
            "start_sec": 1.6,
            "end_sec": 3.0,
            "original": "再见",
            "zh": "再见",
            "speaker": "S2",
            "voice": "女声",
            "speaker_label": "S2·女声",
        },
    ]
    _add_report(report_id, item_id, status="succeeded", result=result)
    try:
        base = api + f"/teardown/reports/{report_id}"
        r = client.put(
            base + "/revision",
            json={
                "shots": [
                    {
                        "shotIndex": 1,
                        "transcriptSpeakers": [{"lineIndex": 1, "speaker": " 女声B "}],
                    }
                ]
            },
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        lines = data["shots"][0]["transcriptLines"]
        assert lines[1]["speakerLabel"] == "女声B"
        assert lines[1]["voice"] == "女声" and lines[1]["speaker"] == "S2"
        assert lines[0]["speakerLabel"] == "S1·女声"
        assert data["manualEdits"]["shots"] == [
            {
                "index": 1,
                "fields": [],
                "provenSellingPoints": False,
                "onScreenText": False,
                "segmentIndex": False,
                "transcriptSpeakers": [1],
            }
        ]
        originals = client.get(base + "/originals").json()["data"]
        assert originals["shots"]["1"]["transcriptSpeakers"] == {"1": "S2·女声"}

        # 空说话人 / 行下标越界 / 与当前一致
        empty = client.put(
            base + "/revision",
            json={
                "shots": [
                    {"shotIndex": 1, "transcriptSpeakers": [{"lineIndex": 0, "speaker": " "}]}
                ]
            },
        )
        assert empty.status_code == 400 and "说话人不能为空" in empty.text
        bad_line = client.put(
            base + "/revision",
            json={
                "shots": [
                    {"shotIndex": 1, "transcriptSpeakers": [{"lineIndex": 9, "speaker": "女声A"}]}
                ]
            },
        )
        assert bad_line.status_code == 400 and "台词行不存在" in bad_line.text
        same = client.put(
            base + "/revision",
            json={
                "shots": [
                    {"shotIndex": 1, "transcriptSpeakers": [{"lineIndex": 1, "speaker": "女声B"}]}
                ]
            },
        )
        assert same.status_code == 400

        # 第二次改同句不覆盖原值
        r = client.put(
            base + "/revision",
            json={
                "shots": [
                    {"shotIndex": 1, "transcriptSpeakers": [{"lineIndex": 0, "speaker": "婆婆"}]}
                ]
            },
        )
        assert r.status_code == 200, r.text
        r = client.put(
            base + "/revision",
            json={
                "shots": [
                    {"shotIndex": 1, "transcriptSpeakers": [{"lineIndex": 1, "speaker": "女声A"}]}
                ]
            },
        )
        assert r.status_code == 200, r.text
        originals = client.get(base + "/originals").json()["data"]
        assert originals["shots"]["1"]["transcriptSpeakers"] == {"0": "S1·女声", "1": "S2·女声"}
        assert r.json()["data"]["result"]["manualEdits"]["shots"][0]["transcriptSpeakers"] == [0, 1]

        # 恢复第 2 句说话人：原值行删除、人工修订标记保留第 1 句
        restored = client.post(
            base + "/restore",
            json={"shots": [{"shotIndex": 1, "transcriptSpeakers": [1]}]},
        )
        assert restored.status_code == 200, restored.text
        data = restored.json()["data"]["result"]
        lines = data["shots"][0]["transcriptLines"]
        assert lines[1]["speakerLabel"] == "S2·女声"
        assert lines[0]["speakerLabel"] == "婆婆"
        assert data["manualEdits"]["shots"][0]["transcriptSpeakers"] == [0]
        assert client.get(base + "/originals").json()["data"]["shots"]["1"][
            "transcriptSpeakers"
        ] == {"0": "S1·女声"}
    finally:
        _cleanup(item_id, report_id)


def test_old_report_without_transcript_lines_derives_editable_lines(
    client: TestClient, api: str
) -> None:
    """旧报告只有 transcript_segments：输出按镜头派生出逐句行，空说话人可直接改并持久化。"""
    item_id = "tdtestitem00000000000000000199"
    report_id = "tdtestreport000000000000000199"
    _add_item(item_id)
    result = _report_result()
    shot = result["shots"][0]
    shot.pop("transcript_lines", None)
    shot["transcript_original"] = "旧台词一 旧台词二"
    shot["transcript_zh"] = "旧台词一 旧台词二"
    result["transcript_segments"] = [
        {"start_sec": 0.2, "end_sec": 1.8, "original": "旧台词一", "zh": "旧台词一"},
        {"start_sec": 2.0, "end_sec": 3.8, "original": "旧台词二", "zh": "旧台词二"},
    ]
    _add_report(report_id, item_id, status="succeeded", result=result)
    try:
        base = api + f"/teardown/reports/{report_id}"
        got = client.get(base).json()["data"]["result"]["shots"][0]
        assert [line["zh"] for line in got["transcriptLines"]] == ["旧台词一", "旧台词二"]
        assert all(line["speakerLabel"] == "" for line in got["transcriptLines"])

        r = client.put(
            base + "/revision",
            json={
                "shots": [
                    {
                        "shotIndex": 1,
                        "transcriptSpeakers": [{"lineIndex": 0, "speaker": "女声A"}],
                    }
                ]
            },
        )
        assert r.status_code == 200, r.text
        lines = r.json()["data"]["result"]["shots"][0]["transcriptLines"]
        assert lines[0]["speakerLabel"] == "女声A"
        assert lines[1]["speakerLabel"] == ""
        # 已持久化：再次读取与恢复接口都能看到该行原值（空串）
        again = client.get(base).json()["data"]["result"]["shots"][0]
        assert again["transcriptLines"][0]["speakerLabel"] == "女声A"
        originals = client.get(base + "/originals").json()["data"]
        assert originals["shots"]["1"]["transcriptSpeakers"] == {"0": ""}
    finally:
        _cleanup(item_id, report_id)


def test_report_originals_and_restore_flow(client: TestClient, api: str) -> None:
    """AI 原值存独立表：修订写原值、重复修订不覆盖、未改动不写、恢复并清理。"""
    item_id = "tdtestitem00000000000000000101"
    report_id = "tdtestreport000000000000000101"
    _add_item(item_id)
    result = _report_result()
    result["video_fields"] = [
        {
            "key": "scene",
            "label": "场景",
            "type": "text",
            "source": "text",
            "badge": "ai_guess",
            "value": "室内",
        },
        {
            "key": "points",
            "label": "卖点",
            "type": "list",
            "source": "text",
            "badge": "ai_draft",
            "value": ["旧卖点"],
        },
    ]
    _add_report(report_id, item_id, status="succeeded", result=result)
    try:
        base = api + f"/teardown/reports/{report_id}"
        empty_originals = {
            "videoFields": {},
            "shots": {},
            "videoTags": {},
            "shotFunctionTags": {},
            "segments": {},
        }
        r = client.get(base + "/originals")
        assert r.status_code == 200, r.text
        assert r.json()["data"] == empty_originals

        # 保存完全未改动的标签：不应写任何原值行
        r = client.put(
            base + "/tags",
            json={
                "videoTags": [{"groupId": "g-form", "tagIds": []}],
                "shotFunctionTags": [{"shotIndex": 1, "tagIds": ["t-34"]}],
                "segmentTags": [{"segmentIndex": 0, "tagId": "t-04"}],
            },
        )
        assert r.status_code == 200, r.text
        assert client.get(base + "/originals").json()["data"] == empty_originals

        async def count_originals() -> int:
            from sqlalchemy import func, select

            async with get_session_factory()() as session:
                return int(
                    await session.scalar(
                        select(func.count())
                        .select_from(TeardownReportOriginal)
                        .where(TeardownReportOriginal.report_id == report_id)
                    )
                    or 0
                )

        assert asyncio.run(count_originals()) == 0

        # 修订整条字段 / 镜头字段 / 卖点 / 画面文字 → 写入原值
        r = client.put(
            base + "/revision",
            json={
                "videoFields": [
                    {"key": "scene", "value": "户外夜间"},
                    {"key": "points", "value": ["轻便", "亮度高"]},
                ],
                "shots": [
                    {
                        "shotIndex": 1,
                        "fields": {"visual": "手持特写"},
                        "provenSellingPoints": "亮度高",
                        "onScreenText": ["一开就亮"],
                    }
                ],
            },
        )
        assert r.status_code == 200, r.text
        originals = client.get(base + "/originals").json()["data"]
        assert originals["videoFields"]["scene"] == {"value": "室内", "badge": "ai_guess"}
        assert originals["videoFields"]["points"] == {
            "value": ["旧卖点"],
            "badge": "ai_draft",
        }
        assert originals["shots"]["1"]["fields"] == {"visual": "画面"}
        assert originals["shots"]["1"]["provenSellingPoints"] == ""
        assert originals["shots"]["1"]["onScreenText"] == []

        # 第二次修订不覆盖最初原值
        r = client.put(
            base + "/revision",
            json={
                "videoFields": [{"key": "scene", "value": "棚拍"}],
                "shots": [{"shotIndex": 1, "provenSellingPoints": "更亮"}],
            },
        )
        assert r.status_code == 200, r.text
        originals = client.get(base + "/originals").json()["data"]
        assert originals["videoFields"]["scene"] == {"value": "室内", "badge": "ai_guess"}
        assert originals["shots"]["1"]["provenSellingPoints"] == ""

        # 标签改选：只给实际变化的三个目标写原值
        r = client.put(
            base + "/tags",
            json={
                "videoTags": [{"groupId": "g-form", "tagIds": ["t-14"]}],
                "shotFunctionTags": [{"shotIndex": 1, "tagIds": ["t-35"]}],
                "segmentTags": [{"segmentIndex": 0, "tagId": "t-01"}],
            },
        )
        assert r.status_code == 200, r.text
        originals = client.get(base + "/originals").json()["data"]
        assert originals["videoTags"]["g-form"] == []
        assert originals["shotFunctionTags"]["1"] == [{"tagId": "t-34", "name": "产品展示"}]
        assert originals["segments"]["0"] == {
            "tagId": "t-04",
            "label": "引出产品",
            "stage": "opening",
        }

        # 恢复部分字段 / 卖点 / 画面文字
        r = client.post(
            base + "/restore",
            json={
                "videoFields": ["scene"],
                "shots": [
                    {
                        "shotIndex": 1,
                        "fields": ["visual"],
                        "provenSellingPoints": True,
                        "onScreenText": True,
                    }
                ],
            },
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        fields = {f["key"]: f for f in data["videoFields"]}
        assert fields["scene"] == {
            **fields["scene"],
            "value": "室内",
            "badge": "ai_guess",
        }
        assert fields["points"]["value"] == ["轻便", "亮度高"]
        assert fields["points"]["badge"] == "manual"
        shot = data["shots"][0]
        assert shot["fields"]["visual"] == "画面"
        assert shot["provenSellingPoints"] == ""
        assert shot["onScreenText"] == []
        assert data["manualEdits"]["videoFields"] == ["points"]
        assert data["manualEdits"]["shots"] == []
        originals = client.get(base + "/originals").json()["data"]
        assert "scene" not in originals["videoFields"]
        assert "points" in originals["videoFields"]
        assert "1" not in originals["shots"]

        # 恢复标签与段落
        r = client.post(
            base + "/restore",
            json={"videoTags": ["g-form"], "shotFunctionTags": [1], "segments": [0]},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        assert data["videoTags"][0]["tags"] == []
        assert data["shots"][0]["functionTags"] == [{"tagId": "t-34", "name": "产品展示"}]
        seg = data["structureSegments"][0]
        assert seg["tagId"] == "t-04" and seg["label"] == "引出产品" and seg["stage"] == "opening"
        originals = client.get(base + "/originals").json()["data"]
        assert originals["videoTags"] == {}
        assert originals["shotFunctionTags"] == {}
        assert originals["segments"] == {}

        # 恢复最后一个字段：manualEdits 清空，原值表清空
        r = client.post(base + "/restore", json={"videoFields": ["points"]})
        assert r.status_code == 200, r.text
        data = r.json()["data"]["result"]
        fields = {f["key"]: f for f in data["videoFields"]}
        assert fields["points"]["value"] == ["旧卖点"]
        assert fields["points"]["badge"] == "ai_draft"
        assert data["manualEdits"] is None
        assert client.get(base + "/originals").json()["data"] == empty_originals
        assert asyncio.run(count_originals()) == 0

        # 空请求 / 无原值目标 / 不存在报告
        assert client.post(base + "/restore", json={}).status_code == 400
        assert client.post(base + "/restore", json={"videoFields": ["scene"]}).status_code == 400
        assert client.get(api + "/teardown/reports/missing/originals").status_code == 404
    finally:
        _cleanup(item_id, report_id)


def test_playback_detection_and_real_transcode(tmp_path: Any) -> None:
    """浏览器友好判定 + 真实 ffmpeg 转码（yuv444p → yuv420p，宽 ≤720）。"""
    import subprocess

    import imageio_ffmpeg

    from modules.teardown.playback import is_browser_playable, transcode_for_browser

    assert is_browser_playable(
        pipeline.VideoMeta(10.0, 1080, 1920, 30.0, False, "h264", "", "yuv420p")
    )
    assert is_browser_playable(
        pipeline.VideoMeta(10.0, 1920, 1080, 30.0, True, "h264", "aac", "yuv420p")
    )
    assert not is_browser_playable(
        pipeline.VideoMeta(10.0, 1080, 1920, 30.0, False, "hevc", "", "yuv420p")
    )
    assert not is_browser_playable(
        pipeline.VideoMeta(10.0, 1080, 1920, 30.0, False, "h264", "", "yuv420p10le")
    )
    assert not is_browser_playable(
        pipeline.VideoMeta(10.0, 3840, 2160, 30.0, False, "h264", "", "yuv420p")
    )
    assert not is_browser_playable(
        pipeline.VideoMeta(10.0, 1080, 1920, 30.0, True, "h264", "mp3", "yuv420p")
    )

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    source = tmp_path / "src-444.mp4"
    generated = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=360x640:rate=10",
            "-t",
            "2",
            "-pix_fmt",
            "yuv444p",
            "-c:v",
            "libx264",
            str(source),
        ],
        capture_output=True,
        timeout=120,
    )
    assert generated.returncode == 0 and source.is_file(), generated.stderr
    meta = pipeline.probe_video(source)
    assert meta.vcodec == "h264" and meta.pix_fmt == "yuv444p"
    assert not is_browser_playable(meta)

    target = tmp_path / "out.mp4"
    assert transcode_for_browser(source, target, meta, nvenc_first=False) is True
    assert target.is_file() and target.stat().st_size > 0
    out_meta = pipeline.probe_video(target)
    assert out_meta.vcodec == "h264" and out_meta.pix_fmt == "yuv420p"
    assert out_meta.width <= 720 and out_meta.height <= 720
    assert is_browser_playable(out_meta)


def test_upload_playback_copy_and_transcode_job(
    client: TestClient, api: str, tmp_path: Any
) -> None:
    """H.264 8-bit 直接复用原片；非友好源入队并由 transcode job 生成可播放副本。"""
    import contextlib
    import subprocess

    import imageio_ffmpeg

    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown.models import TeardownItem

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    def make_video(name: str, pix_fmt: str) -> bytes:
        path = tmp_path / name
        result = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=360x640:rate=10",
                "-t",
                "2",
                "-pix_fmt",
                pix_fmt,
                "-c:v",
                "libx264",
                str(path),
            ],
            capture_output=True,
            timeout=120,
        )
        assert result.returncode == 0 and path.is_file(), result.stderr
        return path.read_bytes()

    created_ids: list[str] = []
    try:
        friendly = client.post(
            api + "/teardown/creative/upload",
            content=make_video("friendly.mp4", "yuv420p"),
            headers={"X-File-Name": "friendly.mp4", "Content-Type": "video/mp4"},
        )
        assert friendly.status_code == 201, friendly.text
        friendly_item = friendly.json()["data"]
        created_ids.append(friendly_item["id"])
        assert friendly_item["playbackStatus"] == "ready"
        assert friendly_item["videoUrl"]

        odd = client.post(
            api + "/teardown/creative/upload",
            content=make_video("odd.mp4", "yuv444p"),
            headers={"X-File-Name": "odd.mp4", "Content-Type": "video/mp4"},
        )
        assert odd.status_code == 201, odd.text
        odd_item = odd.json()["data"]
        odd_id = odd_item["id"]
        created_ids.append(odd_id)
        assert odd_item["playbackStatus"] == "pending"

        asyncio.run(
            worker.transcode_item(Job(name="teardown.transcode", payload={"itemId": odd_id}))
        )
        detail = client.get(api + f"/teardown/creative/items/{odd_id}")
        assert detail.status_code == 200, detail.text
        done_item = detail.json()["data"]
        assert done_item["playbackStatus"] == "ready"

        async def read_item() -> Any:
            async with get_session_factory()() as session:
                return await session.get(TeardownItem, odd_id)

        row = asyncio.run(read_item())
        assert row is not None
        expected_key = f"teardown/playback/{odd_id}.mp4"
        assert row.playback_key == expected_key
        assert row.playback_status == "ready"
        assert await_async(get_storage().exists(expected_key)) is True

        # 删除条目时原片与可播放副本一起清理
        deleted = client.delete(api + f"/teardown/creative/items/{odd_id}")
        assert deleted.status_code == 200, deleted.text
        created_ids.remove(odd_id)
        assert await_async(get_storage().exists(expected_key)) is False
        assert await_async(get_storage().exists(row.storage_key)) is False
    finally:
        for item_id in created_ids:
            with contextlib.suppress(Exception):
                client.delete(api + f"/teardown/creative/items/{item_id}")


def await_async(coro: Any) -> Any:
    return asyncio.run(coro)


def _generate_video(tmp_path: Any, name: str, *, pix_fmt: str, encoder: str) -> bytes:
    import subprocess

    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    path = tmp_path / name
    args = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=360x640:rate=10",
        "-t",
        "2",
        "-c:v",
        encoder,
        "-pix_fmt",
        pix_fmt,
    ]
    if encoder == "libx265":
        args.extend(["-x265-params", "log-level=error"])
    args.append(str(path))
    result = subprocess.run(args, capture_output=True, timeout=120)
    assert result.returncode == 0 and path.is_file(), result.stderr
    return path.read_bytes()


def test_upload_hevc_10bit_transcode(client: TestClient, api: str, tmp_path: Any) -> None:
    """真实 HEVC 10-bit 上传：标记 pending → 转码后 ready，产物为 H.264 yuv420p。"""
    import contextlib

    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown.models import TeardownItem

    content = _generate_video(tmp_path, "hevc10.mp4", pix_fmt="yuv420p10le", encoder="libx265")
    item_id = ""
    try:
        resp = client.post(
            api + "/teardown/creative/upload",
            content=content,
            headers={"X-File-Name": "hevc10.mp4", "Content-Type": "video/mp4"},
        )
        assert resp.status_code == 201, resp.text
        created = resp.json()["data"]
        item_id = created["id"]
        assert created["playbackStatus"] == "pending"

        asyncio.run(
            worker.transcode_item(Job(name="teardown.transcode", payload={"itemId": item_id}))
        )
        detail = client.get(api + f"/teardown/creative/items/{item_id}")
        assert detail.status_code == 200, detail.text
        done = detail.json()["data"]
        assert done["playbackStatus"] == "ready"

        async def read_playback_meta() -> Any:
            async with get_session_factory()() as session:
                row = await session.get(TeardownItem, item_id)
                assert row is not None
                assert row.playback_status == "ready"
                assert row.playback_key == f"teardown/playback/{item_id}.mp4"
                raw = await get_storage().get(row.playback_key)
            out = tmp_path / "playback.mp4"
            out.write_bytes(raw)
            return pipeline.probe_video(out)

        meta = asyncio.run(read_playback_meta())
        assert meta.vcodec == "h264" and meta.pix_fmt == "yuv420p"
        assert max(meta.width, meta.height) <= 720
    finally:
        if item_id:
            with contextlib.suppress(Exception):
                client.delete(api + f"/teardown/creative/items/{item_id}")


def test_upload_transcode_failure_falls_back_to_original(
    client: TestClient, api: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """转码失败：状态 failed、playback_key 为空回退原片地址，且不影响登记与发起拆解。"""
    import contextlib

    from infra.queue.base import Job
    from modules.teardown.models import TeardownItem

    content = _generate_video(tmp_path, "odd.mp4", pix_fmt="yuv444p", encoder="libx264")
    item_id = ""
    report_id = ""
    try:
        resp = client.post(
            api + "/teardown/creative/upload",
            content=content,
            headers={"X-File-Name": "odd.mp4", "Content-Type": "video/mp4"},
        )
        assert resp.status_code == 201, resp.text
        created = resp.json()["data"]
        item_id = created["id"]
        assert created["playbackStatus"] == "pending"
        # 上传即自动发起拆解（不再需要手动点一键拆解）
        assert created["reportCount"] == 1
        assert created["latestReportStatus"] == "queued"
        report_id = created["latestReportId"] or ""

        monkeypatch.setattr(worker, "transcode_for_browser", lambda *a, **k: False)
        asyncio.run(
            worker.transcode_item(Job(name="teardown.transcode", payload={"itemId": item_id}))
        )

        detail = client.get(api + f"/teardown/creative/items/{item_id}")
        assert detail.status_code == 200, detail.text
        data = detail.json()["data"]
        assert data["playbackStatus"] == "failed"
        assert data["videoUrl"]

        async def read_row() -> Any:
            async with get_session_factory()() as session:
                return await session.get(TeardownItem, item_id)

        row = asyncio.run(read_row())
        assert row is not None
        assert row.playback_status == "failed" and row.playback_key == ""
        assert row.storage_key and row.import_status == "ready"

        # 转码失败不影响登记：上传时自动发起的拆解报告仍在（不重复建报告）
        assert data["reportCount"] == 1
        assert data["latestReportStatus"] == "queued"
        duplicate = client.post(api + f"/teardown/items/{item_id}/reports", json={})
        assert duplicate.status_code == 409, duplicate.text
    finally:
        if report_id:

            async def drop_report() -> None:
                async with get_session_factory()() as session:
                    await session.execute(
                        delete(TeardownReport).where(TeardownReport.id == report_id)
                    )
                    await session.commit()

            asyncio.run(drop_report())
        if item_id:
            with contextlib.suppress(Exception):
                client.delete(api + f"/teardown/creative/items/{item_id}")


def test_recover_interrupted_marks_stuck_playback_failed() -> None:
    """进程重启恢复：卡在 processing 的转码条目置 failed，前端可显示失败提示。"""
    item_id = "tdtestitem00000000000000000201"
    _add_item(item_id)

    async def mark_processing() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_id)
            assert row is not None
            row.playback_status = "processing"
            await session.commit()

    asyncio.run(mark_processing())
    asyncio.run(worker.recover_interrupted())

    async def read_status() -> str:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_id)
            assert row is not None
            return row.playback_status

    try:
        assert asyncio.run(read_status()) == "failed"
    finally:

        async def drop_item() -> None:
            async with get_session_factory()() as session:
                await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
                await session.commit()

        asyncio.run(drop_item())


# --------------------------------------------------------------------------- #
# C8：用量明细 / 费用 / 备用模型；TD-B2：失败镜头补跑
# --------------------------------------------------------------------------- #
def _repair_sample_result() -> dict[str, Any]:
    return {
        "transcript_language": "zh",
        "translated": True,
        "asr": {
            "status": "ok",
            "provider": "local",
            "model": "small",
            "model_version": "",
            "degraded": False,
            "error": "",
        },
        "transcript_segments": [
            {"start_sec": 0.0, "end_sec": 5.0, "original": "第一句", "zh": "第一句"},
            {"start_sec": 5.0, "end_sec": 10.0, "original": "第二句", "zh": "第二句"},
            {"start_sec": 10.0, "end_sec": 15.0, "original": "第三句", "zh": "第三句"},
        ],
        "shots": [
            {
                "index": 1,
                "start_sec": 0.0,
                "end_sec": 5.0,
                "segment_index": 0,
                "transcript_original": "第一句",
                "transcript_zh": "第一句",
                "on_screen_text": ["原字幕"],
                "proven_selling_points": "原卖点",
                "function_tags": [{"tag_id": "t-34", "name": "产品展示"}],
                "fields": {"visual": "人工画面1"},
                "keyframe_seed": "up-1-s1",
                "keyframe_key": "teardown/frames/r/shot-1.jpg",
            },
            {
                "index": 2,
                "start_sec": 5.0,
                "end_sec": 10.0,
                "segment_index": 0,
                "transcript_original": "",
                "transcript_zh": "",
                "on_screen_text": [],
                "proven_selling_points": "",
                "function_tags": [],
                "fields": {"visual": "人工占位画面"},
                "keyframe_seed": "up-1-s2",
                "keyframe_key": "teardown/frames/r/shot-2.jpg",
                "vision_failed": True,
            },
            {
                "index": 3,
                "start_sec": 10.0,
                "end_sec": 15.0,
                "segment_index": 1,
                "transcript_original": "第三句",
                "transcript_zh": "第三句",
                "on_screen_text": [],
                "proven_selling_points": "原卖点3",
                "function_tags": [],
                "fields": {"visual": "旧画面3"},
                "keyframe_seed": "up-1-s3",
                "keyframe_key": "teardown/frames/r/shot-3.jpg",
            },
        ],
        "structure_segments": [
            {
                "index": 0,
                "start_sec": 0.0,
                "end_sec": 7.5,
                "tag_id": "t-01",
                "label": "场景钩子",
                "stage": "opening",
            },
            {
                "index": 1,
                "start_sec": 7.5,
                "end_sec": 15.0,
                "tag_id": None,
                "label": "",
                "stage": None,
            },
        ],
        "video_fields": [
            {
                "key": "hook_5s",
                "label": "5秒钩子",
                "type": "text",
                "source": "text",
                "badge": "manual",
                "value": "人工钩子",
            }
        ],
        "video_tags": [
            {
                "group_id": "g-form",
                "group_name": "创意形式",
                "selection_mode": "multi",
                "ai_selectable": True,
                "tags": [{"tag_id": "t-14", "name": "口播"}],
            }
        ],
        "warnings": ["第 2 个镜头视觉分析失败，字段为空"],
    }


def _repair_sample_originals() -> list[dict[str, Any]]:
    return [
        {"id": "orig-1", "kind": "video_field", "target_key": "hook_5s"},
        {"id": "orig-2", "kind": "shot_field", "target_key": "2:visual"},
        {"id": "orig-3", "kind": "segment", "target_key": "0"},
    ]


def test_call_json_retry_backup_model_and_usage_sink(monkeypatch: Any) -> None:
    """主模型整轮失败后备用模型接管；每次调用（含失败重试）都记用量与费用。"""
    import time

    from infra.llm import LlmResponse, LlmUsage

    values = {
        "LLM_TDTEST_BASE_URL": "https://example.com/v1",
        "LLM_TDTEST_API_KEY": "k",
        "LLM_TDTEST_MODELS": json.dumps(
            [
                {
                    "id": "tdtest/primary",
                    "upstream": "p",
                    "capabilities": ["text", "image"],
                    "input_price_per_mtok": 2,
                    "output_price_per_mtok": 8,
                },
                {
                    "id": "tdtest/backup",
                    "upstream": "b",
                    "capabilities": ["text", "image"],
                    "input_price_per_mtok": 1,
                    "output_price_per_mtok": 4,
                },
            ]
        ),
    }
    monkeypatch.setattr(
        pipeline, "get_resolver", lambda: SimpleNamespace(values=lambda: values)
    )
    calls: list[str] = []

    async def fake_complete(request: Any, **kwargs: Any) -> LlmResponse:
        calls.append(request.model)
        text = "not json" if request.model == "tdtest/primary" else '{"ok": true}'
        return LlmResponse(
            text=text,
            model="upstream",
            finish_reason="stop",
            usage=LlmUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
            platform_model=request.model,
        )

    monkeypatch.setattr(pipeline, "llm_complete", fake_complete)
    sink: list[dict[str, Any]] = []
    parsed, tokens = asyncio.run(
        pipeline._call_json_retry(
            "tdtest/primary",
            [pipeline.LlmMessage("user", "hi")],
            max_tokens=100,
            deadline=time.monotonic() + 30,
            backup_model="tdtest/backup",
            stage="visual",
            shot_index=2,
            usage_sink=sink,
        )
    )
    assert parsed == {"ok": True}
    assert tokens == 150
    assert calls == ["tdtest/primary"] * 4 + ["tdtest/backup"]
    assert [r["ok"] for r in sink] == [False, False, False, False, True]
    assert [r["fallback"] for r in sink] == [False, False, False, False, True]
    assert sink[-1]["model"] == "tdtest/backup"
    assert sink[-1]["requested_model"] == "tdtest/primary"
    assert sink[-1]["stage"] == "visual" and sink[-1]["shot_index"] == 2
    assert sink[-1]["prompt_tokens"] == 100 and sink[-1]["completion_tokens"] == 50
    # 备用模型：100 * 1 + 50 * 4 = 300 / 1e6；主模型：100 * 2 + 50 * 8 = 600 / 1e6
    assert sink[-1]["cost"] == pytest.approx(0.0003)
    assert sink[0]["cost"] == pytest.approx(0.0006)


def test_call_json_retry_uses_backup_on_provider_error(monkeypatch: Any) -> None:
    """供应商级失败不重试同一模型，直接交给备用模型。"""
    import time

    from infra.llm import LlmResponse, LlmUsage

    calls: list[str] = []

    async def fake_complete(request: Any, **kwargs: Any) -> LlmResponse:
        calls.append(request.model)
        if request.model == "p/a":
            raise RuntimeError("provider down")
        return LlmResponse(
            text='{"ok": true}',
            model="upstream",
            finish_reason="stop",
            usage=LlmUsage(1, 1, 2),
            platform_model=request.model,
        )

    monkeypatch.setattr(pipeline, "llm_complete", fake_complete)
    sink: list[dict[str, Any]] = []
    parsed, tokens = asyncio.run(
        pipeline._call_json_retry(
            "p/a",
            [pipeline.LlmMessage("user", "hi")],
            max_tokens=100,
            deadline=time.monotonic() + 30,
            backup_model="p/b",
            stage="macro",
            usage_sink=sink,
        )
    )
    assert parsed == {"ok": True}
    assert tokens == 2
    assert calls == ["p/a", "p/b"]
    assert [r["fallback"] for r in sink] == [False, True]
    assert sink[-1]["cost"] is None


def test_teardown_llm_fallback_model_save_validate_and_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.exceptions import BadRequest
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import (
        FeatureSettings,
        FeatureState,
        read_all_feature_states,
        runtime_config,
        save_feature_state,
    )

    keys = [
        llm_settings.feature_meta_key("translate"),
        llm_settings.feature_meta_key("visual"),
    ]
    _delete_meta_keys(keys)
    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    try:

        async def flow() -> None:
            async with get_session_factory()() as session:
                saved = await save_feature_state(
                    session,
                    "translate",
                    model="tdtest/text",
                    fallback_model="tdtest/vision",
                    system_prompt="S",
                    user_prompt_template="{{lines_json}}",
                    temperature=0.2,
                    max_tokens=100,
                    actor="tester",
                )
                assert saved.settings.fallback_model == "tdtest/vision"
                states = await read_all_feature_states(session)
                assert states["translate"].settings.fallback_model == "tdtest/vision"
                with pytest.raises(BadRequest, match="相同"):
                    await save_feature_state(
                        session,
                        "translate",
                        model="tdtest/text",
                        fallback_model="tdtest/text",
                        system_prompt="S",
                        user_prompt_template="{{lines_json}}",
                        temperature=0.2,
                        max_tokens=100,
                        actor="tester",
                    )
                with pytest.raises(BadRequest, match="图片"):
                    await save_feature_state(
                        session,
                        "visual",
                        model="tdtest/vision",
                        fallback_model="tdtest/text",
                        system_prompt="S",
                        user_prompt_template=llm_settings.defaults_for(
                            "visual"
                        ).user_prompt_template,
                        temperature=0.2,
                        max_tokens=100,
                        concurrency=1,
                        actor="tester",
                    )

        asyncio.run(flow())
        states = {
            "translate": FeatureState(
                FeatureSettings(
                    model="tdtest/text",
                    system_prompt="S",
                    fallback_model="tdtest/vision",
                ),
                True,
            )
        }
        cfg = runtime_config("translate", states, auto_model="")
        assert cfg.model == "tdtest/text" and cfg.fallback_model == "tdtest/vision"
        auto_state = {
            "translate": FeatureState(
                FeatureSettings(system_prompt="S", fallback_model="tdtest/text"), True
            )
        }
        cfg_auto = runtime_config("translate", auto_state, auto_model="tdtest/text")
        assert cfg_auto.model == "tdtest/text" and cfg_auto.fallback_model == ""
    finally:
        _delete_meta_keys(keys)


def test_repair_pipeline_reruns_only_failed_shots_and_keeps_manual_edits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from modules.teardown import llm_settings
    from modules.teardown import repair as repair_module
    from modules.teardown.llm_settings import FeatureSettings, FeatureState
    from modules.teardown.repair import run_repair_pipeline

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, s, e, target, **kwargs: b"strip"
    )
    calls: list[tuple[str, int | None]] = []

    async def fake_call(
        model: str,
        messages: Any,
        *,
        max_tokens: int,
        deadline: float,
        retry_hint: Any = None,
        temperature: float = 0.2,
        fallback_models: Any = (),
        backup_model: str = "",
        stage: str = "",
        shot_index: int | None = None,
        usage_sink: Any = None,
        **extra: Any,
    ) -> tuple[dict[str, Any], int]:
        calls.append((stage, shot_index))
        if stage == "visual":
            parsed = {
                "fields": {"visual": "新画面2"},
                "provenSellingPoints": "新卖点2",
                "onScreenText": ["新字幕"],
                "functionTags": ["t-34"],
            }
            tokens = 7
        else:
            parsed = {
                "structureSegments": [{"startSec": 0, "endSec": 15, "tagId": None}],
                "videoFields": {"hook_5s": "新钩子"},
                "videoTags": {"g-form": ["t-14"]},
            }
            tokens = 3
        if usage_sink is not None:
            usage_sink.append(
                {
                    "stage": stage,
                    "shot_index": shot_index,
                    "requested_model": model,
                    "model": model,
                    "prompt_tokens": tokens - 2,
                    "completion_tokens": 2,
                    "total_tokens": tokens,
                    "cost": 0.000001,
                    "ok": True,
                    "fallback": False,
                }
            )
        return parsed, tokens

    monkeypatch.setattr(pipeline, "_call_json_retry", fake_call)
    monkeypatch.setattr(repair_module, "_call_json_retry", fake_call)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    existing = _repair_sample_result()
    originals = _repair_sample_originals()
    outcome = asyncio.run(
        run_repair_pipeline(
            video,
            existing_result=existing,
            template_spec=_pipeline_test_spec(),
            tag_groups=_pipeline_test_tag_groups(),
            llm_settings=states,
            coverage_id="up-1",
            originals=originals,
        )
    )
    assert calls == [("visual", 2), ("macro", None)]
    assert outcome.repaired_indices == (2,)
    assert outcome.remaining_failed == ()
    shots = outcome.result["shots"]
    assert [s["index"] for s in shots] == [1, 2, 3]
    assert "vision_failed" not in shots[1]
    # 失败镜头上人工填过的字段保留；新 AI 值写进原值表
    assert shots[1]["fields"]["visual"] == "人工占位画面"
    assert shots[1]["proven_selling_points"] == "新卖点2"
    assert shots[1]["keyframe_key"] == "teardown/frames/r/shot-2.jpg"
    assert shots[1]["transcript_zh"] == "第二句"
    assert shots[0]["fields"]["visual"] == "人工画面1"
    assert shots[2]["fields"]["visual"] == "旧画面3"
    assert not any("视觉分析失败" in w for w in outcome.result["warnings"])
    # 人工修订保留 + 原值表更新为新 AI 值
    assert outcome.result["video_fields"][0]["value"] == "人工钩子"
    assert outcome.result["video_fields"][0]["badge"] == "manual"
    assert outcome.original_updates[("video_field", "hook_5s")] == {
        "value": "新钩子",
        "badge": "",
    }
    assert outcome.original_updates[("shot_field", "2:visual")] == {"value": "新画面2"}
    assert ("shot_field", "1:visual") not in outcome.original_updates
    assert outcome.result["structure_segments"][0]["tag_id"] == "t-01"
    assert outcome.original_updates[("segment", "0")] == {
        "value": {"tag_id": None, "label": "", "stage": None}
    }
    assert outcome.result["video_tags"][0]["tags"] == [{"tag_id": "t-14", "name": "口播"}]
    assert outcome.usage == 10
    assert outcome.usage_run["kind"] == "repair"
    assert outcome.usage_run["total_tokens"] == 10
    assert [s["stage"] for s in outcome.usage_run["stages"]] == ["visual", "macro"]


def test_repair_pipeline_raises_when_no_shot_repaired(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from modules.teardown import llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState
    from modules.teardown.pipeline import PipelineError
    from modules.teardown.repair import run_repair_pipeline

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_test_values())
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")
    monkeypatch.setattr(pipeline, "extract_keyframe", lambda path, t, target: b"img")
    monkeypatch.setattr(
        pipeline, "extract_shot_strip", lambda path, s, e, target, **kwargs: b"strip"
    )

    async def always_fail(model: str, messages: Any, **kwargs: Any) -> tuple[dict[str, Any], int]:
        raise ValueError("视觉模型不可用")

    monkeypatch.setattr(pipeline, "_call_json_retry", always_fail)
    states = {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="MA", max_tokens=100), True
        ),
    }
    with pytest.raises(PipelineError, match="失败镜头补跑未成功"):
        asyncio.run(
            run_repair_pipeline(
                video,
                existing_result=_repair_sample_result(),
                template_spec=_pipeline_test_spec(),
                tag_groups=_pipeline_test_tag_groups(),
                llm_settings=states,
                coverage_id="up-1",
            )
        )
    with pytest.raises(PipelineError, match="没有失败的镜头"):
        repaired_input = _repair_sample_result()
        repaired_input["shots"][1].pop("vision_failed")
        asyncio.run(
            run_repair_pipeline(
                video,
                existing_result=repaired_input,
                template_spec=_pipeline_test_spec(),
                tag_groups=_pipeline_test_tag_groups(),
                llm_settings=states,
                coverage_id="up-1",
            )
        )


def test_retry_failed_shots_api_and_worker(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """补跑接口：只接受有失败镜头的已完成报告；worker 原地更新并追加用量轮次。"""
    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module
    from modules.teardown.models import TeardownItemFeature, TeardownReportOriginal
    from modules.teardown.repair import RepairOutcome
    from modules.teardown.usage import build_usage_detail, build_usage_run

    item_id = "tdtestitem00000000000000000301"
    report_id = "tdtestreport000000000000000301"
    clean_id = "tdtestreport000000000000000302"
    failed_id = "tdtestreport000000000000000303"
    _add_item(item_id)
    base_result = _repair_sample_result()
    _add_report(report_id, item_id, status="succeeded", result=base_result)
    clean = _report_result()
    _add_report(clean_id, item_id, status="succeeded", result=clean)
    _add_report(failed_id, item_id, status="failed", result=None)
    original_id = "tdtestorig00000000000000000301"

    async def seed() -> None:
        await get_storage().put(f"teardown/uploads/{item_id}.mp4", b"video", "video/mp4")
        detail = build_usage_detail(
            [
                build_usage_run(
                    "analyze",
                    [
                        {
                            "stage": "visual",
                            "shot_index": 1,
                            "requested_model": "tdtest/vision",
                            "model": "tdtest/vision",
                            "prompt_tokens": 10,
                            "completion_tokens": 5,
                            "total_tokens": 15,
                            "cost": 0.001,
                            "ok": True,
                            "fallback": False,
                        }
                    ],
                )
            ]
        )
        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, report_id)
            assert row is not None
            row.usage = 15
            row.usage_detail = detail
            session.add(
                TeardownReportOriginal(
                    id=original_id,
                    report_id=report_id,
                    kind="video_field",
                    target_key="hook_5s",
                    value="旧AI",
                    badge="",
                )
            )
            session.add(
                TeardownItemFeature(
                    item_id=item_id,
                    yyt_video_id="",
                    report_id="stale-repair",
                    template_revision=0,
                )
            )
            await session.commit()

    asyncio.run(seed())
    seen: list[dict[str, Any]] = []

    async def fake_repair(video_path: Any, **kwargs: Any) -> RepairOutcome:
        seen.append(kwargs)
        updated = _repair_sample_result()
        updated["shots"][1].pop("vision_failed")
        updated["shots"][1]["fields"]["visual"] = "补跑画面2"
        updated["video_fields"][0]["value"] = "人工钩子"
        updated["warnings"] = []
        return RepairOutcome(
            result=updated,
            models="视觉：v2 · 文本：t2",
            usage=25,
            usage_run=build_usage_run(
                "repair",
                [
                    {
                        "stage": "visual",
                        "shot_index": 2,
                        "requested_model": "tdtest/vision",
                        "model": "tdtest/vision",
                        "prompt_tokens": 20,
                        "completion_tokens": 5,
                        "total_tokens": 25,
                        "cost": 0.002,
                        "ok": True,
                        "fallback": False,
                    }
                ],
            ),
            repaired_indices=(2,),
            remaining_failed=(),
            original_updates={("video_field", "hook_5s"): {"value": "新AI", "badge": ""}},
        )

    monkeypatch.setattr(worker_module, "run_repair_pipeline", fake_repair)
    route = api + f"/teardown/reports/{report_id}/retry-failed-shots"
    r = client.post(route)
    assert r.status_code == 200, r.text
    queued = r.json()["data"]
    assert queued["status"] == "queued" and queued["stage"] == "visual"
    assert queued["shotsTotal"] == 1
    assert client.post(route).status_code == 409
    assert client.post(api + f"/teardown/reports/{clean_id}/retry-failed-shots").status_code == 400
    assert client.post(api + f"/teardown/reports/{failed_id}/retry-failed-shots").status_code == 400
    assert client.post(api + "/teardown/reports/nope/retry-failed-shots").status_code == 404

    asyncio.run(
        worker_module.analyze_report(
            Job(name="teardown.analyze", payload={"reportId": report_id, "repair": True})
        )
    )
    assert seen and seen[-1]["existing_result"]["shots"][1]["vision_failed"] is True
    done = client.get(api + f"/teardown/reports/{report_id}").json()["data"]
    assert done["status"] == "succeeded", done
    assert done["usage"] == 40
    assert done["result"]["shots"][1]["fields"]["visual"] == "补跑画面2"
    assert done["result"]["shots"][1]["visionFailed"] is False
    usage_detail = done["usageDetail"]
    assert [run["kind"] for run in usage_detail["runs"]] == ["analyze", "repair"]
    assert usage_detail["totalTokens"] == 40
    assert usage_detail["cost"] == pytest.approx(0.003)
    assert [s["stage"] for s in usage_detail["stages"]] == ["visual"]

    async def read_original() -> Any:
        async with get_session_factory()() as session:
            row = await session.get(TeardownReportOriginal, original_id)
            assert row is not None
            return row.value

    assert asyncio.run(read_original()) == "新AI"

    # 补跑成功要重建该条目的成片级特征：report_id / 钩子字段都刷成新结果
    async def read_feature() -> tuple[str, str] | None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItemFeature, item_id)
            return (row.report_id, row.hook_5s) if row is not None else None

    feature = asyncio.run(read_feature())
    assert feature is not None
    assert feature[0] == report_id
    assert feature[1] == "人工钩子"

    async def drop_feature() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItemFeature, item_id)
            if row is not None:
                await session.delete(row)
                await session.commit()

    asyncio.run(drop_feature())


def test_retry_failed_shots_worker_failure_keeps_original_report(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """补跑失败（含取消）不改写原成功报告：保留结果与用量，追加一条补跑失败 warning。"""
    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module

    item_id = "tdtestitem00000000000000000311"
    report_id = "tdtestreport000000000000000311"
    _add_item(item_id)
    _add_report(report_id, item_id, status="succeeded", result=_repair_sample_result())

    async def seed() -> None:
        await get_storage().put(f"teardown/uploads/{item_id}.mp4", b"video", "video/mp4")

    asyncio.run(seed())

    async def broken(video_path: Any, **kwargs: Any) -> Any:
        raise RuntimeError("失败镜头补跑未成功（1 个镜头视觉分析仍然失败）")

    monkeypatch.setattr(worker_module, "run_repair_pipeline", broken)
    r = client.post(api + f"/teardown/reports/{report_id}/retry-failed-shots")
    assert r.status_code == 200, r.text
    asyncio.run(
        worker_module.analyze_report(
            Job(name="teardown.analyze", payload={"reportId": report_id, "repair": True})
        )
    )
    kept = client.get(api + f"/teardown/reports/{report_id}").json()["data"]
    assert kept["status"] == "succeeded"
    assert kept["result"]["shots"][1]["visionFailed"] is True
    assert kept["result"]["shots"][1]["fields"]["visual"] == "人工占位画面"
    assert kept["usage"] is None
    assert any(w.startswith("补跑失败：") for w in kept["warnings"])
    assert any(w.startswith("补跑失败：") for w in kept["result"]["warnings"])

    async def cancelled(video_path: Any, **kwargs: Any) -> Any:
        raise asyncio.CancelledError()

    monkeypatch.setattr(worker_module, "run_repair_pipeline", cancelled)
    r = client.post(api + f"/teardown/reports/{report_id}/retry-failed-shots")
    assert r.status_code == 200, r.text
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            worker_module.analyze_report(
                Job(name="teardown.analyze", payload={"reportId": report_id, "repair": True})
            )
        )
    kept2 = client.get(api + f"/teardown/reports/{report_id}").json()["data"]
    assert kept2["status"] == "succeeded"
    assert kept2["result"]["shots"][1]["visionFailed"] is True
    failed_warnings = [w for w in kept2["warnings"] if w.startswith("补跑失败：")]
    assert len(failed_warnings) == 1
    assert "中断" in failed_warnings[0]
