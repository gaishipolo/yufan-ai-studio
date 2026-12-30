"""投放数据底座（Phase 1）：模板下载、Excel 兜底导入、yyt 拉取、视频匹配与手动关联。"""

from __future__ import annotations

import asyncio
import io
import uuid
from typing import Any
from urllib.parse import quote

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import delete, select

from core.exceptions import BadRequest
from db.session import get_session_factory
from infra import get_storage
from modules.teardown.metrics import (
    LINK_HEADER,
    parse_excel_workbook,
    validate_period,
)
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownItem,
    TeardownItemFeature,
    TeardownMetricSnapshot,
)
from modules.yyt import service as yyt_service
from modules.yyt.schema import MaterialRowOut, MaterialsOut


def _xlsx(sheets: list[tuple[str, list[list[Any]]]]) -> bytes:
    wb = Workbook()
    first = True
    for title, rows in sheets:
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        first = False
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _link(vid: str, host: str = "demo.douyoyo.com") -> str:
    return f"https://{host}/videoDetails?key={vid}"


def _wipe_metrics_data() -> None:
    """本文件每个用例结束后清掉投放相关表，避免互相污染。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            for model in (
                TeardownBatchEvent,
                TeardownBatchItem,
                TeardownMetricSnapshot,
                TeardownBatch,
            ):
                await session.execute(delete(model))
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.title.like("metrics-test-%"))
                )
            )
            if item_ids:
                await session.execute(
                    delete(TeardownItemFeature).where(
                        TeardownItemFeature.item_id.in_(item_ids)
                    )
                )
            await session.execute(
                delete(TeardownItem).where(TeardownItem.title.like("metrics-test-%"))
            )
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _clean_metrics_tables():
    _wipe_metrics_data()
    yield
    _wipe_metrics_data()


def _add_item(item_id: str, title: str, source_meta: dict[str, Any] | None = None) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title=title,
                    duration_sec=10.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                    source_meta=source_meta or {},
                )
            )
            await session.commit()

    asyncio.run(run())


def _import_headers(file_name: str = "投放数据.xlsx", **extra: str) -> dict[str, str]:
    headers = {"X-File-Name": quote(file_name)}
    headers.update(extra)
    return headers


# ---------------------------------------------------------------- 模板与口径
def test_template_download_has_headers_and_net_roi_note(client: TestClient, api: str) -> None:
    resp = client.get(api + "/teardown/performance/metrics/template.xlsx")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "attachment" in resp.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(resp.content))
    try:
        assert wb.sheetnames == ["投放数据", "填写说明"]
        ws = wb["投放数据"]
        assert [c.value for c in ws[1]] == ["视频id", LINK_HEADER, "消耗", "视频名称"]
        notes = "\n".join(str(c.value or "") for c in wb["填写说明"]["A"])
        assert "净成交 ROI" in notes and "暂缓" in notes
        assert "视频id" in notes and "12000" in notes
    finally:
        wb.close()


def test_methodology_records_net_roi_deferral(client: TestClient, api: str) -> None:
    resp = client.get(api + "/teardown/performance/metrics/methodology")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    deferred = {item["key"]: item for item in data["deferred"]}
    assert "netRoi" in deferred
    net = deferred["netRoi"]
    assert net["status"] == "deferred"
    assert "净成交金额" in net["reason"] and "不臆造" in net["reason"]
    assert "Phase 3" in net["planned"]
    assert net["decidedAt"] == "2026-12-24"
    assert {s["key"] for s in data["sources"]} >= {"yyt", "excel", "page"}
    assert any("不进入达标率分母" in note for note in data["notes"])
    keys = {m["key"] for m in data["metrics"]}
    assert {"cost", "pay", "orders", "roi"} <= keys
    assert "netRoi" not in keys


# ---------------------------------------------------------------- Excel 解析
def test_parse_excel_aliases_multiple_sheets_and_limits() -> None:
    good = _xlsx(
        [
            ("说明", [["随便写写"], ["第二行"]]),
            (
                "投放数据",
                [
                    ["视频ID", "优优兔素材链接(详情页链接)", "总消耗", "视频名称"],
                    ["7123456789012345678", _link("7123456789012345678"), "12.5", "标题A"],
                ],
            ),
        ]
    )
    rows, items = parse_excel_workbook(good, False)
    assert len(rows) == 1 and rows[0]["excluded"] == ""
    assert rows[0]["fields"]["视频id"] == "7123456789012345678"
    assert list(items) == ["7123456789012345678"]

    multi_site = _xlsx(
        [
            (
                "投放数据",
                [
                    ["视频id", LINK_HEADER, "消耗"],
                    ["7000000000000000001", _link("7000000000000000001", "a.douyoyo.com"), 10],
                    ["7000000000000000002", _link("7000000000000000002", "b.douyoyo.com"), 20],
                ],
            )
        ]
    )
    with pytest.raises(BadRequest, match="多个柚柚兔站点"):
        parse_excel_workbook(multi_site, False)

    no_header = _xlsx([("Sheet1", [["a", "b"], [1, 2]])])
    with pytest.raises(BadRequest, match="请检查首行"):
        parse_excel_workbook(no_header, False)

    with pytest.raises(BadRequest, match="不是有效的"):
        parse_excel_workbook(b"not-a-zip", False)

    mismatch = _xlsx(
        [
            (
                "投放数据",
                [
                    ["视频id", LINK_HEADER, "消耗"],
                    ["7000000000000000003", _link("999"), 10],
                ],
            )
        ]
    )
    rows, items = parse_excel_workbook(mismatch, False)
    assert rows[0]["excluded"] == "视频 ID 与详情链接不匹配" and items == {}


def test_validate_period() -> None:
    assert validate_period("2026-12-01", "2026-12-07") == ("2026-12-01", "2026-12-07")
    assert validate_period("", "") == ("", "")
    with pytest.raises(BadRequest, match="YYYY-MM-DD"):
        validate_period("2026/12/01", "")
    with pytest.raises(BadRequest, match="不能晚于"):
        validate_period("2026-12-08", "2026-12-07")


# ---------------------------------------------------------------- Excel 导入接口
def test_import_excel_dedupes_items_keeps_observations_and_is_idempotent(
    client: TestClient, api: str
) -> None:
    vid_a = "7000000000000000001"
    vid_b = "7000000000000000002"
    vid_c = "7000000000000000003"
    payload = _xlsx(
        [
            (
                "投放数据",
                [
                    ["视频id", LINK_HEADER, "消耗", "视频名称", "成交金额"],
                    [vid_a, _link(vid_a), 100, f"metrics-test-A-{vid_a}", 250],
                    [vid_a, _link(vid_a), 50, f"metrics-test-A-{vid_a}", 100],
                    [vid_b, _link(vid_b), 0, f"metrics-test-B-{vid_b}", 0],
                    [vid_c, _link("123"), 30, f"metrics-test-C-{vid_c}", 60],
                ],
            )
        ]
    )
    headers = _import_headers(
        "雨范-投放-12月.xlsx",
        **{"X-Period-Start": "2026-12-01", "X-Period-End": "2026-12-07", "X-Include-Unspent": "0"},
    )
    resp = client.post(
        api + "/teardown/performance/metrics/import-excel", content=payload, headers=headers
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["source"] == "excel" and data["status"] == "pending"
    assert data["sourceRows"] == 4
    assert data["excludedCount"] == 1
    assert data["invalidCount"] == 1
    assert data["itemCount"] == 1
    assert data["plan"]["periodStart"] == "2026-12-01"
    assert data["plan"]["period"] == "2026-12-01 ~ 2026-12-07"
    assert data["rawKey"].startswith("teardown/metric-imports/")
    assert len(data["sourceSha256"]) == 64
    assert [i["videoId"] for i in data["items"]] == [vid_a]
    assert data["items"][0]["sourceRow"] == 2
    assert data["excludedTotal"] == 2
    batch_id = data["id"]

    # 同一视频两条观察行分别保留、不累加
    listed = client.get(api + f"/teardown/performance/metrics?batchId={batch_id}&pageSize=50")
    assert listed.status_code == 200, listed.text
    listing = listed.json()["data"]
    assert listing["total"] == 4
    rows_a = [x for x in listing["items"] if x["videoId"] == vid_a]
    assert len(rows_a) == 2
    assert sorted(round(x["metrics"]["cost"], 2) for x in rows_a) == [50.0, 100.0]
    assert sorted(round(x["metrics"]["roi"], 2) for x in rows_a) == [2.0, 2.5]

    # 原始表进了存储
    async def read_raw() -> bytes:
        return await get_storage().get(data["rawKey"])

    assert asyncio.run(read_raw()) == payload

    # 同内容 + 同区间重复导入 → 返回同一批次，不重复建批
    again = client.post(
        api + "/teardown/performance/metrics/import-excel", content=payload, headers=headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["id"] == batch_id
    batches = client.get(api + "/teardown/batches")
    assert batches.status_code == 200, batches.text
    assert [b["id"] for b in batches.json()["data"]].count(batch_id) == 1
    detail = client.get(api + f"/teardown/batches/{batch_id}")
    assert detail.status_code == 200 and detail.json()["data"]["excludedTotal"] == 2

    # 区间格式错误
    bad_headers = _import_headers(**{"X-Period-Start": "2026/12/01"})
    bad = client.post(
        api + "/teardown/performance/metrics/import-excel", content=payload, headers=bad_headers
    )
    assert bad.status_code == 400


def test_import_excel_include_unspent_and_bad_cost(client: TestClient, api: str) -> None:
    vid = "7000000000000000011"
    zero = _xlsx(
        [
            (
                "投放数据",
                [
                    ["视频id", LINK_HEADER, "消耗"],
                    [vid, _link(vid), 0],
                ],
            )
        ]
    )
    resp = client.post(
        api + "/teardown/performance/metrics/import-excel",
        content=zero,
        headers=_import_headers(**{"X-Include-Unspent": "1"}),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["excludedCount"] == 0 and data["itemCount"] == 1
    assert data["items"][0]["videoId"] == vid

    broken = _xlsx(
        [
            (
                "投放数据",
                [
                    ["视频id", LINK_HEADER, "消耗"],
                    ["7000000000000000012", _link("7000000000000000012"), "abc"],
                ],
            )
        ]
    )
    bad = client.post(
        api + "/teardown/performance/metrics/import-excel",
        content=broken,
        headers=_import_headers(),
    )
    assert bad.status_code == 400
    assert "消耗" in bad.text and "第 2 行" in bad.text


# ---------------------------------------------------------------- yyt 主路 + 匹配
def _material(
    video_id: str, *, cost: float = 100.0, pay: float = 250.0, roi: float = 2.5, title: str = ""
) -> MaterialRowOut:
    return MaterialRowOut(
        video_id=video_id,
        file_name=title or f"素材 {video_id}",
        author_name="投放一组",
        stat_cost=cost,
        pay_order_amount=pay,
        pay_order_count=3,
        roi=roi,
        show_count=1000,
        click_count=50,
    )


def test_pull_yyt_paging_upsert_prune_and_match(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    vid_1 = "7000000000000000021"
    vid_2 = "7000000000000000022"
    calls: list[int] = []
    state = {"mode": "first"}

    async def fake_get_materials(**kwargs: Any) -> MaterialsOut:
        calls.append(int(kwargs["page"]))
        assert kwargs["author_type"] == 3 and kwargs["author_id"] == "42"
        if state["mode"] == "first":
            # 第一页一条、第二页一条，验证翻页
            rows = (
                [_material(vid_1)]
                if kwargs["page"] == 1
                else [_material(vid_2, cost=80, pay=400, roi=5.0)]
            )
            return MaterialsOut(
                start_date=kwargs["start_date"],
                end_date=kwargs["end_date"],
                author_type=3,
                author_id="42",
                sort="stat_cost",
                page=kwargs["page"],
                page_size=100,
                total=2,
                total_pages=2,
                has_data=True,
                rows=rows,
            )
        return MaterialsOut(
            start_date=kwargs["start_date"],
            end_date=kwargs["end_date"],
            author_type=3,
            author_id="42",
            sort="stat_cost",
            page=1,
            page_size=100,
            total=1,
            total_pages=1,
            has_data=True,
            rows=[_material(vid_2, cost=90, pay=450, roi=5.0, title="新标题")],
        )

    monkeypatch.setattr(yyt_service, "get_materials", fake_get_materials)
    body = {
        "startDate": "2026-12-01",
        "endDate": "2026-12-07",
        "authorType": 3,
        "authorId": "42",
        "refresh": True,
    }
    resp = client.post(api + "/teardown/performance/metrics/pull-yyt", json=body)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["pulled"] == 2 and data["created"] == 2 and data["updated"] == 0
    assert data["periodStart"] == "2026-12-01" and data["periodEnd"] == "2026-12-07"
    assert calls == [1, 2]

    snap = client.get(
        api + f"/teardown/performance/metrics?source=yyt&videoId={vid_2}"
    )
    assert snap.status_code == 200, snap.text
    snap_data = snap.json()["data"]
    assert snap_data["total"] == 1
    item = snap_data["items"][0]
    assert item["metrics"]["cost"] == 80 and item["metrics"]["roi"] == 5.0
    assert item["fields"]["videoId"] == vid_2
    assert item["periodStart"] == "2026-12-01" and item["authorType"] == 3

    # 第二次拉取：只剩 vid_2 且数字变化 → 更新 1、删除 1
    state["mode"] = "second"
    calls.clear()
    again = client.post(api + "/teardown/performance/metrics/pull-yyt", json=body)
    assert again.status_code == 200, again.text
    again_data = again.json()["data"]
    assert again_data["pulled"] == 1
    assert again_data["updated"] == 1 and again_data["created"] == 0
    assert again_data["removed"] == 1
    all_yyt = client.get(api + "/teardown/performance/metrics?source=yyt&pageSize=50")
    assert all_yyt.json()["data"]["total"] == 1

    # 造三个条目：一个编号能对上，一个对不上，一个旧编号（已被删除）
    item_hit = uuid.uuid4().hex
    item_miss = uuid.uuid4().hex
    item_stale = uuid.uuid4().hex
    _add_item(item_hit, "metrics-test-命中", {"videoId": vid_2, "platform": "douyin"})
    _add_item(item_miss, "metrics-test-对不上", {"videoId": "9999999999999999999"})
    _add_item(item_stale, "metrics-test-旧编号", {"videoId": vid_1})
    matched = client.post(api + "/teardown/performance/metrics/match")
    assert matched.status_code == 200, matched.text
    match_data = matched.json()["data"]
    assert match_data["matched"] >= 1
    assert match_data["unmatched"] >= 2

    got = client.get(api + f"/teardown/creative/items/{item_hit}/metrics")
    assert got.status_code == 200, got.text
    hit = got.json()["data"]
    assert hit["matchStatus"] == "matched"
    assert hit["yytVideoId"] == vid_2
    assert hit["period"] == "2026-12-01 ~ 2026-12-07"
    assert len(hit["snapshots"]) == 1 and hit["snapshots"][0]["metrics"]["cost"] == 90
    stale = client.get(api + f"/teardown/creative/items/{item_stale}/metrics")
    assert stale.json()["data"]["matchStatus"] == "unmatched"
    assert stale.json()["data"]["yytVideoId"] == ""

    # 手动关联 / 取消关联
    linked = client.post(
        api + f"/teardown/creative/items/{item_miss}/metric-link", json={"videoId": vid_2}
    )
    assert linked.status_code == 200, linked.text
    assert linked.json()["data"]["matchStatus"] == "manual"
    assert linked.json()["data"]["yytVideoId"] == vid_2
    assert linked.json()["data"]["period"] == "2026-12-01 ~ 2026-12-07"
    # 手动关联的条目重新 match 仍保留 manual
    client.post(api + "/teardown/performance/metrics/match")
    still = client.get(api + f"/teardown/creative/items/{item_miss}/metrics")
    assert still.json()["data"]["matchStatus"] == "manual"
    unlinked = client.delete(api + f"/teardown/creative/items/{item_miss}/metric-link")
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["data"]["matchStatus"] == "unmatched"
    not_found = client.post(
        api + f"/teardown/creative/items/{item_miss}/metric-link",
        json={"videoId": "0000000000000000000"},
    )
    assert not_found.status_code == 404


def test_pull_yyt_requires_dates(client: TestClient, api: str) -> None:
    resp = client.post(
        api + "/teardown/performance/metrics/pull-yyt",
        json={"startDate": "", "endDate": "", "authorType": 1, "authorId": "1"},
    )
    assert resp.status_code in (400, 422)


def test_item_metrics_404_for_unknown_item(client: TestClient, api: str) -> None:
    resp = client.get(api + "/teardown/creative/items/nope/metrics")
    assert resp.status_code == 404


def test_admin_can_read_batches_empty(client: TestClient, api: str) -> None:
    resp = client.get(api + "/teardown/batches", headers=admin_headers(client))
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == []


def test_feature_yyt_video_id_follows_match_and_manual_link(
    client: TestClient, api: str
) -> None:
    """投放关联变化后，成片级特征行的 yyt_video_id 要跟着改（复盘池按它取数）。"""
    from modules.teardown.features import build_item_feature, upsert_item_feature

    vid = "7000000000000000077"
    auto_id = uuid.uuid4().hex
    manual_id = uuid.uuid4().hex
    _add_item(auto_id, "metrics-test-特征同步自动", {"videoId": vid})
    _add_item(manual_id, "metrics-test-特征同步手动", {"videoId": "9999999999999999999"})

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownMetricSnapshot(
                    source="yyt",
                    video_id=vid,
                    title="同步视频",
                    period_start="2026-12-01",
                    period_end="2026-12-07",
                    metrics={"cost": 10.0, "pay": 0.0},
                )
            )
            for item_id in (auto_id, manual_id):
                await upsert_item_feature(
                    session,
                    build_item_feature(
                        item_id=item_id,
                        yyt_video_id="",
                        report_id="r-old",
                        template_revision=1,
                        duration_sec=10.0,
                        result=None,
                    ),
                )
            await session.commit()

    async def feature_video(item_id: str) -> str | None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItemFeature, item_id)
            return row.yyt_video_id if row is not None else None

    asyncio.run(seed())
    matched = client.post(api + "/teardown/performance/metrics/match")
    assert matched.status_code == 200, matched.text
    assert asyncio.run(feature_video(auto_id)) == vid

    linked = client.post(
        api + f"/teardown/creative/items/{manual_id}/metric-link", json={"videoId": vid}
    )
    assert linked.status_code == 200, linked.text
    assert asyncio.run(feature_video(manual_id)) == vid

    unlinked = client.delete(api + f"/teardown/creative/items/{manual_id}/metric-link")
    assert unlinked.status_code == 200, unlinked.text
    # 解绑后自动匹配不上（source_meta 的编号不在快照里）→ 特征行的视频编号清空
    assert asyncio.run(feature_video(manual_id)) == ""
