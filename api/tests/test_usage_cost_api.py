"""用量花费接口与明细里的花费列。

覆盖：

1. **形状**：`{summary, trend, byUser, byTemplate}`。
2. **趋势补零**：来源只报有数据的桶（`infra.billing.read` 不补零），接口要补满，
   否则折线会「跳过」没花钱的那天。
3. **越权降级**：没有 `usage:read:all` 却传 `scope=all`，端口只收到本人。
4. **端口缺失 / 读失败**：中性值，不 500。
5. **明细带花费与模板**：批量一次取数、逐条映射；读失败按未知。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import admin_headers, make_user
from test_usage_api import _insert_image, _insert_video, _range

from core.ports.billing import (
    CostAggregate,
    CostBucket,
    CostGroup,
    TaskCost,
    register_billing,
    reset_billing,
)

TODAY = datetime.now(UTC).date()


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
    """端口只报有数据的桶（空表就是零个桶）：接口仍给满 7 天的零。"""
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
    assert len(buckets) == 7
    assert buckets == sorted(buckets)
    assert all(point["amountFen"] == 0 for point in body["trend"])


def test_usage_cost_zero_fills_weeks_on_mondays(client: TestClient) -> None:
    """周粒度的桶键是周一，补零也要按周走。"""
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
    buckets = [datetime.fromisoformat(point["bucket"]) for point in body["trend"]]
    assert buckets == sorted(buckets)
    assert all(moment.weekday() == 0 for moment in buckets)
    assert len(buckets) >= 3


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
    reset_billing()
    headers = _headers(client, ["usage:read"])
    response = client.get("/api/v1/usage/cost", headers=headers, params=_range())
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["summary"] == {
        "totalFen": 0,
        "actualFen": 0,
        "convertedFen": 0,
        "coveredTasks": 0,
        "uncoveredTasks": 0,
    }
    assert body["trend"] == []
    assert body["byUser"] == [] and body["byTemplate"] == []


def test_usage_cost_degrades_when_port_read_fails(client: TestClient) -> None:
    reset_billing()
    register_billing(_Port(usage_boom=True))
    try:
        headers = _headers(client, ["usage:read"])
        response = client.get("/api/v1/usage/cost", headers=headers, params=_range())
        assert response.status_code == 200, response.text
        assert response.json()["data"]["summary"]["totalFen"] == 0
    finally:
        reset_billing()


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