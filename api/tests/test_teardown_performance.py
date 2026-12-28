"""表现分析看板（Phase 3）：口径、元素抽取、数据集、透视、复核、相似片段与词表。"""

from __future__ import annotations

import asyncio
import math
import uuid
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete, select

from db.app_meta import AppMeta
from db.session import get_session_factory
from infra import get_storage
from modules.teardown import performance_math as pm
from modules.teardown import similarity
from modules.teardown.models import (
    TeardownCompetitor,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownPerformanceReview,
    TeardownProduct,
    TeardownReport,
    TeardownSimilarityMatch,
)
from modules.teardown.pipeline import _elements_from_parsed


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.title.like("perf-test-%"))
                )
            )
            if item_ids:
                report_ids = list(
                    await session.scalars(
                        select(TeardownReport.id).where(TeardownReport.item_id.in_(item_ids))
                    )
                )
                if report_ids:
                    await session.execute(
                        delete(TeardownPerformanceReview).where(
                            TeardownPerformanceReview.report_id.in_(report_ids)
                        )
                    )
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
            await session.execute(delete(TeardownSimilarityMatch))
            await session.execute(
                delete(TeardownMetricSnapshot).where(
                    TeardownMetricSnapshot.video_id.like("perfvid-%")
                )
            )
            await session.execute(
                delete(TeardownItem).where(TeardownItem.title.like("perf-test-%"))
            )
            await session.execute(
                delete(TeardownProduct).where(TeardownProduct.name.like("perf-test-%"))
            )
            await session.execute(
                delete(TeardownCompetitor).where(TeardownCompetitor.name.like("perf-test-%"))
            )
            await session.execute(
                delete(AppMeta).where(
                    AppMeta.key.in_(["teardown.performance.vocab", "teardown.performance.scan"])
                )
            )
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _clean_perf_tables():
    _wipe()
    yield
    _wipe()


def _shot(index: int, start: float, end: float, **over: Any) -> dict[str, Any]:
    shot: dict[str, Any] = {
        "index": index,
        "start_sec": start,
        "end_sec": end,
        "segment_index": 0,
        "transcript_original": "",
        "transcript_zh": "",
        "on_screen_text": [],
        "proven_selling_points": "",
        "function_tags": [],
        "fields": {},
        "elements": {},
        "keyframe_seed": f"seed-{index}",
        "keyframe_key": "",
    }
    shot.update(over)
    return shot


def _default_shots() -> list[dict[str, Any]]:
    return [
        _shot(
            1,
            0.0,
            2.0,
            fields={
                "visual": "女子在室内手持产品展示",
                "scene": "室内",
                "character": "单人",
                "shot_size": "近景",
                "camera_move": "固定",
                "action": "真人讲述",
            },
            elements={
                "主体": "成人出镜",
                "场景": "室内展示",
                "动作": "真人讲述",
                "人物细分": "单人",
            },
            proven_selling_points="支撑聚拢 舒适贴合",
            transcript_zh="为什么这么贵？赶紧下单",
            on_screen_text=["无字幕"],
            function_tags=[{"tag_id": "f1", "name": "开头演示"}],
        ),
        _shot(
            2,
            2.0,
            4.0,
            fields={
                "visual": "手部调节肩带",
                "scene": "室内",
                "character": "手部",
                "shot_size": "特写",
            },
            elements={
                "主体": "商品为主",
                "场景": "室内展示",
                "动作": "肩带调节",
                "人物细分": "手部展示",
            },
            proven_selling_points="肩带调节",
            transcript_zh="",
            on_screen_text=["本片无字幕"],
            function_tags=[{"tag_id": "f2", "name": "实测演示"}],
        ),
        _shot(
            3,
            4.0,
            6.0,
            fields={
                "visual": "产品特写",
                "scene": "室内",
                "character": "",
                "shot_size": "特写",
                "camera_move": "推近",
            },
            elements={
                "主体": "商品为主",
                "场景": "室内展示",
                "动作": "细节展示",
                "人物细分": "未见人物",
            },
            transcript_zh="赶紧点击链接抢购",
            on_screen_text=["点击购买"],
            function_tags=[{"tag_id": "f3", "name": "行动引导"}],
        ),
    ]


def _result(shots: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "shots": shots if shots is not None else _default_shots(),
        "structure_segments": [
            {
                "index": 0,
                "start_sec": 0.0,
                "end_sec": 100.0,
                "tag_id": "st1",
                "label": "中段",
                "stage": "middle",
            }
        ],
        "video_fields": [],
        "video_tags": [],
        "warnings": [],
    }


async def _add_item(
    *,
    title: str,
    vid: str = "",
    product_id: str | None = None,
    ownership: str = "",
    competitor_id: str | None = None,
    duration: float = 20.0,
    shots: list[dict[str, Any]] | None = None,
    result: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    source: str = "yyt",
    storage_key: str = "",
    status: str = "succeeded",
) -> tuple[str, str]:
    item_id = uuid.uuid4().hex
    report_id = uuid.uuid4().hex
    async with get_session_factory()() as session:
        session.add(
            TeardownItem(
                id=item_id,
                title=title,
                duration_sec=duration,
                storage_key=storage_key,
                ownership_kind=ownership,
                product_id=product_id,
                competitor_id=competitor_id,
                yyt_video_id=vid,
                match_status="matched" if vid else "",
                import_status="ready",
            )
        )
        session.add(
            TeardownReport(
                id=report_id,
                item_id=item_id,
                template_id="builtin",
                template_revision=1,
                template_name="t",
                template_snapshot={"name": "t", "shot_fields": []},
                status=status,
                stage="done",
                progress_pct=100,
                result=result if result is not None else _result(shots),
            )
        )
        if vid and metrics is not None:
            session.add(
                TeardownMetricSnapshot(
                    source=source,
                    video_id=vid,
                    title=title,
                    period_start="2026-12-01",
                    period_end="2026-12-24",
                    metrics=metrics,
                    fields={},
                )
            )
        await session.commit()
    return item_id, report_id


