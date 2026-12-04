"""生成花费的写入与读取端口。

计费数据的唯一所有者是 `infra.billing`，这里只放契约。未注册实现时
`billing()` 返回 `None`，调用方必须按「没有计费数据」处理（中性值），
不能报错 —— 任务中心与看板要显示「暂无花费数据」而不是 500。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol

from core.ports.host import Port

BillingKind = Literal["credits", "money"]
BillingUnit = Literal["credit", "cny_yuan", "cny_fen"]
BillingStage = Literal["estimate", "settled", "refund"]
CostState = Literal["settled", "estimate", "unknown"]
EstimateScope = Literal["version", "key", "insufficient"]


@dataclass(frozen=True, slots=True)
class BillingSample:
    """驱动解析供应商响应得到的一次消耗。"""

    kind: BillingKind
    value: Decimal
    unit: BillingUnit
    stage: BillingStage
    external_ref: str | None = None


@dataclass(frozen=True, slots=True)
class TaskCost:
    amount_fen: int | None
    state: CostState
    kind: BillingKind | None
    converted: bool
    refunded_fen: int
    occurred_at: datetime | None


@dataclass(frozen=True, slots=True)
class TemplateEstimate:
    amount_fen: int | None
    samples: int
    scope: EstimateScope
    converted_share: float


@dataclass(frozen=True, slots=True)
class CostQuery:
    start_at: datetime
    end_at: datetime
    granularity: Literal["day", "week"]
    owner_id: str | None


@dataclass(frozen=True, slots=True)
class CostBucket:
    bucket: str
    amount_fen: int
    actual_fen: int
    converted_fen: int


@dataclass(frozen=True, slots=True)
class CostGroup:
    key: str
    label: str
    amount_fen: int
    actual_fen: int
    converted_fen: int
    tasks: int


@dataclass(frozen=True, slots=True)
class CostAggregate:
    total_fen: int
    actual_fen: int
    converted_fen: int
    covered_tasks: int
    uncovered_tasks: int
    trend: tuple[CostBucket, ...]
    by_user: tuple[CostGroup, ...]
    by_template: tuple[CostGroup, ...]


@dataclass(frozen=True, slots=True)
class PendingSettlement:
    """有预估但还没有结算值的任务（对账候选）。"""

    source: str
    task_id: str
    owner_id: str
    provider: str
    model: str | None
    external_ref: str | None
    kind: BillingKind
    template_key: str | None
    template_version: str | None
    template_name: str | None
    billing_mode: str | None


@dataclass(frozen=True, slots=True)
class SettledCandidate:
    """已结算、但驱动声明账务可变的任务（对账复查候选）。"""

    source: str
    task_id: str
    owner_id: str
    provider: str
    model: str | None
    external_ref: str | None
    kind: BillingKind
    template_key: str | None
    template_version: str | None
    template_name: str | None
    billing_mode: str | None


class Billing(Protocol):
    async def record_sample(
        self,
        *,
        source: str,
        task_id: str,
        owner_id: str,
        provider: str,
        model: str | None,
        template_key: str | None,
        template_version: str | None,
        template_name: str | None,
        billing_mode: str | None,
        task_state: str | None,
        sample: BillingSample,
        occurred_at: datetime | None = None,
    ) -> None: ...

    async def task_costs(
        self, *, source: str, task_ids: Sequence[str]
    ) -> dict[str, TaskCost]: ...

    async def template_estimate(
        self,
        *,
        key: str,
        version: str | None,
        window_days: int = 30,
        min_samples: int = 3,
    ) -> TemplateEstimate: ...

    async def usage_cost(self, query: CostQuery) -> CostAggregate: ...

    async def pending_settlements(
        self, *, lookback_hours: int = 24, limit: int = 200
    ) -> tuple[PendingSettlement, ...]: ...

    async def recent_settled(
        self, *, providers: Sequence[str], lookback_hours: int = 24, limit: int = 200
    ) -> tuple[SettledCandidate, ...]: ...


_billing: Port[Billing] = Port("billing", multi=False)


def register_billing(impl: Billing) -> Billing:
    return _billing.provide(impl, owner="infra.billing")


def reset_billing() -> None:
    """仅测试使用。"""
    _billing.reset()


def has_billing() -> bool:
    return _billing.has()


def billing() -> Billing | None:
    """没接上实现时返回 `None`，调用方按中性值处理。"""
    return _billing.single()
