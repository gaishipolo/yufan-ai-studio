"""开头实验室（任务 13）：只返回显著结论、复用复盘口径、样本与计算式。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from auth_support import admin_headers, login, suffix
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
from modules.teardown.models import (
    TeardownItem,
    TeardownItemFeature,
    TeardownReportEvidence,
    TeardownScriptSentence,
)

API = "/api/v1/teardown/script-reference/opening-lab"
PREFIX = "olab"


def _metrics(video_id: str, cost: float, rate_3s: float, rate_5s: float) -> YytVideoMetrics:
    return YytVideoMetrics(
        video_id=video_id,
        days=10,
        cost=cost,
        pay=cost * 4,
        orders=10,
        shows=1000,
        clicks=50,
        converts=10,
        plays=1000,
        play_over=5,
        likes=1,
        comments=1,
        follows=1,
        rate_2s=rate_3s + 5.0,
        rate_3s=rate_3s,
        rate_5s=rate_5s,
        rate_10s=rate_5s - 5.0,
    )


class _FakeSource:
    def __init__(self) -> None:
        self.metrics: dict[str, YytVideoMetrics] = {}

    async def aggregate_videos(
        self, *, video_ids: list[str], start_date: str, end_date: str
    ) -> dict[str, YytVideoMetrics]:
        wanted = set(video_ids)
        return {k: v for k, v in self.metrics.items() if k in wanted}

    async def get_profiles(self, *, video_ids: list[str]) -> dict[str, YytVideoProfile]:
        return {}

    async def get_daily_series(
        self, *, video_ids: list[str], start_date: str, end_date: str
    ) -> dict[str, list[YytDailyPoint]]:
        return {}


@pytest.fixture()
def fake_yyt() -> Iterator[_FakeSource]:
    src = _FakeSource()
    try:
        original = get_yyt_metrics_source()
    except Exception:  # noqa: BLE001
        original = None
    reset_yyt_metrics_source()
    register_yyt_metrics_source(src)
    try:
        yield src
    finally:
        reset_yyt_metrics_source()
        if original is not None:
            register_yyt_metrics_source(original)


@pytest.fixture()
def clean_olab() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownItemFeature).where(
                    TeardownItemFeature.item_id.like(PREFIX + "%")
                )
            )
            await session.execute(
                delete(TeardownReportEvidence).where(
                    TeardownReportEvidence.report_id.like(PREFIX + "%")
                )
            )
            await session.execute(
                delete(TeardownScriptSentence).where(
                    TeardownScriptSentence.item_id.like(PREFIX + "%")
                )
            )
            await session.execute(
                delete(TeardownItem).where(TeardownItem.id.like(PREFIX + "%"))
            )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _user_headers(client: TestClient, admin: dict[str, str], perms: list[str]) -> dict[str, str]:
    code = "olab" + suffix()
    role = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert role.status_code == 201, role.text
    created = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role.json()["data"]["id"]],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    return login(client, code, "pass-12345")


def _seed(fake_yyt: _FakeSource) -> dict[str, str]:
    token = suffix()
    special_item = f"{PREFIX}special{token}"
    special_report = f"{PREFIX}rep{token}"

    async def run() -> None:
        async with get_session_factory()() as session:
            # 8 条「悬念」（第一条为特殊样本，消耗 2000；其余 7 条 1000）
            for i in range(8):
                item_id = special_item if i == 0 else f"{PREFIX}x{i}{token}"
                video_id = f"{PREFIX}vx{i}{token}"
                report_id = special_report if i == 0 else f"{PREFIX}rx{i}{token}"
                cost = 2000.0 if i == 0 else 1000.0
                fake_yyt.metrics[video_id] = _metrics(video_id, cost, 60.0, 40.0)
                session.add(
                    TeardownItem(id=item_id, title="悬念样本视频" if i == 0 else f"悬念{i}")
                )
                session.add(
                    TeardownItemFeature(
                        item_id=item_id,
                        yyt_video_id=video_id,
                        report_id=report_id,
                        open_tags=["悬念"],
                    )
                )
            # 8 条「平铺」
            for i in range(8):
                item_id = f"{PREFIX}f{i}{token}"
                video_id = f"{PREFIX}vf{i}{token}"
                fake_yyt.metrics[video_id] = _metrics(video_id, 1000.0, 40.0, 20.0)
                session.add(TeardownItem(id=item_id, title=f"平铺{i}"))
                session.add(
                    TeardownItemFeature(
                        item_id=item_id,
                        yyt_video_id=video_id,
                        report_id=f"{PREFIX}rf{i}{token}",
                        open_tags=["平铺"],
                    )
                )
            # 3 条「冷门」：样本不足（< 8）→ 不应出现
            for i in range(3):
                item_id = f"{PREFIX}l{i}{token}"
                video_id = f"{PREFIX}vl{i}{token}"
                fake_yyt.metrics[video_id] = _metrics(video_id, 600.0, 70.0, 50.0)
                session.add(TeardownItem(id=item_id, title=f"冷门{i}"))
                session.add(
                    TeardownItemFeature(
                        item_id=item_id,
                        yyt_video_id=video_id,
                        report_id=f"{PREFIX}rl{i}{token}",
                        open_tags=["冷门"],
                    )
                )
            session.add(
                TeardownReportEvidence(
                    report_id=special_report,
                    payload={
                        "shots": [
                            {"index": 1, "frames": {"stripKey": "teardown/frames/olab/s1.jpg"}}
                        ]
                    },
                )
            )
            session.add(
                TeardownScriptSentence(
                    report_id=special_report,
                    item_id=special_item,
                    segment_label="痛点共情",
                    sentence_index=0,
                    text="喂完奶胸型回不去？",
                )
            )
            await session.commit()

    asyncio.run(run())
    return {"special_report": special_report, "special_item": special_item}


def test_opening_lab_only_significant_with_formula_and_samples(
    client: TestClient, clean_olab: None, fake_yyt: _FakeSource
) -> None:
    ids = _seed(fake_yyt)
    headers = admin_headers(client)
    resp = client.get(
        API,
        params={"startDate": "2026-12-01", "endDate": "2026-12-27"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["startDate"] == "2026-12-01" and data["endDate"] == "2026-12-27"
    assert data["minCost"] == 500.0
    assert data["poolN"] == 19 and data["poolCost"] == 18800.0

    conclusions = data["conclusions"]
    keys = {(c["term"], c["metric"]) for c in conclusions}
    assert ("悬念", "rate_3s") in keys and ("悬念", "rate_5s") in keys
    assert ("平铺", "rate_3s") in keys
    # 样本不足（3 条 < 8）的「冷门」完全不出现，不暗示方向
    assert all(c["term"] != "冷门" for c in conclusions)

    top = next(c for c in conclusions if c["term"] == "悬念" and c["metric"] == "rate_3s")
    assert top["metricName"] == "前 3 秒播放率"
    assert top["n"] == 8 and top["cost"] == 9000.0
    # 组内加权 60%；池内加权按播放量加权
    assert abs(top["value"] - 60.0) < 1e-3
    expected_base = (8 * 1000 * 60 + 8 * 1000 * 40 + 3 * 1000 * 70) / (19 * 1000)
    assert abs(top["base"] - round(expected_base, 6)) < 1e-4
    assert abs(top["lift"] - top["value"] / top["base"]) < 1e-3
    assert top["ciLow"] > 1.0 and top["ciLow"] < top["lift"] < top["ciHigh"]
    assert "lift" in top["formula"] and "95% 置信区间" in top["formula"]
    assert "样本 8 条" in top["formula"] and "合计消耗 9000 元" in top["formula"]

    samples = top["samples"]
    assert len(samples) == 6
    first = samples[0]
    assert first["itemId"] == ids["special_item"]
    assert first["reportId"] == ids["special_report"]
    assert first["title"] == "悬念样本视频"
    assert first["firstSentence"] == "喂完奶胸型回不去？"
    assert first["firstSegment"] == "痛点共情"
    assert isinstance(first["shotImageUrl"], str)
    assert first["cost"] == 2000.0

    # 平铺是显著负向（置信区间整体 < 1）
    flat = next(c for c in conclusions if c["term"] == "平铺" and c["metric"] == "rate_3s")
    assert flat["lift"] < 1.0 and flat["ciHigh"] < 1.0
    # 结论按 lift 降序
    lifts = [c["lift"] for c in conclusions]
    assert lifts == sorted(lifts, reverse=True)

    # 权限与非法区间
    no_perm = _user_headers(client, headers, [])
    assert client.get(API, headers=no_perm).status_code == 403
    assert (
        client.get(
            API,
            params={"startDate": "2026-12-27", "endDate": "2026-12-01"},
            headers=headers,
        ).status_code
        == 400
    )