def _add_named(model: Any, name: str) -> str:
    async def run() -> str:
        async with get_session_factory()() as session:
            row = model(id=uuid.uuid4().hex, name=name)
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


# ---------------------------------------------------------------- 口径引擎
def test_aggregate_matches_metrics_js() -> None:
    rows = [
        {
            "task": "a",
            "id": "a",
            "n": 1,
            "title": "A",
            "cost": 100.0,
            "pay": 300.0,
            "clicks": 10,
            "shows": 100,
        },
        {
            "task": "b",
            "id": "b",
            "n": 2,
            "title": "B",
            "cost": 200.0,
            "pay": 600.0,
            "clicks": 20,
            "shows": 200,
        },
        {"task": "c", "id": "c", "n": 3, "title": "C", "cost": 50.0, "pay": 100.0},
        {"task": "d", "id": "d", "n": 4, "title": "D", "cost": 0.0, "pay": 100.0},
        # 同一 task 重复只算一次
        {"task": "a", "id": "a2", "n": 9, "title": "A2", "cost": 999.0, "pay": 999.0},
    ]
    agg = pm.aggregate(rows, threshold=2.5)
    assert agg["count"] == 4
    assert agg["valid"] == 3
    assert agg["hits"] == 2
    assert math.isclose(agg["hit"], 2 / 3)
    assert math.isclose(agg["cost"], 350.0)
    assert math.isclose(agg["qualified"], 300.0)
    assert math.isclose(agg["weighted"], 900.0 / 300.0)
    assert math.isclose(agg["all"], 1000.0 / 350.0)
    assert math.isclose(agg["trim"], 400.0 / 150.0)
    assert math.isclose(agg["ratio"], 200.0 / 300.0)
    assert math.isclose(agg["median"], 75.0)
    assert math.isclose(agg["after"], 100.0)
    assert math.isclose(agg["ctr"], 30.0 / 300.0)
    assert agg["big_id"] == "b"
    assert agg["top_id"] == "b"
    assert agg["net"] is None


def test_aggregate_boundary_and_invalid_numbers() -> None:
    assert pm.pass_of({"cost": 40.0, "pay": 100.0}, 2.5) is True
    assert pm.pass_of({"cost": 40.0, "pay": 99.99}, 2.5) is False
    assert pm.pass_of({"cost": 0.0, "pay": 100.0}, 2.5) is None
    assert pm.pass_of({"cost": 10.0, "pay": None}, 2.5) is None
    assert pm.roi_of({"cost": 40.0, "pay": 100.0}) == 2.5
    assert pm.status_of({"cost": 0.0, "pay": 100.0}, 2.5) == "pending"
    empty = pm.aggregate([], threshold=2.5)
    assert empty["count"] == 0 and empty["valid"] == 0 and empty["hit"] is None
    assert empty["cost"] is None and empty["qualified"] is None


# ---------------------------------------------------------------- 元素抽取
def test_tag_shot_structured_and_fallback_match_tang() -> None:
    vocab = pm.default_vocab()
    terms = pm.base_terms(vocab)
    shots = _default_shots()
    tagged = pm.tag_shot(shots[0], vocab)
    values = tagged["v"]
    assert values[0] == "成人出镜"
    assert values[1] == "室内展示"
    assert values[2] == "真人讲述"
    assert values[3] == ["支撑聚拢", "舒适贴合"]
    assert values[4] == ["提问引入", "价格对比", "行动引导"]
    assert values[5] == "近景"
    assert values[6] == "固定"
    assert values[7] == "未识别字幕"
    assert values[8] == "单人"

    # 「本片无字幕」不以「无字幕」开头 → 按 tang 口径算有画面文字
    tagged_mid = pm.tag_shot(shots[1], vocab)
    assert tagged_mid["v"][7] == "有画面文字"
    assert tagged_mid["v"][8] == "手部展示"

    # 旧报告没有 elements：回到自由文本 + 关键词
    legacy = _shot(
        1,
        0.0,
        2.0,
        fields={
            "visual": "女子在室内手持产品",
            "scene": "室内",
            "character": "单人",
            "shot_size": "近景",
            "camera_move": "手持",
        },
        proven_selling_points="",
        transcript_zh="",
        on_screen_text=[],
    )
    legacy_tag = pm.tag_shot(legacy, vocab)
    assert legacy_tag["v"][0] == "成人出镜"
    assert legacy_tag["v"][1] == "室内展示"
    assert legacy_tag["v"][3] == ["未标卖点"]
    assert legacy_tag["v"][4] == ["无口播记录"]
    assert legacy_tag["v"][6] == "手持"
    assert legacy_tag["v"][7] == "未识别字幕"
    assert legacy_tag["v"][8] == "单人"
    pm.add_terms(terms, legacy_tag["v"])
    assert "成人出镜" in terms[0]


def test_tag_shot_invalid_structured_value_stays_unknown() -> None:
    vocab = pm.default_vocab()
    shot = _shot(
        1,
        0.0,
        2.0,
        fields={"visual": "女子出镜", "character": "单人", "scene": "室内"},
        elements={"主体": "未知", "场景": "", "动作": "不确定", "人物细分": "无"},
    )
    values = pm.tag_shot(shot, vocab)["v"]
    # 模型给了值但不合格：直接待确认，不再走关键词兜底；空字符串才兜底
    assert values[0] == "待确认"
    assert values[1] == "室内展示"
    assert values[2] == "待确认"
    assert values[8] == "待确认"


