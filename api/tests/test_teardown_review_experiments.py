"""内容实验台账接口：建议 → 采纳 → 结果。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping, Sequence

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from core.ports.yyt_metrics import (
    YytDailyPoint,
    YytVideoMetrics,
    YytVideoProfile,
    get_yyt_metrics_source,
    register_yyt_metrics_source,
    reset_yyt_metrics_source,
)
from db.session import get_session_factory
from modules.teardown.models import (
    TeardownExperiment,
    TeardownExperimentItem,
    TeardownItemFeature,
)

START = "2026-12-01"
END = "2026-12-27"
PREFIX = "review-exp-"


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


def _feature(item_id: str, video_id: str, open_tag: str) -> TeardownItemFeature:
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
        self._metrics = {
            "v-exp-1": _metrics("v-exp-1", 1000.0, 58.0),
            "v-exp-2": _metrics("v-exp-2", 1000.0, 54.0),
        }
        self._profiles = {vid: _profile(vid) for vid in self._metrics}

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
        return {}


@pytest.fixture
def _experiment_env() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            exp_ids = list(
                await session.scalars(
                    select(TeardownExperiment.id).where(
                        TeardownExperiment.title.like("exp-test-%")
                    )
                )
            )
            if exp_ids:
                await session.execute(
                    delete(TeardownExperimentItem).where(
                        TeardownExperimentItem.experiment_id.in_(exp_ids)
                    )
                )
                await session.execute(
                    delete(TeardownExperiment).where(TeardownExperiment.id.in_(exp_ids))
                )
            await session.execute(
                delete(TeardownItemFeature).where(TeardownItemFeature.item_id.like(PREFIX + "%"))
            )
            await session.commit()

    asyncio.run(wipe())
    try:
        original = get_yyt_metrics_source()
    except Exception:  # noqa: BLE001 - 未装配时没有可还原的实现
        original = None
    reset_yyt_metrics_source()
    register_yyt_metrics_source(_FakeSource())

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add_all(
                [
                    _feature(PREFIX + "1", "v-exp-1", "新鲜猎奇"),
                    _feature(PREFIX + "2", "v-exp-2", "新鲜猎奇"),
                ]
            )
            await session.commit()

    asyncio.run(seed())
    try:
        yield
    finally:
        reset_yyt_metrics_source()
        if original is not None:
            register_yyt_metrics_source(original)
        asyncio.run(wipe())


def test_experiment_create_list_update_delete(
    client: TestClient, api: str, _experiment_env: None
) -> None:
    headers = admin_headers(client)
    base = api + "/teardown/review/experiments"

    created = client.post(
        base,
        headers=headers,
        json={
            "title": "exp-test-开头用新鲜猎奇",
            "hypothesis": "前 3 秒换个钩子，看 3s 播放率能不能涨",
            "sourceDimension": "open",
            "sourceTerm": "新鲜猎奇",
            "sourceMetric": "rate_3s",
            "sourceLift": 1.16,
            "owner": "丁丽楠",
            "itemIds": [PREFIX + "1", PREFIX + "2"],
        },
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    exp_id = data["id"]
    assert data["status"] == "suggested"
    assert data["sourceDimensionName"] == "手法·开头"
    assert data["sourceMetricName"] == "前 3 秒播放率"
    assert data["owner"] == "丁丽楠"
    assert [x["name"] for x in data["items"]] == ["v-exp-1.mp4", "v-exp-2.mp4"]
    assert data["result"]["n"] == 2
    assert data["result"]["cost"] == 2000.0
    assert data["result"]["metrics"]["rate_3s"] is not None

    lst = client.get(base + f"?startDate={START}&endDate={END}", headers=headers)
    assert lst.status_code == 200, lst.text
    rows = [r for r in lst.json()["data"] if r["id"] == exp_id]
    assert rows and rows[0]["result"]["n"] == 2

    # 不带日期：默认最近 30 天，不报错
    assert client.get(base, headers=headers).status_code == 200

    adopted = client.patch(
        base + f"/{exp_id}", headers=headers, json={"status": "adopted", "owner": "张三"}
    )
    assert adopted.status_code == 200, adopted.text
    d2 = adopted.json()["data"]
    assert d2["status"] == "adopted"
    assert d2["adoptedAt"] is not None
    assert d2["owner"] == "张三"

    done = client.patch(
        base + f"/{exp_id}",
        headers=headers,
        json={
            "status": "done",
            "resultNote": "两周后 3s 播放率 +8%",
            "itemIds": [PREFIX + "1"],
        },
    )
    assert done.status_code == 200, done.text
    d3 = done.json()["data"]
    assert d3["status"] == "done"
    assert d3["resultNote"] == "两周后 3s 播放率 +8%"
    assert len(d3["items"]) == 1
    assert d3["result"]["n"] == 1

    removed = client.delete(base + f"/{exp_id}", headers=headers)
    assert removed.status_code == 200, removed.text
    again = client.get(base, headers=headers)
    assert all(r["id"] != exp_id for r in again.json()["data"])
    assert client.delete(base + f"/{exp_id}", headers=headers).status_code == 404


def test_experiment_validation(
    client: TestClient, api: str, _experiment_env: None
) -> None:
    headers = admin_headers(client)
    base = api + "/teardown/review/experiments"

    # 空白标题：schema 拒收
    assert client.post(base, headers=headers, json={"title": "   "}).status_code in (400, 422)
    # 来源维度 / 指标必须是复盘里的键
    assert (
        client.post(
            base, headers=headers, json={"title": "exp-test-bad", "sourceDimension": "nope"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            base, headers=headers, json={"title": "exp-test-bad", "sourceMetric": "nope"}
        ).status_code
        == 400
    )
    # 关联成片必须存在且有内容特征
    assert (
        client.post(
            base, headers=headers, json={"title": "exp-test-bad", "itemIds": ["ghost-item"]}
        ).status_code
        == 400
    )

    created = client.post(base, headers=headers, json={"title": "exp-test-status"})
    assert created.status_code == 201, created.text
    exp_id = created.json()["data"]["id"]
    bad_status = client.patch(base + f"/{exp_id}", headers=headers, json={"status": "weird"})
    assert bad_status.status_code == 400

    # 只给 startDate 不给 endDate
    assert client.get(base + f"?startDate={START}", headers=headers).status_code == 400
