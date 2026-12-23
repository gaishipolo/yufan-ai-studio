"""T4.3 拆解报告 → 混剪框架草稿：草稿生成、字段兼容与保存为框架。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from db.session import get_session_factory
from modules.teardown.mixcut_draft import build_mixcut_draft


def _result() -> dict[str, Any]:
    return {
        "video": {"duration": 12.0},
        "structure_segments": [
            {
                "index": 0,
                "label": "开头钩子",
                "stage": "opening",
                "start_sec": 0.0,
                "end_sec": 4.0,
            },
            {
                "index": 1,
                "label": "卖点举证",
                "stage": "middle",
                "start_sec": 4.0,
                "end_sec": 12.0,
            },
        ],
        "shots": [
            {
                "index": 1,
                "segment_index": 0,
                "start_sec": 0.0,
                "end_sec": 2.0,
                "fields": {"visual": "近景", "shot_size": "特写", "camera_move": "推近"},
                "function_tags": [{"tag_id": "t-34", "name": "产品展示"}],
            },
            {
                "index": 2,
                "segment_index": 0,
                "start_sec": 2.0,
                "end_sec": 4.0,
                "fields": {"visual": "近景", "action": "开灯"},
                "function_tags": [
                    {"tag_id": "t-34", "name": "产品展示"},
                    {"tag_id": "t-36", "name": "效果对比"},
                ],
            },
            {
                "index": 3,
                "segment_index": 1,
                "start_sec": 4.0,
                "end_sec": 10.0,
                "fields": {"scene": "车内", "visual": "全景"},
                "function_tags": [{"tag_id": "t-14", "name": "口播"}],
            },
            {
                "index": 4,
                "segment_index": 1,
                "start_sec": 10.0,
                "end_sec": 12.0,
                "fields": {},
                "function_tags": [],
            },
        ],
    }


def test_build_mixcut_draft_orders_segments_and_visual_requirement() -> None:
    draft = build_mixcut_draft(_result(), report_id="rep-x", item_id="it-x", title="测试视频")
    assert draft["name"] == "测试视频 · 混剪框架草稿"
    assert draft["source_report_id"] == "rep-x"
    assert draft["source_item_id"] == "it-x"
    assert draft["source_title"] == "测试视频"
    assert draft["source_duration_sec"] == 12.0
    assert draft["limits"] == {"asset_max_uses_per_order": 0, "cut_max_duration_sec": None}

    segments = draft["segments"]
    assert [s["key"] for s in segments] == ["s_1", "s_2"]
    first, second = segments
    assert first["category_id"] == "" and first["tag_ids"] == []
    assert first["source_label"] == "开头钩子" and first["source_stage"] == "opening"
    assert first["clip_duration_sec"] == 4.0
    assert first["start_sec"] == 0.0 and first["end_sec"] == 4.0
    assert first["shot_from"] == 1 and first["shot_to"] == 2
    assert first["source_function_tags"] == ["产品展示", "效果对比"]
    visual = first["visual_requirement"]
    assert "画面：近景" in visual and "景别：特写" in visual
    assert "运镜：推近" in visual and "动作：开灯" in visual
    assert visual.index("画面：") < visual.index("景别：") < visual.index("运镜：")

    assert second["source_label"] == "卖点举证" and second["source_stage"] == "middle"
    assert second["clip_duration_sec"] == 8.0
    assert second["shot_from"] == 3 and second["shot_to"] == 4
    assert second["source_function_tags"] == ["口播"]
    assert "场景：车内" in second["visual_requirement"]
    assert "画面：全景" in second["visual_requirement"]

    # 无结构段落：按镜头 segment_index 兜底分组；“未标阶段”统一映射 unmarked
    fallback = build_mixcut_draft(
        {
            "structure_segments": [],
            "shots": [
                {"index": 1, "segment_index": 0, "start_sec": 0, "end_sec": 2},
                {"index": 2, "segment_index": 1, "start_sec": 2, "end_sec": 5},
            ],
        },
        report_id="rep-y",
        item_id="it-y",
        title="兜底",
    )
    assert [s["source_label"] for s in fallback["segments"]] == ["段落 1", "段落 2"]
    assert all(s["source_stage"] == "unmarked" for s in fallback["segments"])
    assert [s["clip_duration_sec"] for s in fallback["segments"]] == [2.0, 3.0]

    with pytest.raises(ValueError, match="没有可用于生成框架"):
        build_mixcut_draft({}, report_id="r", item_id="i", title="t")


def test_framework_schema_accepts_old_and_new_fields() -> None:
    from modules.mixcut.frameworks import (
        MixcutFrameworkConfig,
        as_framework_config,
        as_order_config,
        load_framework_config,
    )

    old = {
        "schemaVersion": 2,
        "segments": [{"key": "s_1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {},
        "settings": {},
        "dedupe": {},
    }
    parsed_old = load_framework_config(old)
    assert parsed_old.segments[0].visual_requirement == ""
    assert parsed_old.source_report_id == "" and parsed_old.source_title == ""

    new = MixcutFrameworkConfig.model_validate(
        {
            "schemaVersion": 2,
            "segments": [
                {
                    "key": "s_1",
                    "categoryId": "cat_front",
                    "tagIds": [],
                    "clipDurationSec": 4.0,
                    "visualRequirement": "近景开灯特写",
                }
            ],
            "limits": {"assetMaxUsesPerOrder": 3},
            "sourceReportId": "rep-123",
            "sourceTitle": "参考视频",
        }
    )
    assert new.segments[0].visual_requirement == "近景开灯特写"
    assert new.limits.asset_max_uses_per_order == 3
    assert new.source_report_id == "rep-123" and new.source_title == "参考视频"

    order_config = as_order_config(new)
    assert order_config.segments[0].visual_requirement == "近景开灯特写"
    round_trip = as_framework_config(order_config)
    assert round_trip.segments[0].visual_requirement == "近景开灯特写"
    assert round_trip.segments[0].clip_duration_sec == 4.0


def _seed_report(report_id: str, item_id: str, *, status: str = "succeeded") -> None:
    from modules.teardown.models import TeardownItem, TeardownReport

    async def run() -> None:
        async with get_session_factory()() as session:
            if await session.get(TeardownItem, item_id) is None:
                session.add(
                    TeardownItem(
                        id=item_id,
                        owner_id="",
                        title="报告来源视频",
                        duration_sec=12.0,
                        storage_key="teardown/uploads/" + item_id + ".mp4",
                        cover_seed="seed",
                        import_status="ready",
                    )
                )
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="模板",
                    template_snapshot={},
                    status=status,
                    stage="done",
                    result=_result() if status == "succeeded" else None,
                    warnings=[],
                )
            )
            await session.commit()

    asyncio.run(run())


def _cleanup_report(report_id: str, item_id: str) -> None:
    from modules.teardown.models import TeardownItem, TeardownReport

    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    asyncio.run(run())


def _report_result(report_id: str) -> Any:
    async def run() -> Any:
        from modules.teardown.models import TeardownReport

        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, report_id)
            return row.result if row is not None else None

    return asyncio.run(run())


def test_mixcut_draft_api_and_save_framework_does_not_modify_report(
    client: TestClient, api: str
) -> None:
    item_id = "tdmixdraftitem00000000000001"
    report_id = "tdmixdraftreport000000000001"
    failed_report = "tdmixdraftreport000000000002"
    _seed_report(report_id, item_id)
    _seed_report(failed_report, item_id, status="failed")
    framework_ids: list[str] = []
    try:
        before = _report_result(report_id)
        resp = client.get(api + f"/teardown/reports/{report_id}/mixcut-draft")
        assert resp.status_code == 200, resp.text
        draft = resp.json()["data"]
        assert draft["sourceReportId"] == report_id
        assert draft["sourceItemId"] == item_id
        assert draft["sourceTitle"] == "报告来源视频"
        assert draft["name"] == "报告来源视频 · 混剪框架草稿"
        assert len(draft["segments"]) == 2
        assert draft["segments"][0]["categoryId"] == ""
        assert draft["segments"][0]["tagIds"] == []
        assert draft["segments"][0]["clipDurationSec"] == 4.0
        assert "画面：近景" in draft["segments"][0]["visualRequirement"]
        assert draft["segments"][0]["sourceLabel"] == "开头钩子"
        assert draft["segments"][0]["sourceStage"] == "opening"
        assert draft["segments"][0]["sourceFunctionTags"] == ["产品展示", "效果对比"]
        assert draft["limits"] == {"assetMaxUsesPerOrder": 0, "cutMaxDurationSec": None}

        # 只读接口：报告结果没有变化，也没有创建任何框架
        assert _report_result(report_id) == before

        assert client.get(api + "/teardown/reports/nope/mixcut-draft").status_code == 404
        failed_resp = client.get(api + f"/teardown/reports/{failed_report}/mixcut-draft")
        assert failed_resp.status_code == 400
        assert "只有已完成的拆解报告" in failed_resp.json()["message"]

        taxonomy = client.get(api + "/mixcut/taxonomy").json()["data"]
        assert taxonomy["categories"], "测试库应已内置混剪类别"
        category = taxonomy["categories"][0]
        cat_id = category["id"]
        cat_tags = [t["id"] for t in taxonomy["tags"] if t["categoryId"] == cat_id][:1]
        segments = []
        for seg in draft["segments"]:
            segments.append(
                {
                    "key": seg["key"],
                    "categoryId": cat_id,
                    "tagIds": cat_tags if seg["key"] == "s_1" else [],
                    "clipDurationSec": seg["clipDurationSec"],
                    "visualRequirement": seg["visualRequirement"],
                }
            )
        config = {
            "schemaVersion": 2,
            "segments": segments,
            "limits": {"assetMaxUsesPerOrder": 2, "cutMaxDurationSec": None},
            "settings": {},
            "dedupe": {"visualLevel": "none", "voiceover": "off"},
            "sourceReportId": draft["sourceReportId"],
            "sourceTitle": draft["sourceTitle"],
        }
        saved = client.post(
            api + "/mixcut/frameworks", json={"name": draft["name"], "config": config}
        )
        assert saved.status_code == 201, saved.text
        saved_data = saved.json()["data"]
        framework_ids.append(saved_data["id"])
        out_config = saved_data["config"]
        assert out_config["sourceReportId"] == report_id
        assert out_config["sourceTitle"] == "报告来源视频"
        assert out_config["segments"][0]["visualRequirement"] == segments[0]["visualRequirement"]
        assert out_config["segments"][0]["categoryId"] == cat_id
        assert out_config["segments"][0]["clipDurationSec"] == 4.0
        assert out_config["limits"]["assetMaxUsesPerOrder"] == 2

        # 再次保存是新建另一份框架，不覆盖旧框架，也不修改报告
        saved2 = client.post(
            api + "/mixcut/frameworks",
            json={"name": draft["name"] + " 2", "config": config},
        )
        assert saved2.status_code == 201, saved2.text
        framework_ids.append(saved2.json()["data"]["id"])
        assert framework_ids[0] != framework_ids[1]
        listed = client.get(api + "/mixcut/frameworks").json()["data"]
        listed_ids = {f["id"] for f in listed}
        assert set(framework_ids) <= listed_ids
        assert _report_result(report_id) == before
    finally:
        for fid in framework_ids:
            client.delete(api + f"/mixcut/frameworks/{fid}")
        _cleanup_report(report_id, item_id)
        _cleanup_report(failed_report, item_id)
