"""柚柚兔投放日明细：采集落库、透视重算、明细下钻与同步状态测试。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from core.exceptions import BadRequest
from db.session import get_session_factory
from modules.yyt import analytics, collector, models, schema
from modules.yyt import service as yyt_service
from modules.yyt.errors import YytQueryFailed

FETCHED_AT = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)


def _raw_row(video_id: str = "9900000000000000001", **overrides: Any) -> dict[str, Any]:
    vid = int(video_id) if video_id.isdigit() and len(video_id) < 19 else video_id
    row: dict[str, Any] = {
        "user_id": 31741,
        "video_id": vid,
        "material_ids": "7718442352977559590",
        "pay_order_amount": "6866.00",
        "stat_cost": "1179.33",
        "total_pay_order_gmv_for_roi2": "6776.78",
        "pay_order_count": "59",
        "convert_cnt": "59",
        "click_cnt": "759",
        "show_cnt": "18328",
        "click_rate": "4.14",
        "pay_order_coupon_amount": "11.71",
        "create_order_count": "0.00",
        "roi": "5.82",
        "convert_rate": "7.77",
        "convert_cost": "19.99",
        "pay_order_cost": "116.37",
        "real_pay_order_amount_for_roi2": "6776.78",
        "total_order_settle_amount_roi": "4.80",
        "total_order_settle_amount_for_roi2_1h": "5656.00",
        "total_order_settle_count_for_roi2_1h": "49",
        "total_order_settle_amount_for_roi2_14d": "4421.90",
        "total_order_settle_count_for_roi2_14d": "38",
        "total_order_settle_count_for_roi2_14d_rate": "64.41",
        "total_refund_order_gmv_for_roi2_1h_all": "1210.00",
        "total_refund_order_gmv_for_roi2_1h_rate": "17.62",
        "total_refund_order_count_for_roi2_1h": "10",
        "total_ecpm_for_roi2": "6.43",
        "dy_like": "33",
        "video_follow_count_for_roi2": "16",
        "total_play": "18947",
        "play_over": "0",
        "play_over_rate": "0.00",
        "dy_comment": "2",
        "play_duration_2s_rate": "70.10",
        "play_duration_3s_rate": "57.00",
        "play_duration_5s_rate": "46.57",
        "play_duration_10s_rate": "35.05",
        "add_delivery_show_cnt_for_roi2_assist": "14017.00",
        "add_delivery_total_pay_order_count_for_roi2_assist": "45.00",
        "team_id": 63,
        "group_id": 159,
        "real_name": "温诗咛",
        "team_name": "内容团队",
        "group_name": "F 女子组",
        "video_info": {
            "id": vid,
            "file_name": "1212（8863-筷子）AI工作台-B雯-J温15",
            "file_url": "public/2026/12/12/a.mp4",
            "trans_file_url": "public/2026/12/12/a_transcode.mp4",
            "cover_url": "public/2026/12/12/a.jpg",
            "create_time": "2026-12-12 17:37:53",
            "cate_1_name": "成片",
            "cate_2_name": "官方号",
            "cate_3_name": "新品",
            "latest_launch_status": 1,
            "latest_launch_status_text": "投放中",
            "public_labels": [
                {"id": 2142, "tag_title": "新品", "parent_id": 1496, "parent_name": "展款"},
                {"id": 145169, "tag_title": "筷子", "parent_id": 1519, "parent_name": "类型"},
            ],
            "link_url": f"https://yufan.douyoyo.com/videoDetails?key={video_id}",
        },
    }
    row.update(overrides)
    return row


def _daily_row(
    stat_date: str,
    video_id: str,
    *,
    video_name: str = "成片A",
    team_id: str = "63",
    team_name: str = "内容团队",
    cate1: str = "成片",
    status_text: str = "投放中",
    tag_ids: str = ",2142,",
    tags: list[dict[str, str]] | None = None,
    **metrics: Any,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "stat_date": stat_date,
        "video_id": video_id,
        "video_name": video_name,
        "team_id": team_id,
        "team_name": team_name,
        "group_id": "159",
        "group_name": "F 女子组",
        "author_id": "31741",
        "author_name": "温诗咛",
        "cate1": cate1,
        "cate2": "官方号",
        "cate3": "新品",
        "tags": tags if tags is not None else [{"id": "2142", "name": "新品"}],
        "tag_ids": tag_ids,
        "launch_status": 1,
        "launch_status_text": status_text,
        "link_url": f"https://yufan.douyoyo.com/videoDetails?key={video_id}",
        "cover_path": "public/c.jpg",
        "video_path": "public/v.mp4",
        "material_ids": "7718442352977559590,7718442352977559591",
        "stat_cost": Decimal("0"),
        "pay_order_amount": Decimal("0"),
        "pay_order_count": 0,
        "show_cnt": 0,
        "click_cnt": 0,
        "convert_cnt": 0,
        "total_play": 0,
        "play_over": 0,
        "dy_like": 0,
        "dy_comment": 0,
        "video_follow_count_for_roi2": 0,
        "play_duration_2s_rate": Decimal("70.10"),
        "play_duration_3s_rate": Decimal("57.00"),
        "play_duration_5s_rate": Decimal("46.57"),
        "play_duration_10s_rate": Decimal("35.05"),
        "total_refund_order_gmv_for_roi2_1h_rate": Decimal("17.62"),
        "total_order_settle_count_for_roi2_14d_rate": Decimal("64.41"),
        "raw": {"add_delivery_show_cnt_for_roi2_assist": "14017.00"},
        "run_id": "run-test",
        "fetched_at": FETCHED_AT,
    }
    base.update(metrics)
    return base


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(models.YytVideoDaily))
            await session.execute(delete(models.YytVideoDim))
            await session.execute(delete(models.YytSyncRun))
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _clean_tables(client: TestClient) -> Iterator[None]:
    del client
    _wipe()
    yield
    _wipe()


def _seed_daily(rows: list[dict[str, Any]]) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add_all([models.YytVideoDaily(**row) for row in rows])
            await session.commit()

    asyncio.run(run())


def _seed_dims(rows: list[dict[str, Any]]) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add_all([models.YytVideoDim(**row) for row in rows])
            await session.commit()

    asyncio.run(run())


# ---- 解析与采集 ----


def test_parse_daily_maps_snapshot_and_metrics() -> None:
    parsed = collector.parse_daily(_raw_row(), "2026-12-20", "run-1", FETCHED_AT)
    assert parsed is not None
    assert parsed["stat_date"] == "2026-12-20"
    assert parsed["video_id"] == "9900000000000000001"
    assert parsed["team_name"] == "内容团队"
    assert parsed["author_name"] == "温诗咛"
    assert parsed["cate1"] == "成片" and parsed["cate3"] == "新品"
    assert parsed["tag_ids"] == ",2142,145169,"
    assert parsed["launch_status_text"] == "投放中"
    assert parsed["stat_cost"] == Decimal("1179.33")
    assert parsed["pay_order_count"] == 59
    assert parsed["convert_cnt"] == 59
    assert parsed["show_cnt"] == 18328
    assert parsed["play_duration_3s_rate"] == Decimal("57.00")
    assert parsed["tags"][0]["name"] == "新品"
    assert parsed["raw"]["add_delivery_show_cnt_for_roi2_assist"] == "14017.00"
    # 没有 video_id 的行不产生日明细
    bad = _raw_row()
    bad["video_id"] = 0
    bad["video_info"] = {}
    assert collector.parse_daily(bad, "2026-12-20", "run-1", FETCHED_AT) is None


def test_fetch_day_rows_pages_and_rejects_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    pages = {
        1: {"total": 3, "list": [_raw_row("9900000000000000001"), _raw_row("9900000000000000002")]},
        2: {"total": 3, "list": [_raw_row("9900000000000000003")]},
    }

    async def fake_query(
        path: str, method: str, *, body: dict[str, Any] | None = None, refresh: bool = False
    ) -> Any:
        assert path == collector.PRODUCE_VIDEO_PATH and method == "POST"
        assert refresh is True
        assert body is not None
        assert body["startStatDate"] == "2026-12-20" and body["endStatDate"] == "2026-12-20"
        assert body["authorIds"] == [] and body["pageSize"] == 100
        calls.append(body)
        page = int(body["page"])
        return {"page": page, "pageSize": 100, **pages[page]}

    monkeypatch.setattr(yyt_service, "_query", fake_query)
    rows, page_count = asyncio.run(collector.fetch_day_rows("2026-12-20"))
    assert len(rows) == 3 and page_count == 2
    assert [call["page"] for call in calls] == [1, 2]

    async def short_query(
        path: str, method: str, *, body: dict[str, Any] | None = None, refresh: bool = False
    ) -> Any:
        del path, method, refresh
        page = int((body or {}).get("page", 1))
        if page == 1:
            return {"total": 3, "list": [_raw_row("9900000000000000001")]}
        return {"total": 3, "list": []}

    monkeypatch.setattr(yyt_service, "_query", short_query)
    with pytest.raises(ValueError, match="抓取不完整"):
        asyncio.run(collector.fetch_day_rows("2026-12-20"))


def test_collect_day_writes_and_replaces_slice(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {"version": 1}

    async def fake_query(
        path: str, method: str, *, body: dict[str, Any] | None = None, refresh: bool = False
    ) -> Any:
        del path, method, refresh
        vid = "9900000000000000001"
        if state["version"] == 1:
            return {
                "total": 2,
                "list": [_raw_row("9900000000000000001"), _raw_row("9900000000000000002")],
            }
        return {
            "total": 1,
            "list": [_raw_row(vid, team_name="运营组", stat_cost="200.00")],
        }

    monkeypatch.setattr(yyt_service, "_query", fake_query)
    count = asyncio.run(collector.collect_day("2026-12-20", "manual"))
    assert count == 2
    state["version"] = 2
    count2 = asyncio.run(collector.collect_day("2026-12-20", "manual"))
    assert count2 == 1

    async def read() -> tuple[
        list[models.YytVideoDaily], list[models.YytVideoDim], list[models.YytSyncRun]
    ]:
        async with get_session_factory()() as session:
            daily = (await session.execute(select(models.YytVideoDaily))).scalars().all()
            dims = (await session.execute(select(models.YytVideoDim))).scalars().all()
            runs = (
                await session.execute(
                    select(models.YytSyncRun).order_by(models.YytSyncRun.started_at.asc())
                )
            ).scalars().all()
            return list(daily), list(dims), list(runs)

    daily, dims, runs = asyncio.run(read())
    # 第二次采集把当天切片整日替换为 1 行，不残留旧切片
    assert [(row.stat_date, row.video_id) for row in daily] == [
        ("2026-12-20", "9900000000000000001")
    ]
    assert daily[0].team_name == "运营组" and daily[0].stat_cost == Decimal("200.00")
    # 档案保留两条视频；被替换掉的视频档案仍在
    assert sorted(str(dim.video_id) for dim in dims) == [
        "9900000000000000001",
        "9900000000000000002",
    ]
    assert all(run.status == "succeeded" and run.finished_at is not None for run in runs)
    assert [run.rows for run in runs] == [2, 1]


def test_collect_day_marks_run_failed_without_partial_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_query(
        path: str, method: str, *, body: dict[str, Any] | None = None, refresh: bool = False
    ) -> Any:
        del path, method, refresh, body
        raise YytQueryFailed("上游 500")

    monkeypatch.setattr(yyt_service, "_query", fake_query)
    with pytest.raises(YytQueryFailed):
        asyncio.run(collector.collect_day("2026-12-20", "schedule"))

    async def read() -> tuple[list[models.YytVideoDaily], list[models.YytSyncRun]]:
        async with get_session_factory()() as session:
            daily = (await session.execute(select(models.YytVideoDaily))).scalars().all()
            runs = (await session.execute(select(models.YytSyncRun))).scalars().all()
            return list(daily), list(runs)

    daily, runs = asyncio.run(read())
    assert daily == []
    assert len(runs) == 1
    assert runs[0].status == "failed" and "500" in runs[0].error
    assert runs[0].rows == 0


def test_scheduled_plan_bootstrap_reroll_and_idle() -> None:
    now = datetime(2026, 12, 29, 8, 0, tzinfo=collector.CST)
    boot = collector.scheduled_plan(now, {}, has_data=False)
    assert boot.trigger == collector.TRIGGER_BACKFILL
    assert len(boot.dates) == 30
    assert boot.dates[0] == "2026-11-29" and boot.dates[-1] == "2026-12-28"

    # 回补中途失败：库里已有部分行但 bootstrapDone 仍为 False，下一轮仍补齐 30 天
    partial = collector.scheduled_plan(now, {}, has_data=True)
    assert partial.trigger == collector.TRIGGER_BACKFILL
    assert len(partial.dates) == 30 and partial.dates[0] == "2026-11-29"
    partial_flag = collector.scheduled_plan(now, {"bootstrapDone": False}, has_data=True)
    assert partial_flag == partial

    rolling = collector.scheduled_plan(now, {"bootstrapDone": True}, has_data=True)
    assert rolling.trigger == collector.TRIGGER_SCHEDULE
    assert rolling.dates == [
        "2026-12-22",
        "2026-12-23",
        "2026-12-24",
        "2026-12-25",
        "2026-12-26",
        "2026-12-27",
        "2026-12-28",
    ]

    idle = collector.scheduled_plan(
        now, {"bootstrapDone": True, "lastCycleDate": "2026-12-29"}, has_data=True
    )
    assert idle.dates == []


def test_enqueue_manual_sync_validates_and_enqueues(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs: list[Any] = []

    class FakeQueue:
        async def enqueue(self, job: Any, *, delay: float = 0) -> str:
            del delay
            jobs.append(job)
            return "job-1"

    monkeypatch.setattr(collector, "get_queue", lambda: FakeQueue())
    with pytest.raises(BadRequest):
        asyncio.run(collector.enqueue_manual_sync("2026-12-05", "2026-12-01"))
    with pytest.raises(BadRequest):
        asyncio.run(collector.enqueue_manual_sync("2026-11-01", "2026-12-15"))
    with pytest.raises(BadRequest):
        asyncio.run(collector.enqueue_manual_sync("2026-12-01", "2099-01-01"))
    assert jobs == []

    days = asyncio.run(collector.enqueue_manual_sync("2026-12-01", "2026-12-03"))
    assert days == 3 and len(jobs) == 1
    job = jobs[0]
    assert job.name == collector.JOB_NAME
    assert job.payload == {
        "dates": ["2026-12-01", "2026-12-02", "2026-12-03"],
        "trigger": "manual",
    }
    assert job.idempotency_key == "yyt.sync:manual:2026-12-01:2026-12-03"


def test_daily_periodic_is_quiet_before_schedule(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        collector, "now_cst", lambda: datetime(2026, 12, 29, 6, 0, tzinfo=collector.CST)
    )
    asyncio.run(collector.enqueue_daily_sync())  # 未到 07:30 直接返回，不碰队列


# ---- 透视、明细、筛选与接口 ----


def _seed_pivot_fixture() -> None:
    _seed_daily(
        [
            _daily_row(
                "2026-12-19",
                "1001",
                video_name="A视频",
                team_id="63",
                team_name="内容团队",
                stat_cost=Decimal("100"),
                pay_order_amount=Decimal("500"),
                pay_order_count=5,
                show_cnt=1000,
                click_cnt=50,
                convert_cnt=5,
            ),
            _daily_row(
                "2026-12-20",
                "1001",
                video_name="A视频",
                team_id="63",
                team_name="内容团队",
                stat_cost=Decimal("200"),
                pay_order_amount=Decimal("400"),
                pay_order_count=4,
                show_cnt=1000,
                click_cnt=50,
                convert_cnt=4,
            ),
            _daily_row(
                "2026-12-20",
                "1002",
                video_name="B视频",
                team_id="64",
                team_name="运营组",
                tag_ids=",999,",
                tags=[{"id": "999", "name": "节庆"}],
                stat_cost=Decimal("400"),
                pay_order_amount=Decimal("1200"),
                pay_order_count=12,
                show_cnt=3000,
                click_cnt=120,
                convert_cnt=12,
            ),
        ]
    )
    _seed_dims(
        [
            {
                "video_id": "1001",
                "file_name": "A视频",
                "team_id": "63",
                "team_name": "内容团队",
                "group_id": "159",
                "group_name": "F 女子组",
                "author_id": "31741",
                "author_name": "温诗咛",
                "cate1": "成片",
                "cate2": "官方号",
                "launch_status": 1,
                "launch_status_text": "投放中",
                "tags": [{"id": "2142", "name": "新品", "groupId": "1496", "groupName": "展款"}],
                "tag_ids": ",2142,",
            },
            {
                "video_id": "1002",
                "file_name": "B视频",
                "team_id": "64",
                "team_name": "运营组",
                "cate1": "成片",
                "launch_status": 1,
                "launch_status_text": "投放中",
                "tags": [{"id": "999", "name": "节庆", "groupId": "1500", "groupName": "活动"}],
                "tag_ids": ",999,",
            },
        ]
    )


def _run_pivot(**kwargs: Any) -> schema.AnalyticsPivotOut:
    async def run() -> schema.AnalyticsPivotOut:
        async with get_session_factory()() as session:
            return await analytics.get_pivot(session, **kwargs)

    return asyncio.run(run())


def test_pivot_recomputes_ratios_from_sums() -> None:
    _seed_pivot_fixture()
    out = _run_pivot(
        start_date="2026-12-19",
        end_date="2026-12-20",
        row_dim="team",
        col_dim="date",
        metrics="stat_cost,pay_order_amount,pay_order_count,roi,ctr",
        filters=analytics.AnalyticsFilters(),
    )
    assert out.has_data is True
    assert [col.key for col in out.columns] == ["2026-12-19", "2026-12-20"]
    assert [(row.key, row.label) for row in out.rows] == [("64", "运营组"), ("63", "内容团队")]
    top, second = out.rows
    # 运营组只有 12-20 一列有数据，空列不补 0
    assert [cell.column_key for cell in top.cells] == ["2026-12-20"]
    assert top.metrics["stat_cost"] == 400
    assert top.metrics["roi"] == 3.0 and top.metrics["ctr"] == 4.0
    # 内容团队两天合并：ROI 必须用总成交/总消耗重算 = 900/300 = 3.0，而不是 (5+2)/2
    cells = {cell.column_key: cell.metrics for cell in second.cells}
    assert cells["2026-12-19"]["roi"] == 5.0
    assert cells["2026-12-20"]["roi"] == 2.0
    assert second.metrics["stat_cost"] == 300
    assert second.metrics["pay_order_amount"] == 900
    assert second.metrics["pay_order_count"] == 9
    assert second.metrics["roi"] == 3.0
    assert second.metrics["ctr"] == 5.0
    assert out.grand_total["stat_cost"] == 700
    assert out.grand_total["roi"] == round(2100 / 700, 2)
    totals = {cell.column_key: cell.metrics for cell in out.column_totals}
    assert totals["2026-12-19"]["stat_cost"] == 100
    assert totals["2026-12-20"]["stat_cost"] == 600
    assert totals["2026-12-20"]["roi"] == round(1600 / 600, 2)


def test_pivot_filters_tag_and_keyword_and_rejects_bad_params() -> None:
    _seed_pivot_fixture()
    by_tag = _run_pivot(
        start_date="2026-12-19",
        end_date="2026-12-20",
        row_dim="team",
        col_dim="",
        metrics="stat_cost",
        filters=analytics.AnalyticsFilters(tag_id="999"),
    )
    assert [row.key for row in by_tag.rows] == ["64"]
    assert by_tag.columns[0].key == ""
    by_keyword = _run_pivot(
        start_date="2026-12-19",
        end_date="2026-12-20",
        row_dim="video",
        col_dim="",
        metrics="stat_cost",
        filters=analytics.AnalyticsFilters(q="A视频"),
    )
    assert [row.key for row in by_keyword.rows] == ["1001"]
    assert by_keyword.rows[0].metrics["stat_cost"] == 300
    with pytest.raises(BadRequest):
        _run_pivot(
            start_date="2026-12-19",
            end_date="2026-12-20",
            row_dim="tag",
            col_dim="",
            metrics="stat_cost",
            filters=analytics.AnalyticsFilters(),
        )
    with pytest.raises(BadRequest):
        _run_pivot(
            start_date="2026-12-19",
            end_date="2026-12-20",
            row_dim="team",
            col_dim="team",
            metrics="stat_cost",
            filters=analytics.AnalyticsFilters(),
        )
    with pytest.raises(BadRequest):
        _run_pivot(
            start_date="2026-12-19",
            end_date="2026-12-20",
            row_dim="team",
            col_dim="",
            metrics="not_a_metric",
            filters=analytics.AnalyticsFilters(),
        )
    with pytest.raises(BadRequest):
        _run_pivot(
            start_date="2024-01-01",
            end_date="2026-12-20",
            row_dim="team",
            col_dim="",
            metrics="stat_cost",
            filters=analytics.AnalyticsFilters(),
        )


def test_detail_drill_filters_and_returns_full_fields() -> None:
    _seed_pivot_fixture()

    async def run_detail(**kwargs: Any) -> schema.AnalyticsDetailOut:
        async with get_session_factory()() as session:
            return await analytics.get_detail(session, **kwargs)

    out = asyncio.run(
        run_detail(
            start_date="2026-12-19",
            end_date="2026-12-20",
            filters=analytics.AnalyticsFilters(),
            row_dim="team",
            row_value="63",
            col_dim="date",
            col_value="2026-12-20",
            sort_metric="stat_cost",
            sort_order="desc",
        )
    )
    assert out.total == 1
    item = out.items[0]
    assert (item.stat_date, item.video_id, item.video_name) == ("2026-12-20", "1001", "A视频")
    assert item.team_name == "内容团队" and item.author_name == "温诗咛"
    assert item.metrics["stat_cost"] == 200
    assert item.metrics["roi"] == 2.0
    assert item.metrics["ctr"] == 5.0
    # 上游额外字段（结算/退款/播放率/协助）也随明细返回
    assert item.metrics["play_duration_3s_rate"] == 57.0
    assert item.metrics["total_refund_order_gmv_for_roi2_1h_rate"] == 17.62
    assert item.metrics["add_delivery_show_cnt_for_roi2_assist"] == 14017.0
    assert item.material_ids == ["7718442352977559590", "7718442352977559591"]
    assert [tag.id for tag in item.tags] == ["2142"]

    # 按派生指标 ROI 排序：1001@12-19(5.0) > 1001@12-20(2.0)，1002@12-20(3.0) 其次
    ordered = asyncio.run(
        run_detail(
            start_date="2026-12-19",
            end_date="2026-12-20",
            filters=analytics.AnalyticsFilters(),
            sort_metric="roi",
            sort_order="desc",
        )
    )
    assert [item.video_id for item in ordered.items][:2] == ["1001", "1002"]
    assert ordered.total == 3

    paged = asyncio.run(
        run_detail(
            start_date="2026-12-19",
            end_date="2026-12-20",
            filters=analytics.AnalyticsFilters(),
            page=2,
            page_size=1,
            sort_metric="stat_cost",
            sort_order="desc",
        )
    )
    assert paged.total == 3 and len(paged.items) == 1


def test_video_trend_returns_daily_series_for_one_video() -> None:
    _seed_pivot_fixture()

    async def run_trend(video_id: str, start: str, end: str) -> schema.AnalyticsVideoTrendOut:
        async with get_session_factory()() as session:
            return await analytics.get_video_trend(
                session, video_id=video_id, start_date=start, end_date=end
            )

    out = asyncio.run(run_trend("1001", "2026-12-19", "2026-12-20"))
    assert out.video_id == "1001"
    assert out.start_date == "2026-12-19" and out.end_date == "2026-12-20"
    assert [point.stat_date for point in out.points] == ["2026-12-19", "2026-12-20"]
    assert out.points[0].metrics["stat_cost"] == 100
    assert out.points[1].metrics["stat_cost"] == 200
    assert out.points[0].metrics["roi"] == 5.0
    assert out.points[1].metrics["roi"] == 2.0

    # 只返回指定成片与区间内的日期；不存在的成片返回空序列
    other = asyncio.run(run_trend("1002", "2026-12-19", "2026-12-20"))
    assert [point.stat_date for point in other.points] == ["2026-12-20"]
    narrowed = asyncio.run(run_trend("1001", "2026-12-20", "2026-12-20"))
    assert [point.stat_date for point in narrowed.points] == ["2026-12-20"]
    empty = asyncio.run(run_trend("missing", "2026-12-19", "2026-12-20"))
    assert empty.points == []

    async def bad_range() -> None:
        async with get_session_factory()() as session:
            await analytics.get_video_trend(
                session, video_id="1001", start_date="2026-12-20", end_date="2026-12-19"
            )

    with pytest.raises(BadRequest):
        asyncio.run(bad_range())


def test_facets_and_sync_status() -> None:
    _seed_pivot_fixture()

    async def run_facets() -> tuple[schema.AnalyticsFacetsOut, schema.YytSyncStatusOut]:
        async with get_session_factory()() as session:
            return await analytics.get_facets(session), await collector.get_sync_status(session)

    facets, status = asyncio.run(run_facets())
    assert [team.key for team in facets.teams] == ["63", "64"]
    assert facets.cate1 == ["成片"]
    assert facets.statuses == ["投放中"]
    assert sorted(tag.id for tag in facets.tags) == ["2142", "999"]
    assert facets.data_start_date == "2026-12-19"
    assert facets.data_end_date == "2026-12-20"
    assert status.data_start_date == "2026-12-19"
    assert status.data_end_date == "2026-12-20"
    assert status.day_count == 2 and status.video_count == 2
    assert status.last_run is None
    assert (status.schedule_hour, status.schedule_minute) == (7, 30)
    assert status.bootstrap_days == 30 and status.reroll_days == 7


def test_analytics_routes_and_manual_sync(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_pivot_fixture()
    resp = client.get(
        api + "/yyt/analytics/pivot",
        params={
            "startDate": "2026-12-19",
            "endDate": "2026-12-20",
            "rowDim": "team",
            "colDim": "date",
            "metrics": "stat_cost,roi",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["rowDim"] == "team" and data["colDim"] == "date"
    assert len(data["rows"]) == 2
    detail = client.get(
        api + "/yyt/analytics/detail",
        params={"startDate": "2026-12-19", "endDate": "2026-12-20", "pageSize": 2},
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["total"] == 3
    trend = client.get(
        api + "/yyt/analytics/videos/1001/trend",
        params={"startDate": "2026-12-19", "endDate": "2026-12-20"},
    )
    assert trend.status_code == 200, trend.text
    trend_data = trend.json()["data"]
    assert trend_data["videoId"] == "1001"
    assert [point["statDate"] for point in trend_data["points"]] == [
        "2026-12-19",
        "2026-12-20",
    ]
    assert trend_data["points"][1]["metrics"]["stat_cost"] == 200
    facets = client.get(api + "/yyt/analytics/facets")
    assert facets.status_code == 200 and facets.json()["data"]["teams"]
    status = client.get(api + "/yyt/analytics/sync-status")
    assert status.status_code == 200 and status.json()["data"]["dayCount"] == 2

    jobs: list[Any] = []

    class FakeQueue:
        async def enqueue(self, job: Any, *, delay: float = 0) -> str:
            del delay
            jobs.append(job)
            return "job-1"

    monkeypatch.setattr(collector, "get_queue", lambda: FakeQueue())
    sync = client.post(
        api + "/yyt/analytics/sync", json={"startDate": "2026-12-01", "endDate": "2026-12-02"}
    )
    assert sync.status_code == 200, sync.text
    assert sync.json()["data"]["queued"] is True and sync.json()["data"]["days"] == 2
    assert len(jobs) == 1
