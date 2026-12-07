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
# 刻意**没有** `correction`：`correction` 只作为**事件表的阶段**存在，由 `infra.billing`
# 的 store 从「同键异值」的结算差额里合成，驱动永远不该、也无法上报一条 correction
# 样本。把 `correction` 加进这个 Literal 会让驱动凭空造出一条修正事件，破坏「净额 =
# Σ amount_fen WHERE stage IN (settled, refund, correction)」里 store 独占的差额语义。
BillingStage = Literal["estimate", "settled", "refund"]
CostState = Literal["settled", "estimate", "unknown"]
#: 模板预估的回退层级：model 当前模型 + 当前版本 / model_key 当前模型跨版本 /
#: version 当前版本跨模型 / key 跨模型跨版本 / insufficient 样本不足。
EstimateScope = Literal["model", "model_key", "version", "key", "insufficient"]
#: 多模型区间里的**单模型**口径：不会出现跨模型的两档。
ModelEstimateScope = Literal["model", "model_key", "insufficient"]


@dataclass(frozen=True, slots=True)
class BillingSample:
    """驱动解析供应商响应得到的一次消耗。

    `stage` 只有 `estimate` / `settled` / `refund` 三种。`correction` **不在**这里：
    它只作为事件表的阶段存在，由 store 从「同键异值」的结算差额合成，
    所以 `correction` 刻意不是 `BillingSample.stage` 的合法取值。

    `external_ref` 永远是**原始任务引用**（供应商给的任务 id），退款与修正都不换它；
    同一 `provider + external_ref + kind + stage="refund"` 下可能有多笔退款，
    幂等键必须再拼 `event_seq` 才能区分，否则第二笔会被静默丢弃或重复扣减。
    """

    kind: BillingKind
    value: Decimal
    unit: BillingUnit
    stage: BillingStage
    external_ref: str | None = None
    #: 供应商给的**单次事件**流水号 / 事件序号。只用于给 `refund`（以及 store 侧合成的
    #: correction）消歧幂等键；`estimate` / `settled` 一般留空。`external_ref` 仍是原始任务引用。
    event_seq: str | None = None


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
class ModelTemplateEstimate:
    """多模型模板里**单个模型**的预估（不回退到别的模型）。"""

    model: str
    amount_fen: int | None
    samples: int
    scope: ModelEstimateScope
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
class _ReconciliationCandidate:
    """对账候选的公共字段（`PendingSettlement` / `SettledCandidate` 共用）。

    两个候选只在**语义**上不同（一个还没结算、一个已结算待复查），携带的字段完全一样。
    字段只声明一次：任何一边要加列就加在这里，不会出现「待结算有、对账复查没有」的漂移。
    """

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
class PendingSettlement(_ReconciliationCandidate):
    """有预估但还没有结算值的任务（对账候选）。"""


@dataclass(frozen=True, slots=True)
class SettledCandidate(_ReconciliationCandidate):
    """已结算、但驱动声明账务可变的任务（对账复查候选）。"""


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
        model: str | None = None,
        window_days: int = 30,
        min_samples: int = 3,
    ) -> TemplateEstimate: ...

    async def template_model_estimates(
        self,
        *,
        key: str,
        version: str | None,
        models: Sequence[str],
        window_days: int = 30,
        min_samples: int = 3,
    ) -> tuple[ModelTemplateEstimate, ...]: ...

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
