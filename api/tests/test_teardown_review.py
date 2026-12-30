"""内容复盘池：内容特征 × 柚柚兔投放指标与分层维度对齐。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping, Sequence

import pytest
from sqlalchemy import delete

from core.exceptions import BadRequest
from core.ports.yyt_metrics import (
    YytDailyPoint,
    YytVideoMetrics,
    YytVideoProfile,
    get_yyt_metrics_source,
    register_yyt_metrics_source,
    reset_yyt_metrics_source,
)
from db.session import get_session_factory
from modules.teardown.models import TeardownItemFeature
from modules.teardown.review import (
    DEFAULT_MIN_COST,
    build_pool,
    build_pool_sliced,
)

START = "2026-12-01"
END = "2026-12-27"


class _FakeSource:
    def __init__(
        self,
        metrics: Mapping[str, YytVideoMetrics],
        profiles: Mapping[str, YytVideoProfile],
        daily: Mapping[str, Sequence[YytDailyPoint]] | None = None,
    ) -> None:
        self._metrics = metrics
        self._profiles = profiles
        self._daily = daily or {}

    async def aggregate_videos(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, YytVideoMetrics]:
        wanted = set(video_ids)
        return {k: v for k, v in self._metrics.items() if k in wanted}

    async def get_profiles(
        self, *, video_ids: Sequence[str]
    ) -> Mapping[str, YytVideoProfile]:
        wanted = set(video_ids)
        return {k: v for k, v in self._profiles.items() if k in wanted}

    async def get_daily_series(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, Sequence[YytDailyPoint]]:
        wanted = set(video_ids)
        return {k: v for k, v in self._daily.items() if k in wanted}


def _metrics(video_id: str, cost: float) -> YytVideoMetrics:
    return YytVideoMetrics(
        video_id=video_id,
        days=10,
        cost=cost,
        pay=cost * 5.0,
        orders=10,
        shows=1000,
        clicks=50,
        converts=10,
        plays=900,
        play_over=5,
        likes=3,
        comments=1,
        follows=1,
        rate_2s=50.0,
        rate_3s=42.0,
        rate_5s=33.0,
        rate_10s=24.0,
    )


def _profile(video_id: str, cate2: str, cate3: str) -> YytVideoProfile:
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
        cate2=cate2,
        cate3=cate3,
        launch_status_text="投放中",
        first_seen_date=START,
        last_seen_date=END,
        tags=(("口播", "丁慧"), ("展款", "新品")),
    )


def _daily(video_id: str, daily_cost: float) -> list[YytDailyPoint]:
    """2026-12-01 ~ 12-10 共 10 天，跨两个自然周与三个生命周期分桶。"""
    return [
        YytDailyPoint(
            stat_date=f"2026-12-{day:02d}",
            cost=daily_cost,
            pay=daily_cost * 5.0,
            shows=100,
            clicks=5,
            converts=1,
            plays=100,
            play_over=1,
            rate_2s=50.0,
            rate_3s=40.0,
            rate_5s=30.0,
            rate_10s=20.0,
        )
        for day in range(1, 11)
    ]


def _feature(item_id: str, video_id: str) -> TeardownItemFeature:
    return TeardownItemFeature(
        item_id=item_id,
        yyt_video_id=video_id,
        report_id=f"r-{item_id}",
        template_revision=5,
        form_tags=["口播"],
        open_tags=["痛点提问"],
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
        segment_seq=[{"label": "引出产品", "stage": "opening", "start_sec": 0.0, "end_sec": 5.1}],
        segment_labels=["引出产品", "卖点强化"],
        shot_count=24,
        duration_sec=78.1,
        first3_shot_count=1,
        avg_shot_sec=3.2,
    )


@pytest.fixture
def _clean_features() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownItemFeature).where(
                    TeardownItemFeature.item_id.like("review-test-%")
                )
            )
            await session.commit()

    asyncio.run(wipe())
    yield
    asyncio.run(wipe())


@pytest.fixture
def fake_source() -> Iterator[_FakeSource]:
    """把 yyt-metrics 注入口换成假实现，用完还原成真实实现。"""
    try:
        original = get_yyt_metrics_source()
    except Exception:  # noqa: BLE001 - 未装配时没有可还原的实现
        original = None
    reset_yyt_metrics_source()
    source = _FakeSource(
        metrics={
            "v-high": _metrics("v-high", 2000.0),
            "v-mid": _metrics("v-mid", 800.0),
            "v-low": _metrics("v-low", 100.0),
        },
        profiles={
            "v-high": _profile("v-high", "官方号", "2611（紫霞仙子）"),
            "v-mid": _profile("v-mid", "内衣号", "3030（软黄金）"),
            "v-low": _profile("v-low", "优丽号", "3031（汕头）"),
        },
        daily={
            "v-high": _daily("v-high", 200.0),
            "v-mid": _daily("v-mid", 80.0),
        },
    )
    register_yyt_metrics_source(source)
    try:
        yield source
    finally:
        reset_yyt_metrics_source()
        if original is not None:
            register_yyt_metrics_source(original)


def _seed() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add_all(
                [
                    _feature("review-test-high", "v-high"),
                    _feature("review-test-mid", "v-mid"),
                    _feature("review-test-low", "v-low"),
                    _feature("review-test-novideo", ""),
                ]
            )
            await session.commit()

    asyncio.run(run())


def _pool() -> list:
    async def run() -> list:
        async with get_session_factory()() as session:
            return await build_pool(session, start_date=START, end_date=END)

    return asyncio.run(run())


def test_pool_joins_metrics_and_dimensions(_clean_features, fake_source) -> None:
    _seed()
    entries = _pool()
    # 消耗门槛把 v-low 挡在外面；没有 yyt_video_id 的条目不进池
    assert [e.item_id for e in entries] == ["review-test-high", "review-test-mid"]
    # 按消耗降序
    assert entries[0].metrics.cost > entries[1].metrics.cost
    # 投放指标来自日明细聚合
    assert entries[0].metrics.rate_3s == 42.0
    assert entries[0].metrics.days == 10
    # 分层维度接上：账号 / 产品 / 主播
    assert entries[0].cate2 == "官方号"
    assert entries[0].cate3 == "2611（紫霞仙子）"
    assert ("口播", "丁慧") in entries[0].tags
    assert entries[1].cate2 == "内衣号"
    # 内容特征来自特征表
    assert entries[0].form_tags == ("口播",)
    assert entries[0].open_tags == ("痛点提问",)
    assert entries[0].segments == (("引出产品", "opening"),)
    assert entries[0].shot_count == 24


def test_pool_sliced_by_week_and_lifecycle(_clean_features, fake_source) -> None:
    _seed()

    async def run(slice_by: str) -> dict:
        async with get_session_factory()() as session:
            return await build_pool_sliced(
                session, start_date=START, end_date=END, slice_by=slice_by
            )

    by_week = asyncio.run(run("week"))
    # 2026-12-01 是周二：12-01~12-06 落 11-30 那一周，12-07~12-10 落 12-07 那一周
    assert sorted(by_week) == ["2026-11-30", "2026-12-07"]
    assert len(by_week["2026-11-30"]) == 2
    assert len(by_week["2026-12-07"]) == 2
    # 指标按片重算：11-30 那周有 6 天，12-07 那周有 4 天
    assert by_week["2026-11-30"][0].metrics.days == 6
    assert by_week["2026-12-07"][0].metrics.days == 4

    by_life = asyncio.run(run("lifecycle"))
    assert sorted(by_life) == ["day1_3", "day4_7", "day8_plus"]
    assert by_life["day1_3"][0].metrics.days == 3
    assert by_life["day4_7"][0].metrics.days == 4
    assert by_life["day8_plus"][0].metrics.days == 3


def test_pool_sliced_rejects_unknown_slice(_clean_features, fake_source) -> None:
    _seed()

    async def run() -> None:
        async with get_session_factory()() as session:
            await build_pool_sliced(
                session, start_date=START, end_date=END, slice_by="nope"
            )

    with pytest.raises(BadRequest):
        asyncio.run(run())


def test_min_cost_is_configurable(_clean_features, fake_source) -> None:
    _seed()

    async def run() -> list:
        async with get_session_factory()() as session:
            return await build_pool(session, start_date=START, end_date=END, min_cost=50.0)

    entries = asyncio.run(run())
    assert [e.item_id for e in entries] == [
        "review-test-high",
        "review-test-mid",
        "review-test-low",
    ]
    assert DEFAULT_MIN_COST == 500.0


async def test_feature_sync_helpers_update_existing_rows(_clean_features: None) -> None:
    """投放关联变化同步 yyt_video_id；报告改写按当前 result 重建特征行。"""
    from modules.teardown.features import (
        build_item_feature,
        refresh_item_feature_for_report,
        sync_item_feature_video_ids,
        upsert_item_feature,
    )
    from modules.teardown.models import TeardownItem

    item_id = "review-test-sync"
    async with get_session_factory()() as session:
        item = TeardownItem(
            id=item_id,
            title="同步测试",
            duration_sec=12.5,
            storage_key=f"teardown/uploads/{item_id}.mp4",
            cover_seed="up-sync",
            import_status="ready",
        )
        session.add(item)
        await session.flush()
        await upsert_item_feature(
            session,
            build_item_feature(
                item_id=item_id,
                yyt_video_id="v-old",
                report_id="r-old",
                template_revision=1,
                duration_sec=12.5,
                result=None,
            ),
        )
        item.yyt_video_id = "v-new"
        await sync_item_feature_video_ids(session, {item_id: "v-new"})
        await refresh_item_feature_for_report(
            session,
            item_id=item_id,
            report_id="r-new",
            template_revision=5,
            result={
                "video_tags": [
                    {
                        "group_name": "手法·开头",
                        "tags": [{"tag_id": "t-26", "name": "痛点提问"}],
                    }
                ],
                "video_fields": [{"key": "hook_5s", "value": "新钩子"}],
                "structure_segments": [],
                "shots": [],
            },
        )
        await session.commit()
        row = await session.get(TeardownItemFeature, item_id)
        assert row is not None
        assert row.yyt_video_id == "v-new"
        assert row.report_id == "r-new"
        assert row.template_revision == 5
        assert row.open_tags == ["痛点提问"]
        assert row.hook_5s == "新钩子"
        await session.delete(row)
        await session.delete(item)
        await session.commit()
