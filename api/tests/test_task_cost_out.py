"""任务出参带花费：净额、来源标记、免费覆盖。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from core.ports.billing import TaskCost, register_billing, reset_billing


class _Port:
    def __init__(self, costs: dict[str, TaskCost]) -> None:
        self._costs = costs
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def record_sample(self, **_: Any) -> None:
        return None

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, TaskCost]:
        self.calls.append((source, tuple(task_ids)))
        return {item: self._costs[item] for item in task_ids if item in self._costs}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> Any:
        return None

    async def pending_settlements(self, **_: Any) -> tuple[Any, ...]:
        return ()

    async def recent_settled(self, **_: Any) -> tuple[Any, ...]:
        return ()


@pytest.fixture()
def port() -> Any:
    reset_billing()
    impl = _Port(
        {
            "t1": TaskCost(500, "settled", "credits", True, 0, datetime.now(tz=UTC)),
            # 免费队列常见的形状：端口有这条记录，但没有金额。
            "t_free": TaskCost(None, "unknown", None, False, 0, None),
            # 扣过又全额退回：净额 0，`refunded_fen` 记着退了多少。
            "t_zero": TaskCost(0, "settled", "credits", True, 800, datetime.now(tz=UTC)),
            # 供应商明确上报 0 元（Agnes 免费）：结算 0，没有退款。
            "t_free_provider": TaskCost(0, "settled", "money", False, 0, datetime.now(tz=UTC)),
        }
    )
    register_billing(impl)
    yield impl
    reset_billing()


def test_task_out_carries_cost(port: Any) -> None:
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t1", billing_mode="credits"))
    assert out.amount_fen == 500
    assert out.state == "settled"
    assert out.converted is True


def test_free_billing_mode_without_amount_is_free(port: Any) -> None:
    """免费队列且端口没给金额：按定义没花钱，出参说 `free`。"""
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t_free", billing_mode="free"))
    assert out.state == "free"
    assert out.amount_fen is None


def test_free_billing_mode_with_amount_keeps_charge(port: Any) -> None:
    """免费队列却真记了一笔钱：异常必须暴露成 settled + 金额，不能被盖成 free。"""
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t1", billing_mode="free"))
    assert out.state == "settled"
    assert out.amount_fen == 500


def test_free_billing_mode_with_zero_net_stays_settled(port: Any) -> None:
    """免费队列只要有净额记录就照抄端口：0 元显示 0 元，不盖成「免费」。"""
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t_zero", billing_mode="free"))
    assert out.state == "settled"
    assert out.amount_fen == 0
    assert out.refunded_fen == 800


def test_zero_settled_without_refund_stays_settled(port: Any) -> None:
    """供应商上报 0 元（免费或付费）统一显示 `¥0.00`，不改写成 `free`。"""
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(
        service._cost_out(source="image", task_id="t_free_provider", billing_mode=None)
    )
    assert out.state == "settled"
    assert out.amount_fen == 0


def test_zero_net_outside_free_mode_stays_settled(port: Any) -> None:
    """零净额只在免费队列里算「免费」；付费队列退光了仍是已结算的 0。"""
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t_zero", billing_mode="credits"))
    assert out.state == "settled"
    assert out.amount_fen == 0


def test_unknown_task_is_unknown(port: Any) -> None:
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="nope", billing_mode=None))
    assert out.state == "unknown"
    assert out.amount_fen is None


class _FailingPort(_Port):
    """读路径炸掉：等价于计费事件表被删 / 迁移没跑 / 数据库抖动。"""

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, TaskCost]:
        raise RuntimeError(f"no such table: billing_events (source={source})")


def test_billing_read_failure_degrades_to_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """计费是次要数据源：读不出来只能给「未知」，不能让任务中心整页 500。"""
    from modules.task.service import TaskService

    monkeypatch.setattr("modules.task.service.billing", lambda: _FailingPort({}))
    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t1", billing_mode="credits"))
    assert out.state == "unknown"
    assert out.amount_fen is None


def test_present_many_reads_costs_in_one_batch(port: Any) -> None:
    """一页 24 条不能变成 24 次端口往返；免费覆盖也要在批量路径上生效。"""
    from types import SimpleNamespace

    from modules.task.schema import TaskOut
    from modules.task.service import TaskService

    now = datetime.now(tz=UTC)

    def _out(task: Any, *, favorited: bool = False) -> TaskOut:
        return TaskOut(
            id=task.id,
            title="批量",
            status="completed",
            model="m",
            duration_sec=1,
            aspect_ratio="9:16",
            author_id="u1",
            created_at=now,
            updated_at=now,
            favorited=favorited,
        )

    async def _favorites(owner: str, ids: Any) -> set[str]:
        return set()

    async def _variants(ids: Any) -> dict[str, Any]:
        return {}

    async def _material_tags(actor: Any, tasks: Any) -> dict[str, list[str]]:
        return {}

    tasks = [
        SimpleNamespace(id="t1", billing_mode="credits"),
        SimpleNamespace(id="t2", billing_mode="free"),
    ]
    service = TaskService.__new__(TaskService)
    service.repo = SimpleNamespace(favorite_task_ids=_favorites)
    service.to_out = _out
    service.subtitle_variants = _variants
    # 素材标签是另一条批量通道（走资产库端口），这里与本用例无关，替掉它。
    service.material_tags_many = _material_tags

    outs = asyncio.run(service.present_many(tasks, SimpleNamespace(id="u1")))

    assert port.calls == [("video", ("t1", "t2"))]
    assert [out.cost.state for out in outs] == ["settled", "free"]
    assert outs[0].cost.amount_fen == 500
