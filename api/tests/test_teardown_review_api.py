"""内容复盘接口：概览 / 维度 / 单片诊断。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping, Sequence

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.ports.yyt_metrics import (
    YytDailyPoint,
    YytVideoMetrics,
    YytVideoProfile,
    get_yyt_metrics_source,
    register_yyt_metrics_source,
    reset_yyt_metrics_source,
)
from db.session import get_session_factory
from modules.teardown import review_service
from modules.teardown.models import TeardownItemFeature

START = "2026-12-01"
END = "2026-12-27"


def _metrics(video_id: str, cost: float, rate_3s: float) -> YytVideoMetrics:
    return YytVideoMetrics(
        video_id=video_id,
        days=10,
        cost=cost,
        pay=cost * 5.0,
        orders=10,
        shows=1000,
        clicks=50,
        converts=10,
        plays=1000,
        play_over=5,
        likes=1,
        comments=1,
        follows=1,
        rate_2s=rate_3s + 8.0,
        rate_3s=rate_3s,
        rate_5s=rate_3s - 10.0,
        rate_10s=rate_3s - 20.0,
    )


def _profile(video_id: str) -> YytVideoProfile:
    return YytVideoProfile(
        video_id=video_id,
        file_name=f"{video_id}.mp4",
        team_id="63",
        team_name="内容团队",
        group_id="154",
        group_name="A 中台组",
        author_id="2523",
        author_name="丁丽楠",
        cate1="成片",
        cate2="官方号",
        cate3="2611（紫霞仙子）",
        launch_status_text="投放中",
        first_seen_date=START,
        last_seen_date=END,
        tags=(("口播", "丁慧"),),
    )


def _daily(video_id: str, cost: float, rate_3s: float) -> list[YytDailyPoint]:
    return [
        YytDailyPoint(
            stat_date=f"2026-12-{day:02d}",
            cost=cost,
            pay=cost * 5.0,
            shows=100,
            clicks=5,
            converts=1,
            plays=100,
            play_over=1,
            rate_2s=rate_3s + 8.0,
            rate_3s=rate_3s,
            rate_5s=rate_3s - 10.0,
            rate_10s=rate_3s - 20.0,
        )
        for day in range(1, 11)
    ]


def _seed_rows() -> list[TeardownItemFeature]:
    rows: list[TeardownItemFeature] = []
    # 新鲜猎奇：rate_3s 交替 58 / 54（均值 56）；痛点提问：42 / 38（均值 40）
    for i in range(10):
        term = "新鲜猎奇"
        rate = 58.0 if i % 2 == 0 else 54.0
        rows.append(_feature(f"review-api-{term}-{i}", f"v-{term}-{i}", term, rate))
    for i in range(10):
        term = "痛点提问"
        rate = 42.0 if i % 2 == 0 else 38.0
        rows.append(_feature(f"review-api-{term}-{i}", f"v-{term}-{i}", term, rate))
    return rows


def _feature(item_id: str, video_id: str, open_tag: str, rate_3s: float) -> TeardownItemFeature:
    return TeardownItemFeature(
        item_id=item_id,
        yyt_video_id=video_id,
        report_id=f"r-{item_id}",
        template_revision=5,
        form_tags=["口播"],
        open_tags=[open_tag],
        mid_tags=["对比演示"],
        end_tags=["限时活动"],
        content_direction="剧情种草+卖点演示",
        hook_5s="两位主播手持内衣展示",
        core_selling_points=["聚拢挺拔"],
        mid_selling_points=["聚拢效果"],
        pain_points="胸部下垂",
        trust_evidence="前后对比",
        price_mechanism="两件更划算",
        ending_guide="进直播间",
        audience="30岁以上女性",
        viral_attribution="剧情引入痛点",
        segment_seq=[
            {"label": "引出产品", "stage": "opening", "start_sec": 0.0, "end_sec": 5.1},
            {"label": "卖点强化", "stage": "middle", "start_sec": 5.1, "end_sec": 60.0},
        ],
        segment_labels=["引出产品", "卖点强化"],
        shot_count=24,
        duration_sec=78.1,
        first3_shot_count=1,
        avg_shot_sec=3.2,
    )


class _FakeSource:
    def __init__(self) -> None:
        self.calls = {"aggregate": 0, "profiles": 0, "series": 0}
        self._metrics: dict[str, YytVideoMetrics] = {}
        self._profiles: dict[str, YytVideoProfile] = {}
        self._daily: dict[str, list[YytDailyPoint]] = {}
        for row in _seed_rows():
            vid = row.yyt_video_id
            term = row.open_tags[0]
            rate = 58.0 if row.item_id.endswith(("0", "2", "4", "6", "8")) else 54.0
            if term == "痛点提问":
                rate = 42.0 if row.item_id.endswith(("0", "2", "4", "6", "8")) else 38.0
            self._metrics[vid] = _metrics(vid, 1000.0, rate)
            self._profiles[vid] = _profile(vid)
            self._daily[vid] = _daily(vid, 100.0, rate)

    async def aggregate_videos(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, YytVideoMetrics]:
        self.calls["aggregate"] += 1
        wanted = set(video_ids)
        return {k: v for k, v in self._metrics.items() if k in wanted}

    async def get_profiles(
        self, *, video_ids: Sequence[str]
    ) -> Mapping[str, YytVideoProfile]:
        self.calls["profiles"] += 1
        wanted = set(video_ids)
        return {k: v for k, v in self._profiles.items() if k in wanted}

    async def get_daily_series(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, Sequence[YytDailyPoint]]:
        self.calls["series"] += 1
        wanted = set(video_ids)
        return {k: v for k, v in self._daily.items() if k in wanted}


@pytest.fixture
def _review_env() -> Iterator[_FakeSource]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownItemFeature).where(
                    TeardownItemFeature.item_id.like("review-api-%")
                )
            )
            await session.commit()

    asyncio.run(wipe())
    review_service._OVERVIEW_CACHE.update(key=None, expires=0.0, data=None)

    try:
        original = get_yyt_metrics_source()
    except Exception:  # noqa: BLE001 - 未装配时没有可还原的实现
        original = None
    reset_yyt_metrics_source()
    source = _FakeSource()
    register_yyt_metrics_source(source)

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add_all(_seed_rows())
            await session.commit()

    asyncio.run(seed())
    try:
        yield source
    finally:
        reset_yyt_metrics_source()
        if original is not None:
            register_yyt_metrics_source(original)
        review_service._OVERVIEW_CACHE.update(key=None, expires=0.0, data=None)
        asyncio.run(wipe())


def test_overview_returns_pool_and_significant_findings(
    client: TestClient, api: str, _review_env
) -> None:
    headers = admin_headers(client)
    resp = client.get(
        api + f"/teardown/review/overview?startDate={START}&endDate={END}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    align = {item["key"]: item for item in data["alignment"]}
    assert data["pool"]["n"] == 20
    assert data["pool"]["cost"] == 20000.0
    # 指标键保持 snake_case：dict 的键不走 CamelModel 转换
    assert data["pool"]["metrics"]["rate_3s"] is not None
    assert data["pool"]["metrics"]["roi"] is not None
    # 只有显著结论进 findings，且每条自带维度与指标标识
    assert data["findings"], "应至少有一条显著结论"
    for finding in data["findings"]:
        assert finding["significant"] is True
        assert finding["ciLow"] > 1.0 or finding["ciHigh"] < 1.0
        assert finding["dimension"] in align
        assert finding["dimensionName"]
        labels = [m["label"] for m in align[finding["dimension"]]["metrics"]]
        assert finding["metricName"] in labels
    # 新鲜猎奇的前 3 秒留存显著高于大盘，应出现在结论里
    assert any(
        f["term"] == "新鲜猎奇" and f["metric"] == "rate_3s" for f in data["findings"]
    )
    # 结尾手法只允许对齐 CVR / ROI，概览里不会拿它算前 3 秒
    assert all(
        not (f["dimension"] == "end" and f["metric"] == "rate_3s")
        for f in data["findings"]
    )
    open_labels = [m["label"] for m in align["open"]["metrics"]]
    assert "前 3 秒播放率" in open_labels
    assert "ROI" not in open_labels
    assert data["notices"]


def test_dimension_returns_terms_and_rejects_illegal_alignment(
    client: TestClient, api: str, _review_env
) -> None:
    headers = admin_headers(client)
    resp = client.get(
        api
        + f"/teardown/review/dimension?dimension=open&metric=rate_3s"
        f"&startDate={START}&endDate={END}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["dimensionName"] == "手法·开头"
    assert data["metricName"] == "前 3 秒播放率"
    assert data["poolN"] == 20
    terms = {row["term"]: row for row in data["terms"]}
    assert set(terms) == {"新鲜猎奇", "痛点提问"}
    assert terms["新鲜猎奇"]["n"] == 10
    assert terms["新鲜猎奇"]["lift"] > 1.0
    assert terms["痛点提问"]["lift"] < 1.0
    assert terms["新鲜猎奇"]["ciLow"] is not None
    assert terms["新鲜猎奇"]["items"]
    assert terms["新鲜猎奇"]["items"][0]["name"] == "v-新鲜猎奇-0.mp4"

    # 非法对齐：结尾手法 × 前 3 秒播放率
    bad = client.get(
        api
        + f"/teardown/review/dimension?dimension=end&metric=rate_3s"
        f"&startDate={START}&endDate={END}",
        headers=headers,
    )
    assert bad.status_code == 400, bad.text
    # 未知维度
    unknown = client.get(
        api
        + f"/teardown/review/dimension?dimension=nope&metric=rate_3s"
        f"&startDate={START}&endDate={END}",
        headers=headers,
    )
    assert unknown.status_code == 400


def test_overview_alignment_exposes_metric_keys(
    client: TestClient, api: str, _review_env
) -> None:
    """alignment 要带指标键与展示名，前端才能拼出 /dimension 的 metric。"""
    headers = admin_headers(client)
    resp = client.get(
        api + f"/teardown/review/overview?startDate={START}&endDate={END}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    align = {item["key"]: item for item in data["alignment"]}
    assert align["open"]["name"] == "手法·开头"
    open_metrics = {m["key"]: m["label"] for m in align["open"]["metrics"]}
    assert open_metrics["rate_3s"] == "前 3 秒播放率"
    # 手法·中段的指标从不进 findings，只能从 alignment 拿到键
    mid_metrics = {m["key"] for m in align["mid"]["metrics"]}
    assert mid_metrics == {"rate_10s", "play_over_rate", "ctr"}


def test_bad_date_range_is_rejected(client: TestClient, api: str, _review_env) -> None:
    headers = admin_headers(client)
    for query in (
        f"startDate=2026-13-45&endDate={END}",
        "startDate=2026-12-27&endDate=2026-12-01",
        f"startDate=2026/12/01&endDate={END}",
    ):
        resp = client.get(api + "/teardown/review/overview?" + query, headers=headers)
        assert resp.status_code == 400, query + " -> " + resp.text
    bad_dim = client.get(
        api + "/teardown/review/dimension?dimension=open&metric=rate_3s"
        + "&startDate=2026-12-27&endDate=2026-12-01",
        headers=headers,
    )
    assert bad_dim.status_code == 400
    bad_item = client.get(
        api + "/teardown/review/item/review-api-新鲜猎奇-0?startDate=2026-13-45&endDate=" + END,
        headers=headers,
    )
    assert bad_item.status_code == 400


def test_dimension_builds_pool_once(client: TestClient, api: str, _review_env) -> None:
    """一次 dimension 请求只允许走一遍聚合/档案/逐日查询，不能建两次池子。"""
    source = _review_env
    source.calls.update(aggregate=0, profiles=0, series=0)
    headers = admin_headers(client)
    resp = client.get(
        api
        + f"/teardown/review/dimension?dimension=open&metric=rate_3s"
        f"&startDate={START}&endDate={END}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert source.calls["aggregate"] == 1
    assert source.calls["profiles"] == 1
    assert source.calls["series"] == 1


def test_item_diagnosis(client: TestClient, api: str, _review_env) -> None:
    headers = admin_headers(client)
    resp = client.get(
        api + f"/teardown/review/item/review-api-新鲜猎奇-0?startDate={START}&endDate={END}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["cate2"] == "官方号"
    assert data["cate3"] == "2611（紫霞仙子）"
    assert data["tags"] == [["口播", "丁慧"]]
    assert data["openTags"] == ["新鲜猎奇"]
    assert data["hook5s"] == "两位主播手持内衣展示"
    # 漏斗：展示 → 前 2/3/5/10 秒 → 点击 → 成交，逐环带留存
    assert [step["key"] for step in data["funnel"]] == [
        "show",
        "rate_2s",
        "rate_3s",
        "rate_5s",
        "rate_10s",
        "click",
        "convert",
    ]
    assert data["funnel"][0]["keepRate"] is None
    assert data["funnel"][1]["keepRate"] > 0
    # 段落时间轴带起止秒
    assert [seg["label"] for seg in data["segments"]] == ["引出产品", "卖点强化"]
    assert data["segments"][0]["stage"] == "opening"
    assert data["segments"][0]["startSec"] == 0.0
    # 逐日
    assert len(data["daily"]) == 10
    assert data["daily"][0]["statDate"] == "2026-12-01"

    missing = client.get(
        api + f"/teardown/review/item/review-api-missing?startDate={START}&endDate={END}",
        headers=headers,
    )
    assert missing.status_code == 404