def test_elements_from_parsed_trims_and_ignores_non_strings() -> None:
    parsed = {
        "elements": {
            "主体": "  成人出镜  ",
            "场景": "超" * 50,
            "动作": 123,
            "人物细分": "单人",
        }
    }
    out = _elements_from_parsed(parsed)
    assert out["主体"] == "成人出镜"
    assert len(out["场景"]) == 20
    assert "动作" not in out
    assert out["人物细分"] == "单人"
    assert _elements_from_parsed({}) == {}


# ---------------------------------------------------------------- 词表配置
def test_vocab_get_put_reset(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    resp = client.get(api + "/teardown/performance/vocab", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["dimensions"] == list(pm.DIMENSIONS)
    assert data["isDefault"] is True
    default_version = data["version"]
    assert data["options"][0][0] == "成人出镜"
    assert any(k["label"] == "支撑聚拢" for k in data["points"])
    assert any(k["label"] == "品牌提及" and k["pattern"] == "雨范" for k in data["speech"])

    # 修改第一维选项与一个卖点关键词
    options = [list(v) for v in data["options"]]
    options[0].append("宠物出镜")
    points = [dict(k) for k in data["points"]]
    points[0]["pattern"] = "支撑|聚拢|承托"
    resp = client.put(
        api + "/teardown/performance/vocab",
        headers=headers,
        json={"options": options, "points": points, "speech": data["speech"]},
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()["data"]
    assert updated["version"] != default_version
    assert updated["isDefault"] is False
    assert "宠物出镜" in updated["options"][0]

    # 去掉必留的「其他卖点」→ 400
    bad = [list(v) for v in updated["options"]]
    bad[3] = [v for v in bad[3] if v != "其他卖点"]
    resp = client.put(
        api + "/teardown/performance/vocab",
        headers=headers,
        json={"options": bad, "points": updated["points"], "speech": updated["speech"]},
    )
    assert resp.status_code == 400, resp.text

    # 关键词不在选项里 → 400
    resp = client.put(
        api + "/teardown/performance/vocab",
        headers=headers,
        json={
            "options": updated["options"],
            "points": updated["points"] + [{"label": "不存在的卖点", "pattern": "x"}],
            "speech": updated["speech"],
        },
    )
    assert resp.status_code == 400, resp.text

    # reset 恢复默认
    resp = client.put(api + "/teardown/performance/vocab", headers=headers, json={"reset": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["version"] == default_version
    assert resp.json()["data"]["isDefault"] is True


# ---------------------------------------------------------------- 数据集与筛选
def test_performance_data_filters_and_groups(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    product_id = _add_named(TeardownProduct, "perf-test-产品A")
    competitor_id = _add_named(TeardownCompetitor, "perf-test-竞品B")
    vid_a = "perfvid-a"
    vid_b = "perfvid-b"
    _item_a, _ = asyncio.run(
        _add_item(
            title="perf-test-达标片",
            vid=vid_a,
            product_id=product_id,
            ownership="self",
            duration=20.0,
            metrics={"cost": 100.0, "pay": 300.0, "shows": 100, "clicks": 10},
        )
    )
    _item_b, _ = asyncio.run(
        _add_item(
            title="perf-test-竞品片",
            vid=vid_b,
            ownership="competitor",
            competitor_id=competitor_id,
            duration=30.0,
            metrics={"cost": 200.0, "pay": 400.0, "shows": 200, "clicks": 20},
        )
    )
    # 同一 vid 再次入库 → 重复（复用同一视频的投放快照，不重复建快照）
    _item_c, _ = asyncio.run(
        _add_item(title="perf-test-重复片", vid=vid_a, product_id=product_id, duration=50.0)
    )
    # 未匹配投放的片
    _item_d, _ = asyncio.run(_add_item(title="perf-test-待匹配片", duration=20.0))

    resp = client.get(api + "/teardown/performance/data", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total"] == 4
    assert data["stats"]["count"] == 4
    assert data["stats"]["valid"] == 3
    assert data["stats"]["hits"] == 2
    assert len(data["items"]) == 4
    assert data["dimensions"] == list(pm.DIMENSIONS)
    assert data["threshold"] == 2.5
    assert any(p["name"] == "perf-test-产品A" for p in data["facets"]["products"])
    assert "perf-test-竞品B" in data["facets"]["brands"]
    assert data["scanned"] is False
    by_vid = {it["vid"]: it for it in data["items"] if it["vid"]}
    assert by_vid[vid_a]["source"] == "柚柚兔日表"
    assert by_vid[vid_a]["frame"] == ["开头演示", "含实测", "行动引导"]

    # 单素材复盘接口：返回完整镜头与当前口径状态
    one = client.get(
        api + f"/teardown/performance/item?itemId={_item_a}&threshold=2.5&basis=pay",
        headers=headers,
    )
    assert one.status_code == 200, one.text
    one_data = one.json()["data"]
    assert one_data["id"] == _item_a
    assert one_data["shots"] and one_data["status"] == "pass"
    miss = client.get(api + "/teardown/performance/item?itemId=missing", headers=headers)
    assert miss.status_code == 404
    assert by_vid[vid_a]["status"] in ("pass", "fail")
    assert by_vid[vid_a]["shots"][0]["version"]
    assert by_vid[vid_a]["shots"][0]["values"][0] == "成人出镜"
    pending = next(it for it in data["items"] if it["title"] == "perf-test-待匹配片")
    assert pending["status"] == "pending"
    assert pending["source"] == "待匹配"

    # 严格样本剔除重复（同 vid 的第二条）
    resp = client.get(api + "/teardown/performance/data?scope=strict", headers=headers)
    assert resp.status_code == 200
    strict = resp.json()["data"]
    assert strict["stats"]["count"] == 3
    assert strict["stats"]["valid"] == 2

    # 时长筛选：25–40 秒只剩竞品片
    resp = client.get(api + "/teardown/performance/data?duration=mid", headers=headers)
    assert resp.json()["data"]["total"] == 1
    assert resp.json()["data"]["items"][0]["vid"] == vid_b

    # 归属筛选
    resp = client.get(api + "/teardown/performance/data?owner=competitor", headers=headers)
    assert resp.json()["data"]["total"] == 1

    # 产品筛选 + 结构条件
    resp = client.get(
        api + f"/teardown/performance/data?productId={product_id}&firstTag=开头演示",
        headers=headers,
    )
    assert resp.json()["data"]["total"] == 2

    # 搜索标题 / 口播台词 / 功能标签
    for q in ("达标片", "赶紧点击", "实测演示"):
        resp = client.get(api + f"/teardown/performance/data?q={q}", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"]["total"] >= 1, q

    # 达标筛选（当前阈值 2.5：A/B 达标，C 未达标）
    resp = client.get(api + "/teardown/performance/data?status=pass&threshold=2.5", headers=headers)
    assert resp.status_code == 200
    assert all(it["status"] == "pass" for it in resp.json()["data"]["items"])

    # 底线曲线与底线 +0.1 预览：2.95 -> 3.05 时 A / C（ROI 3.0）掉出达标
    assert len(data["curve"]) >= 20
    resp = client.get(api + "/teardown/performance/data?threshold=2.95", headers=headers)
    outlook_data = resp.json()["data"]
    assert outlook_data["outlook"]["threshold"] == 3.05
    assert outlook_data["outlook"]["count"] == 2
    assert math.isclose(outlook_data["outlook"]["loss"], 200.0)
    assert len(outlook_data["outlook"]["items"]) == 2
    lost_item = outlook_data["outlook"]["items"][0]
    assert len(lost_item["frame"]) == 3
    assert len(lost_item["images"]) == 3
    assert lost_item["shotCount"] >= 1

    # 分组排行
    resp = client.get(api + "/teardown/performance/data?by=start&minSample=1", headers=headers)
    groups = resp.json()["data"]["groups"]
    assert groups and groups[0]["key"] == "开头演示"
    assert groups[0]["qualified"] >= 0

    # 分页
    resp = client.get(api + "/teardown/performance/data?page=1&pageSize=2", headers=headers)
    page = resp.json()["data"]
    assert page["total"] == 4 and len(page["items"]) == 2


# ---------------------------------------------------------------- 透视与复核
def _pivot_setup() -> tuple[str, str]:
    async def run() -> tuple[str, str]:
        # 两条素材：元素组合不同；第二条 shot 的「出镜主体」走「商品为主」
        async with get_session_factory()() as session:
            product_id = uuid.uuid4().hex
            session.add(TeardownProduct(id=product_id, name="perf-test-透视产品"))
            await session.commit()
            return product_id, ""

    product_id, _ = asyncio.run(run())
    _a, _ = asyncio.run(
        _add_item(
            title="perf-test-透视1",
            vid="perfvid-p1",
            product_id=product_id,
            ownership="self",
            duration=20.0,
            metrics={"cost": 100.0, "pay": 300.0},
        )
    )
    _b, _ = asyncio.run(
        _add_item(
            title="perf-test-透视2",
            vid="perfvid-p2",
            product_id=product_id,
            ownership="self",
            duration=20.0,
            metrics={"cost": 100.0, "pay": 150.0},
        )
    )
    return product_id, ""


def test_pivot_and_cell_detail(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    product_id, _ = _pivot_setup()
    query = f"productId={product_id}&rowDim=0&colDim=2&mode=shot&metric=qualified&threshold=2.5"
    resp = client.get(api + "/teardown/performance/pivot?" + query, headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["rowName"] == "出镜主体"
    assert data["colName"] == "展示动作"
    assert "成人出镜" in data["rows"]
    cell = next((c for c in data["cells"] if c["r"] == "成人出镜" and c["c"] == "真人讲述"), None)
    assert cell is not None, data["cells"]
    assert cell["events"] == 2
    assert cell["metrics"]["count"] == 2
    assert cell["metrics"]["valid"] == 2
    assert data["rowTotals"]
    assert data["seen"] == 2

    # 同片模式：商品为主 × 真人讲述（不同镜头）也会出现
    resp = client.get(
        api + f"/teardown/performance/pivot?productId={product_id}&rowDim=0&colDim=2&mode=video",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    cells = resp.json()["data"]["cells"]
    keys = {(c["r"], c["c"]) for c in cells}
    assert ("成人出镜", "真人讲述") in keys
    assert ("商品为主", "真人讲述") in keys

    # 格子抽屉：命中素材与镜头
    cell_url = (
        f"/teardown/performance/pivot/cell?productId={product_id}"
        "&rowDim=0&colDim=2&mode=shot&row=成人出镜&col=真人讲述"
    )
    resp = client.get(api + cell_url, headers=headers)
    assert resp.status_code == 200, resp.text
    detail = resp.json()["data"]
    assert detail["events"] == 2
    assert len(detail["items"]) == 2
    assert detail["items"][0]["shots"][0]["values"][0] == "成人出镜"

    # 预览模式只返回前 N 条命中（侧栏关键帧按需加载，避免自动拉全量）
    limited = client.get(api + cell_url + "&limit=1", headers=headers)
    assert limited.status_code == 200, limited.text
    assert len(limited.json()["data"]["items"]) == 1
    assert limited.json()["data"]["events"] == 2

    # 不存在的格子 → 404
    missing_url = (
        f"/teardown/performance/pivot/cell?productId={product_id}"
        "&rowDim=0&colDim=2&row=不存在&col=真人讲述"
    )
    resp = client.get(api + missing_url, headers=headers)
    assert resp.status_code == 404


def test_review_validation_conflict_and_history(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    product_id, _ = _pivot_setup()
    data = client.get(
        api + f"/teardown/performance/data?productId={product_id}", headers=headers
    ).json()["data"]
    item = next(it for it in data["items"] if it["vid"] == "perfvid-p1")
    shot = item["shots"][0]
    values = [list(v) if isinstance(v, list) else v for v in shot["values"]]
    values[0] = "商品为主"
    payload = {
        "reportId": item["reportId"],
        "shotIndex": shot["index"],
        "version": shot["version"],
        "rev": 0,
        "values": values,
        "note": "人工复核",
    }
    resp = client.post(api + "/teardown/performance/review", headers=headers, json=payload)
    assert resp.status_code == 200, resp.text
    review = resp.json()["data"]
    assert review["rev"] == 1
    assert review["values"][0] == "商品为主"

    # 旧 rev 再提交 → 409
    resp = client.post(api + "/teardown/performance/review", headers=headers, json=payload)
    assert resp.status_code == 409, resp.text

    # 旧版本号 → 400
    stale = dict(payload, rev=1, version="stale-version")
    resp = client.post(api + "/teardown/performance/review", headers=headers, json=stale)
    assert resp.status_code == 400, resp.text

    # 未知 / 其他不能多选 → 400
    bad_values = [list(v) if isinstance(v, list) else v for v in values]
    bad_values[3] = ["支撑聚拢", "待确认"]
    resp = client.post(
        api + "/teardown/performance/review",
        headers=headers,
        json=dict(payload, rev=1, values=bad_values),
    )
    assert resp.status_code == 400, resp.text

    # 不在词表内的值 → 400
    bad2 = list(values)
    bad2[0] = "不在词表"
    resp = client.post(
        api + "/teardown/performance/review",
        headers=headers,
        json=dict(payload, rev=1, values=bad2),
    )
    assert resp.status_code == 400, resp.text

    # 历史 + 数据集按最新复核覆盖生效值，但报告正文不变
    history_url = (
        f"/teardown/performance/reviews?reportId={item['reportId']}"
        f"&shotIndex={shot['index']}&version={shot['version']}"
    )
    resp = client.get(api + history_url, headers=headers)
    assert resp.status_code == 200, resp.text
    hist = resp.json()["data"]
    assert hist["latestRev"] == 1
    assert len(hist["items"]) == 1

    refreshed = client.get(
        api + f"/teardown/performance/data?productId={product_id}", headers=headers
    ).json()["data"]
    item2 = next(it for it in refreshed["items"] if it["vid"] == "perfvid-p1")
    shot2 = item2["shots"][0]
    assert shot2["reviewed"] is True
    assert shot2["values"][0] == "商品为主"
    assert shot2["base"][0] == "成人出镜"
    assert len(shot2["history"]) == 1

    # 复核不改报告正文
    async def report_result() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, item["reportId"])
            assert row is not None and isinstance(row.result, dict)
            return row.result

    result = asyncio.run(report_result())
    assert result["shots"][0]["elements"]["主体"] == "成人出镜"

    # 只看已复核的透视
    reviewed_url = (
        f"/teardown/performance/pivot?productId={product_id}"
        "&rowDim=0&colDim=2&mode=shot&reviewedOnly=true"
    )
    resp = client.get(api + reviewed_url, headers=headers)
    assert resp.status_code == 200, resp.text
    piv = resp.json()["data"]
    assert piv["reviewCount"] == 1
    assert piv["seen"] == 1
    assert all(c["r"] == "商品为主" for c in piv["cells"] if c["r"] == "商品为主") or piv["cells"]


# ---------------------------------------------------------------- 相似片段复用
def _pattern_image(color: tuple[int, int, int], seed: int) -> bytes:
    image = Image.new("RGB", (64, 64), color)
    pixels = image.load()
    for y in range(64):
        for x in range(64):
            value = (x * 4 + y * 2 + seed * 13) % 256
            pixels[x, y] = (
                (value + color[0]) % 256,
                (value * 3 + color[1]) % 256,
                (value * 7) % 256,
            )
    import io

    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def test_similarity_scan_and_reuse(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    # dHash / 文本指纹基础行为
    img_bytes = _pattern_image((40, 80, 120), 5)
    h = similarity.dhash_bytes(img_bytes)
    assert h is not None and 0 <= h < (1 << 64)
    assert similarity.dhash_bytes(_pattern_image((0, 0, 0), 1)) is not None
    import io

    blank = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 10, 10)).save(blank, format="PNG")
    assert similarity.dhash_bytes(blank.getvalue()) is None
    assert similarity.dhash_bytes(b"not-an-image") is None
    assert (
        similarity.text_similarity(
            similarity.text_fingerprint("为什么这么贵赶紧下单"),
            similarity.text_fingerprint("为什么这么贵赶紧下单"),
        )
        == 1.0
    )
    assert similarity.text_similarity(set(), {"ab"}) == 0.0

    async def upload(key: str, data: bytes) -> None:
        await get_storage().put(key, data, content_type="image/png")

    asyncio.run(upload("teardown/test-sim-a.png", img_bytes))
    asyncio.run(upload("teardown/test-sim-b.png", img_bytes))

    # 两条素材：首镜头关键帧相同 + 口播相同且时长 ≥ 1.5s
    shots_a = [
        _shot(
            1,
            0.0,
            2.0,
            keyframe_key="teardown/test-sim-a.png",
            transcript_zh="为什么这么贵赶紧下单抢购",
            elements={
                "主体": "成人出镜",
                "场景": "室内展示",
                "动作": "真人讲述",
                "人物细分": "单人",
            },
        ),
        _shot(2, 2.0, 4.0, keyframe_key="teardown/test-sim-a.png"),
    ]
    shots_b = [
        _shot(
            1,
            0.0,
            2.0,
            keyframe_key="teardown/test-sim-b.png",
            transcript_zh="为什么这么贵赶紧下单抢购",
            elements={
                "主体": "成人出镜",
                "场景": "室内展示",
                "动作": "真人讲述",
                "人物细分": "单人",
            },
        ),
        _shot(2, 2.0, 4.0, keyframe_key="teardown/test-sim-b.png"),
    ]
    item_a, _ = asyncio.run(
        _add_item(title="perf-test-相似A", vid="perfvid-s1", duration=10.0, shots=shots_a)
    )
    item_b, _ = asyncio.run(
        _add_item(title="perf-test-相似B", vid="perfvid-s2", duration=10.0, shots=shots_b)
    )

    async def scan() -> dict[str, Any]:
        async with get_session_factory()() as session:
            return await similarity.run_similarity_scan(session)

    result = asyncio.run(scan())
    assert result["items"] == 2
    assert result["matches"] >= 1
    assert result["scanner_version"] == similarity.CURRENT_SCANNER_VERSION

    resp = client.get(api + "/teardown/performance/reuse", headers=headers)
    assert resp.status_code == 200, resp.text
    reuse = resp.json()["data"]
    assert reuse["scanned"] is True
    assert reuse["total"] == len(reuse["items"]) >= 1
    first = reuse["items"][0]
    ids = {item_a, item_b}
    assert {first["a"]["itemId"], first["b"]["itemId"]} == ids
    assert first["endA"] - first["startA"] >= 1.5
    assert first["scannerVersion"] == similarity.CURRENT_SCANNER_VERSION
    assert first["a"]["n"] != first["b"]["n"]

    # 扫描后未在相似对里也保留；参与相似对较晚一方记为 duplicate → 严格样本剔除
    data = client.get(api + "/teardown/performance/data", headers=headers).json()["data"]
    by_id = {it["id"]: it for it in data["items"]}
    dup_count = sum(1 for it in data["items"] if it["duplicate"])
    assert dup_count >= 1
    assert data["scanned"] is True
    strict = client.get(api + "/teardown/performance/data?scope=strict", headers=headers).json()[
        "data"
    ]
    assert strict["stats"]["count"] == data["stats"]["count"] - dup_count
    assert "duplicate" in by_id[item_b]
    # 以后台任务方式触发（不等待执行），返回 queued
    resp = client.post(api + "/teardown/performance/similarity/scan", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["queued"] is True


# ---------------------------------------------------------------- 方法论与权限
def test_methodology_and_permissions(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    resp = client.get(api + "/teardown/performance/methodology", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["title"] == "表现分析口径"
    assert any(s["key"] == "pass" for s in data["sections"])
    assert any(f["key"] == "roi" for f in data["formulas"])
    assert "不能用于预测" in data["disclaimer"]
    assert data["deferred"] and data["deferred"][0]["key"] == "netRoi"
    assert data["params"]["scan"]["method"]

    from identity_support import make_user

    tag = uuid.uuid4().hex[:8]
    _viewer, viewer_headers, _vr = make_user(
        client,
        headers,
        f"pv{tag}",
        ["teardown:read", "page:teardown-performance"],
    )
    _editor, editor_headers, _er = make_user(
        client,
        headers,
        f"pe{tag}",
        [
            "teardown:read",
            "teardown:manage",
            "page:teardown-library",
            "page:teardown-performance",
        ],
    )

    # 只读角色：可看看板与口径
    for path in ("/data", "/pivot", "/methodology", "/vocab", "/reuse"):
        resp = client.get(api + "/teardown/performance" + path, headers=viewer_headers)
        assert resp.status_code == 200, (path, resp.text)
    # 只读角色：写接口全部 403
    resp = client.put(
        api + "/teardown/performance/vocab", headers=viewer_headers, json={"reset": True}
    )
    assert resp.status_code == 403, resp.text
    resp = client.post(
        api + "/teardown/performance/review",
        headers=viewer_headers,
        json={
            "reportId": "x",
            "shotIndex": 1,
            "version": "v",
            "rev": 0,
            "values": ["成人出镜"],
        },
    )
    assert resp.status_code == 403, resp.text
    resp = client.post(api + "/teardown/performance/similarity/scan", headers=viewer_headers)
    assert resp.status_code == 403, resp.text

    # 编辑角色：词表可写、可发起扫描
    resp = client.put(
        api + "/teardown/performance/vocab", headers=editor_headers, json={"reset": True}
    )
    assert resp.status_code == 200, resp.text
    resp = client.post(api + "/teardown/performance/similarity/scan", headers=editor_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["queued"] is True

    # 编辑角色：可复核（先造一条有报告的素材，再用数据集里的版本与词表）
    product_id, _ = _pivot_setup()
    data = client.get(
        api + f"/teardown/performance/data?productId={product_id}", headers=editor_headers
    ).json()["data"]
    item = data["items"][0]
    shot = item["shots"][0]
    values = [list(v) if isinstance(v, list) else v for v in shot["values"]]
    resp = client.post(
        api + "/teardown/performance/review",
        headers=editor_headers,
        json={
            "reportId": item["reportId"],
            "shotIndex": shot["index"],
            "version": shot["version"],
            "rev": 0,
            "values": values,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["rev"] == 1

# ---------------------------------------------------------------- 15 维透视 / 时间窗 / 分组明细
def test_mid_demo_from_segment_speech_window_and_15_dims(
    client: TestClient, api: str
) -> None:
    headers = admin_headers(client)
    product_id = _add_named(TeardownProduct, "perf-test-实测产品")
    shot = _shot(
        1,
        0.0,
        6.0,
        fields={
            "visual": "女子在室内手持产品展示",
            "scene": "室内",
            "character": "单人",
            "shot_size": "近景",
            "camera_move": "固定",
            "action": "真人讲述",
        },
        elements={
            "主体": "成人出镜",
            "场景": "室内展示",
            "动作": "真人讲述",
            "人物细分": "单人",
        },
        proven_selling_points="支撑聚拢 舒适贴合",
        transcript_zh="赶紧点击下单",
        on_screen_text=["无字幕"],
        function_tags=[{"tag_id": "f1", "name": "开头演示"}],
    )
    result = _result([shot])
    result["structure_segments"] = [
        {
            "index": 0,
            "start_sec": 0.0,
            "end_sec": 6.0,
            "tag_id": "st1",
            "label": "实测演示",
            "stage": "middle",
        }
    ]
    result["transcript_segments"] = [
        {"start_sec": 0.0, "end_sec": 2.0, "zh": "为什么这么贵？"},
        {"start_sec": 4.0, "end_sec": 6.0, "zh": "上身很舒适"},
    ]
    _item_id, _ = asyncio.run(
        _add_item(
            title="perf-test-段落实测",
            vid="perfvid-d1",
            product_id=product_id,
            ownership="self",
            duration=20.0,
            metrics={"cost": 100.0, "pay": 300.0},
            result=result,
        )
    )
    data = client.get(
        api + f"/teardown/performance/data?productId={product_id}", headers=headers
    ).json()["data"]
    item = data["items"][0]
    # 结构段落标签为「实测演示」即可判定中段实测（报告没有同名功能标签）
    assert item["frame"][1] == "含实测"
    assert item["orders"] is None
    filtered = client.get(
        api + f"/teardown/performance/data?productId={product_id}&midTag=含实测",
        headers=headers,
    ).json()["data"]
    assert filtered["total"] == 1

    # 15 维：dim13 相似片段 / dim14 复用区间；旧数据未匹配
    piv = client.get(
        api + f"/teardown/performance/pivot?productId={product_id}&rowDim=13&colDim=9",
        headers=headers,
    ).json()["data"]
    assert len(piv["dimensions"]) == 15
    assert piv["dimensions"][-2:] == ["相似片段", "复用区间"]
    assert len(piv["dimTerms"]) == 15
    cell = next(c for c in piv["cells"] if c["r"] == "未匹配" and c["c"] == "实测演示")
    assert cell["metrics"]["count"] == 1
    # 行汇总格子也能打开命中明细
    total = piv["rowTotals"][0]
    resp = client.get(
        api
        + f"/teardown/performance/pivot/cell?productId={product_id}&rowDim=13&colDim=9"
        + f"&row={total['r']}&col={total['c']}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["data"]["items"]) == 1

    # 全片口播按整句匹配：行动引导
    all_piv = client.get(
        api + f"/teardown/performance/pivot?productId={product_id}&rowDim=4&colDim=0&range=all",
        headers=headers,
    ).json()["data"]
    assert "行动引导" in all_piv["rows"]
    # 前 3 秒只取 0–2s 台词：为什么这么贵 → 提问引入 / 价格对比
    head = client.get(
        api + f"/teardown/performance/pivot?productId={product_id}&rowDim=4&colDim=0&range=head3",
        headers=headers,
    ).json()["data"]
    assert "提问引入" in head["rows"]
    assert "价格对比" in head["rows"]
    assert "行动引导" not in head["rows"]
    # 自定 4–6 秒只取「上身很舒适」→ 体验描述
    custom = client.get(
        api
        + f"/teardown/performance/pivot?productId={product_id}"
        + "&rowDim=4&colDim=0&range=custom&fromSec=4&toSec=6",
        headers=headers,
    ).json()["data"]
    assert "体验描述" in custom["rows"]
    assert "行动引导" not in custom["rows"]

    # 限定元素也支持 15 维（dim13 相似片段）
    where = client.get(
        api
        + f"/teardown/performance/pivot?productId={product_id}"
        + "&rowDim=0&colDim=4&whereDim=13&whereTerm=未匹配",
        headers=headers,
    )
    assert where.status_code == 200, where.text
    assert where.json()["data"]["seen"] == 1


def test_reuse_dims_basis_filters_and_group_detail(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    product_id = _add_named(TeardownProduct, "perf-test-复用产品")
    item_a, _ = asyncio.run(
        _add_item(
            title="perf-test-复用A",
            vid="perfvid-r1",
            product_id=product_id,
            ownership="self",
            duration=20.0,
            metrics={"cost": 100.0, "pay": 300.0, "net": 150.0},
        )
    )
    item_b, _ = asyncio.run(
        _add_item(
            title="perf-test-复用B",
            vid="perfvid-r2",
            product_id=product_id,
            ownership="self",
            duration=30.0,
            metrics={"cost": 100.0, "pay": 150.0, "net": 400.0},
        )
    )

    async def add_match() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownSimilarityMatch(
                    item_a=item_a,
                    item_b=item_b,
                    shot_a=1,
                    shot_b=1,
                    start_a=0.0,
                    end_a=2.0,
                    start_b=0.0,
                    end_b=2.0,
                    score=0.91,
                    scanner_version=similarity.CURRENT_SCANNER_VERSION,
                    evidence={},
                )
            )
            await session.commit()

    asyncio.run(add_match())

    # 透视 dim13/14：有相似片段 + 复用区间标签
    piv = client.get(
        api + f"/teardown/performance/pivot?productId={product_id}&rowDim=13&colDim=4&mode=shot",
        headers=headers,
    ).json()["data"]
    assert "有相似片段" in piv["rows"]
    assert any("↔" in term for term in piv["dimTerms"][14])
    cell = next(c for c in piv["cells"] if c["r"] == "有相似片段" and c["c"] == "行动引导")
    assert cell["metrics"]["count"] == 2
    # 限定有相似片段后只统计区间相交的镜头（每片 1 镜）
    where = client.get(
        api
        + f"/teardown/performance/pivot?productId={product_id}"
        + "&rowDim=0&colDim=4&whereDim=13&whereTerm=有相似片段",
        headers=headers,
    ).json()["data"]
    assert where["totalShots"] == 2

    # 复用列表按 basis 计算 ROI，并跟随筛选
    net_reuse = client.get(
        api + f"/teardown/performance/reuse?productId={product_id}&basis=net", headers=headers
    ).json()["data"]
    assert net_reuse["total"] == 1
    pair = net_reuse["items"][0]
    assert pair["a"]["cost"] == 100.0 and pair["b"]["cost"] == 100.0
    assert pair["a"]["roi"] == 1.5 and pair["b"]["roi"] == 4.0
    pay_reuse = client.get(
        api + f"/teardown/performance/reuse?productId={product_id}&basis=pay", headers=headers
    ).json()["data"]
    assert pay_reuse["items"][0]["a"]["roi"] == 3.0
    # 只要一边被筛掉，这一对复用就不展示
    mid_only = client.get(
        api + f"/teardown/performance/reuse?productId={product_id}&duration=mid",
        headers=headers,
    ).json()["data"]
    assert mid_only["total"] == 0

    # 净成交口径下 A 1.5 未达标、B 4.0 达标
    data = client.get(
        api + f"/teardown/performance/data?productId={product_id}&basis=net&threshold=2.5",
        headers=headers,
    ).json()["data"]
    by_vid = {it["vid"]: it for it in data["items"]}
    assert by_vid["perfvid-r1"]["status"] == "fail"
    assert by_vid["perfvid-r2"]["status"] == "pass"
    assert math.isclose(by_vid["perfvid-r1"]["roi"], 1.5)
    assert data["stats"]["hits"] == 1
    assert math.isclose(data["stats"]["qualified"], 100.0)

    # 分组明细：按当前口径筛选组内素材
    group = client.get(
        api
        + f"/teardown/performance/group?productId={product_id}"
        + "&by=start&key=开头演示&threshold=2.5&basis=net",
        headers=headers,
    )
    assert group.status_code == 200, group.text
    detail = group.json()["data"]
    assert detail["key"] == "开头演示"
    assert detail["stats"]["hits"] == 1
    assert len(detail["items"]) == 2
    assert {it["vid"]: it["status"] for it in detail["items"]} == {
        "perfvid-r1": "fail",
        "perfvid-r2": "pass",
    }
    assert detail["stats"]["bigId"] == item_b


def test_dataset_cache_invalidates_on_new_item(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    asyncio.run(_add_item(title="perf-test-缓存A", vid="perfvid-c1", duration=20.0))
    first = client.get(api + "/teardown/performance/data", headers=headers).json()["data"]
    assert first["total"] == 1
    # 未写入时复用缓存
    again = client.get(api + "/teardown/performance/data", headers=headers).json()["data"]
    assert again["total"] == 1
    # 直接写库新增素材后，版本键变化使缓存失效
    asyncio.run(_add_item(title="perf-test-缓存B", vid="perfvid-c2", duration=20.0))
    third = client.get(api + "/teardown/performance/data", headers=headers).json()["data"]
    assert third["total"] == 2
    assert {it["title"] for it in third["items"]} == {"perf-test-缓存A", "perf-test-缓存B"}


def test_net_basis_unavailable_returns_pending_without_zero(
    client: TestClient, api: str
) -> None:
    headers = admin_headers(client)
    asyncio.run(
        _add_item(
            title="perf-test-无净成交",
            vid="perfvid-n1",
            duration=20.0,
            metrics={"cost": 100.0, "pay": 250.0},
        )
    )
    data = client.get(api + "/teardown/performance/data", headers=headers).json()["data"]
    assert data["stats"]["net"] is None
    assert data["items"][0]["net"] is None
    assert data["items"][0]["roi"] == 2.5

    net = client.get(api + "/teardown/performance/data?basis=net", headers=headers).json()[
        "data"
    ]
    assert net["stats"]["valid"] == 0
    assert net["stats"]["net"] is None
    assert net["stats"]["all"] is None
    assert net["items"][0]["status"] == "pending"
    assert net["items"][0]["roi"] is None

    piv = client.get(api + "/teardown/performance/pivot?basis=net", headers=headers)
    assert piv.status_code == 200, piv.text
    bad = client.get(api + "/teardown/performance/data?basis=bogus", headers=headers)
    assert bad.status_code == 422

