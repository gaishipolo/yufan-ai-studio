"""用量花费接口与明细里的花费列。

覆盖：

1. **形状**：`{summary, trend, byUser, byTemplate}`。
2. **趋势补零**：来源只报有数据的桶（`infra.billing.read` 不补零），接口按
   `Asia/Shanghai` 日历（周取周一）补满，否则折线会「跳过」没花钱的那天。
3. **越权降级**：没有 `usage:read:all` 却传 `scope=all`，端口只收到本人。
4. **端口缺失 / 读失败**：中性值（全零汇总 + 补零趋势），不 500。
5. **明细带花费与模板**：批量一次取数、逐条映射；读失败按未知。
6. **同一套日历**：事件按上海归日，补零轴也按上海 —— 跨上海零点的 UTC 夜晚
   时间必须落在次日桶里，轴上不能多出区间外的列。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import admin_headers, make_user
from test_usage_api import _insert_image, _insert_video, _range

from core.ports.billing import (
    BillingSample,
    CostAggregate,
    CostBucket,
    CostGroup,
    TaskCost,
    register_billing,
    reset_billing,
)
from infra.billing import store

TODAY = datetime.now(UTC).date()


def _shanghai_days(start: date, end: date) -> list[str]:
    """UTC 日期区间在 `Asia/Shanghai` 日历上覆盖到的全部日期。

    区间右端是 `end` 当天 23:59:59 UTC，换算到上海已经是次日 07:59，所以
    「最后一天」是 `end + 1`。这不是多出来的一列，而是区间尾巴所在的上海日。
    """
    first, last = start, end + timedelta(days=1)
    span = (last - first).days + 1
    return [(first + timedelta(days=offset)).isoformat() for offset in range(span)]


def _shanghai_mondays(start: date, end: date) -> list[str]:
    """周粒度的轴：从 `start` 所在周的周一到 `end + 1` 之前的每个周一。"""
    cursor = start - timedelta(days=start.weekday())
    last = end + timedelta(days=1)
    keys: list[str] = []
    while cursor <= last:
        keys.append(cursor.isoformat())
        cursor += timedelta(days=7)
    return keys


def _delete_events(task_ids: list[str]) -> None:
    """删掉本文件落的计费事件：真实端口按全表聚合，残留会串进别人的断言。"""
    if not task_ids:
        return

    async def run() -> None:
        from sqlalchemy import delete

        from db.billing_events import GenerationChargeEvent
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            await session.execute(
                delete(GenerationChargeEvent).where(
                    GenerationChargeEvent.task_id.in_(task_ids)
                )
            )
            await session.commit()

    asyncio.run(run())


def _delete_rows(rows: list[tuple[str, str]]) -> None:
    """删掉本文件造的记录：测试库是会话级共享的，留着会串进别人的计数断言。"""
    if not rows:
        return

    async def run() -> None:
        from sqlalchemy import delete

        from db.session import get_session_factory
        from modules.image.models import ImageJob
        from modules.task.models import VideoTask

        async with get_session_factory()() as session:
            for kind, record_id in rows:
                model = VideoTask if kind == "video" else ImageJob
                await session.execute(delete(model).where(model.id == record_id))
            await session.commit()

    asyncio.run(run())


@pytest.fixture
def created() -> Iterator[list[tuple[str, str]]]:
    rows: list[tuple[str, str]] = []
    yield rows
    _delete_rows(rows)


class _Port:
    """最小可用的计费端口：记录调用、按构造返回值。"""

    def __init__(
        self,
        aggregate: CostAggregate | None = None,
        *,
        cost_boom: bool = False,
        usage_boom: bool = False,
    ) -> None:
        self._aggregate = aggregate
        self._cost_boom = cost_boom
        self._usage_boom = usage_boom
        self.queries: list[Any] = []
        self.cost_calls: list[tuple[str, tuple[str, ...]]] = []

    async def record_sample(self, **_: Any) -> None:
        return None

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, TaskCost]:
        self.cost_calls.append((source, tuple(task_ids)))
        if self._cost_boom:
            raise RuntimeError("billing read failed")
        return {}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> CostAggregate:
        self.queries.append(query)
        if self._usage_boom:
            raise RuntimeError("billing read failed")
        assert self._aggregate is not None
        return self._aggregate

    async def pending_settlements(self, **_: Any) -> tuple[Any, ...]:
        return ()

    async def recent_settled(self, **_: Any) -> tuple[Any, ...]:
        return ()


def _aggregate(*, bucket: str, owner_id: str | None) -> CostAggregate:
    return CostAggregate(
        total_fen=1200,
        actual_fen=1000,
        converted_fen=200,
        covered_tasks=3,
        uncovered_tasks=1,
        trend=(CostBucket(bucket, 1200, 1000, 200),),
        by_user=(CostGroup(owner_id or "u1", "我", 1200, 1000, 200, 3),),
        by_template=(CostGroup("tpl-a", "模板 A", 1200, 1000, 200, 3),),
    )


@pytest.fixture
def port() -> Any:
    """装上假端口；用例结束后由 conftest 夹具把真实实现注册回去。"""
    reset_billing()
    impl = _Port(_aggregate(bucket=TODAY.isoformat(), owner_id=None))
    register_billing(impl)
    yield impl
    reset_billing()


def _headers(client: TestClient, permissions: list[str]) -> dict[str, str]:
    admin = admin_headers(client)
    _, headers = make_user(client, admin, permissions)
    return headers


# --------------------------------------------------------------------------- #
# 形状与映射
# --------------------------------------------------------------------------- #
def test_usage_cost_route_shape(client: TestClient, port: Any) -> None:
    headers = _headers(client, ["usage:read"])
    response = client.get("/api/v1/usage/cost", headers=headers, params={"scope": "mine"})
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert set(body) == {"summary", "trend", "byUser", "byTemplate"}
    assert set(body["summary"]) >= {
        "totalFen",
        "actualFen",
        "convertedFen",
        "coveredTasks",
        "uncoveredTasks",
    }


def test_usage_cost_maps_aggregate(client: TestClient, port: Any) -> None:
    user, headers = make_user(client, admin_headers(client), ["usage:read"])
    start = TODAY - timedelta(days=1)
    body = (
        client.get(
            "/api/v1/usage/cost",
            headers=headers,
            params={"start": start.isoformat(), "end": TODAY.isoformat()},
        ).json()["data"]
    )
    assert body["summary"] == {
        "totalFen": 1200,
        "actualFen": 1000,
        "convertedFen": 200,
        "coveredTasks": 3,
        "uncoveredTasks": 1,
    }
    trend = {point["bucket"]: point for point in body["trend"]}
    assert trend[TODAY.isoformat()]["amountFen"] == 1200
    assert trend[TODAY.isoformat()]["actualFen"] == 1000
    assert trend[TODAY.isoformat()]["convertedFen"] == 200
    # 没花钱的那天补零，不是缺席
    assert trend[start.isoformat()]["amountFen"] == 0
    assert [point["bucket"] for point in body["trend"]] == sorted(trend)

    assert body["byUser"][0] == {
        "key": "u1",
        "label": "我",
        "amountFen": 1200,
        "actualFen": 1000,
        "convertedFen": 200,
        "tasks": 3,
    }
    assert body["byTemplate"][0]["key"] == "tpl-a"
    assert body["byTemplate"][0]["label"] == "模板 A"

    query = port.queries[-1]
    assert query.granularity == "day"
    assert query.start_at == datetime.combine(start, datetime.min.time(), tzinfo=UTC)
    # 默认 scope=mine：只查本人
    assert query.owner_id == user["id"]


def test_usage_cost_zero_fills_days(client: TestClient) -> None:
    """端口只报有数据的桶（空表就是零个桶）：接口仍按上海日历补满区间。"""
    reset_billing()
    register_billing(_Port(CostAggregate(0, 0, 0, 0, 0, (), (), ())))
    try:
        headers = _headers(client, ["usage:read"])
        body = (
            client.get("/api/v1/usage/cost", headers=headers, params=_range(7)).json()["data"]
        )
    finally:
        reset_billing()
    buckets = [point["bucket"] for point in body["trend"]]
    assert buckets == _shanghai_days(TODAY - timedelta(days=6), TODAY)
    assert all(point["amountFen"] == 0 for point in body["trend"])


def test_usage_cost_zero_fills_weeks_on_mondays(client: TestClient) -> None:
    """周粒度的桶键是周一，补零轴也按周走（与读模型的周归日同一口径）。"""
    reset_billing()
    register_billing(_Port(CostAggregate(0, 0, 0, 0, 0, (), (), ())))
    try:
        headers = _headers(client, ["usage:read"])
        body = (
            client.get(
                "/api/v1/usage/cost",
                headers=headers,
                params={**_range(21), "granularity": "week"},
            ).json()["data"]
        )
    finally:
        reset_billing()
    buckets = [point["bucket"] for point in body["trend"]]
    assert buckets == _shanghai_mondays(TODAY - timedelta(days=20), TODAY)
    assert all(datetime.fromisoformat(bucket).weekday() == 0 for bucket in buckets)


# --------------------------------------------------------------------------- #
# 数据范围
# --------------------------------------------------------------------------- #
def test_usage_cost_scope_all_is_downgraded_without_permission(client: TestClient) -> None:
    reset_billing()
    impl = _Port(_aggregate(bucket=TODAY.isoformat(), owner_id=None))
    register_billing(impl)
    try:
        user, headers = make_user(client, admin_headers(client), ["usage:read"])
        response = client.get(
            "/api/v1/usage/cost", headers=headers, params={**_range(), "scope": "all"}
        )
        assert response.status_code == 200, response.text
        assert impl.queries[0].owner_id == user["id"]
    finally:
        reset_billing()


def test_usage_cost_scope_all_with_permission_queries_everyone(client: TestClient) -> None:
    reset_billing()
    impl = _Port(_aggregate(bucket=TODAY.isoformat(), owner_id=None))
    register_billing(impl)
    try:
        headers = _headers(client, ["usage:read:all"])
        client.get("/api/v1/usage/cost", headers=headers, params={**_range(), "scope": "all"})
        assert impl.queries[0].owner_id is None
    finally:
        reset_billing()


# --------------------------------------------------------------------------- #
# 端口缺失 / 读失败
# --------------------------------------------------------------------------- #
def test_usage_cost_without_port_is_neutral(client: TestClient) -> None:
    """端口没接上：汇总全零，但趋势**照样按区间补零** —— 折线要有轴才画得出来。"""
    reset_billing()
    headers = _headers(client, ["usage:read"])
    response = client.get("/api/v1/usage/cost", headers=headers, params=_range(7))
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["summary"] == {
        "totalFen": 0,
        "actualFen": 0,
        "convertedFen": 0,
        "coveredTasks": 0,
        "uncoveredTasks": 0,
    }
    assert [point["bucket"] for point in body["trend"]] == _shanghai_days(
        TODAY - timedelta(days=6), TODAY
    )
    assert all(
        point == {
            "bucket": point["bucket"],
            "amountFen": 0,
            "actualFen": 0,
            "convertedFen": 0,
        }
        for point in body["trend"]
    )
    assert body["byUser"] == [] and body["byTemplate"] == []


def test_usage_cost_degrades_when_port_read_fails(client: TestClient) -> None:
    """读失败：与端口缺失同一份中性值（趋势仍是补零的轴，不是空数组）。"""
    reset_billing()
    register_billing(_Port(usage_boom=True))
    try:
        headers = _headers(client, ["usage:read"])
        response = client.get("/api/v1/usage/cost", headers=headers, params=_range(7))
        assert response.status_code == 200, response.text
        body = response.json()["data"]
    finally:
        reset_billing()
    assert body["summary"]["totalFen"] == 0
    assert [point["bucket"] for point in body["trend"]] == _shanghai_days(
        TODAY - timedelta(days=6), TODAY
    )
    assert all(point["amountFen"] == 0 for point in body["trend"])


def test_usage_cost_ignores_buckets_outside_the_axis(client: TestClient) -> None:
    """端口给了区间外的桶：不留成多出来的一列（同一口径下它不该出现）。"""
    reset_billing()
    register_billing(_Port(_aggregate(bucket="2026-12-05", owner_id=None)))
    try:
        headers = _headers(client, ["usage:read"])
        body = (
            client.get(
                "/api/v1/usage/cost",
                headers=headers,
                params={"start": "2026-12-03", "end": "2026-12-03"},
            ).json()["data"]
        )
    finally:
        reset_billing()
    assert [point["bucket"] for point in body["trend"]] == ["2026-12-03", "2026-12-04"]
    assert body["summary"]["totalFen"] == 1200
    assert all(point["amountFen"] == 0 for point in body["trend"])


def test_usage_cost_buckets_events_on_the_shanghai_calendar(
    client: TestClient,
) -> None:
    """UTC 2026-12-03 20:30 已是上海 12-04：钱落在上海那天，补零轴也包含它。

    走真实端口（conftest 在 import 期注册了 `infra.billing.read`），而不是
    让假端口自报一个桶 —— 这样「事件归日」与「补零轴」两件事才真的对上。
    """
    user, headers = make_user(client, admin_headers(client), ["usage:read"])
    task_id = "cost-midnight-axis"
    asyncio.run(
        store.append_event(
            source="video",
            task_id=task_id,
            owner_id=user["id"],
            provider="libtv",
            model=None,
            template_key=None,
            template_version=None,
            template_name=None,
            billing_mode=None,
            task_state="succeeded",
            sample=BillingSample("money", Decimal("12.34"), "cny_yuan", "settled", "e-midnight"),
            occurred_at=datetime(2026, 12, 3, 20, 30, tzinfo=UTC),
        )
    )
    try:
        body = (
            client.get(
                "/api/v1/usage/cost",
                headers=headers,
                params={"start": "2026-12-03", "end": "2026-12-03"},
            ).json()["data"]
        )
    finally:
        _delete_events([task_id])
    trend = {point["bucket"]: point for point in body["trend"]}
    assert list(trend) == ["2026-12-03", "2026-12-04"]
    assert trend["2026-12-03"]["amountFen"] == 0
    assert trend["2026-12-04"]["amountFen"] == 1234


# --------------------------------------------------------------------------- #
# 明细里的花费与模板
# --------------------------------------------------------------------------- #
def test_usage_records_carry_template_and_cost(
    client: TestClient, created: list[tuple[str, str]]
) -> None:
    reset_billing()
    impl = _Port()
    register_billing(impl)
    try:
        user, headers = make_user(client, admin_headers(client), ["usage:read"])
        moment = datetime.now(UTC) - timedelta(days=1)
        video_id = _insert_video(
            author_id=user["id"],
            author_name="我",
            status="completed",
            created_at=moment,
            template_key="tpl-a",
            template_name="模板 A",
            template_version=1,
        )
        created.append(("video", video_id))
        # 端口只给这一条视频一个花费：断言「按 id 映射」而不是造真实事件。
        impl_cost = TaskCost(250, "settled", "credits", True, 30, moment)

        async def fake_task_costs(*, source: str, task_ids: Any) -> dict[str, TaskCost]:
            impl.cost_calls.append((source, tuple(task_ids)))
            if video_id in task_ids:
                return {video_id: impl_cost}
            return {}

        impl.task_costs = fake_task_costs  # type: ignore[method-assign]

        items = (
            client.get("/api/v1/usage/records", headers=headers, params=_range())
            .json()["data"]["items"]
        )
        row = next(item for item in items if item["id"] == video_id)
        assert row["templateKey"] == "tpl-a"
        assert row["templateName"] == "模板 A"
        assert row["cost"] == {
            "amountFen": 250,
            "state": "settled",
            "kind": "credits",
            "converted": True,
            "refundedFen": 30,
            "occurredAt": moment.isoformat().replace("+00:00", "Z"),
        }
        # 两个来源各取一次，不逐条请求
        assert {source for source, _ids in impl.cost_calls} >= {"video"}
        assert len([call for call in impl.cost_calls if call[0] == "video"]) == 1
    finally:
        reset_billing()


def test_usage_records_without_cost_are_unknown(
    client: TestClient, created: list[tuple[str, str]]
) -> None:
    reset_billing()
    register_billing(_Port())
    try:
        user, headers = make_user(client, admin_headers(client), ["usage:read"])
        moment = datetime.now(UTC) - timedelta(days=1)
        image_id = _insert_image(owner_id=user["id"], status="succeeded", created_at=moment)
        created.append(("image", image_id))
        items = (
            client.get("/api/v1/usage/records", headers=headers, params=_range())
            .json()["data"]["items"]
        )
        row = next(item for item in items if item["id"] == image_id)
        assert row["cost"]["state"] == "unknown"
        assert row["cost"]["amountFen"] is None
        assert row["templateKey"] is None
        assert row["templateName"] is None
    finally:
        reset_billing()


def test_usage_records_degrade_when_cost_read_fails(
    client: TestClient, created: list[tuple[str, str]]
) -> None:
    reset_billing()
    register_billing(_Port(cost_boom=True))
    try:
        user, headers = make_user(client, admin_headers(client), ["usage:read"])
        video_id = _insert_video(
            author_id=user["id"],
            author_name="我",
            status="completed",
            created_at=datetime.now(UTC) - timedelta(days=1),
        )
        created.append(("video", video_id))
        response = client.get("/api/v1/usage/records", headers=headers, params=_range())
        assert response.status_code == 200, response.text
        assert all(item["cost"]["state"] == "unknown" for item in response.json()["data"]["items"])
    finally:
        reset_billing()