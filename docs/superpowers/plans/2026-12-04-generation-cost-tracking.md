# 生成花费统计 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让每次生成都有可解释的花费（实付 / 折算 / 预估 / 未知 / 免费），并在任务中心、模板库右侧栏、用量看板三处展示。

**Architecture:** 驱动在解析供应商响应时把消耗挂到 `GenerationProgress.billing`；`generation/runner.py` 通过新端口 `core.ports.billing` 落只追加事件；框架层 `infra/billing` 是计费数据的唯一所有者（事件表、比例快照、净额 / 模板预估 / 看板聚合 / 待结算候选）；`task` / `image` / `usage` / `template_pack` 各自暴露读接口并经端口取数；`model_driver` 拥有运维页积分比例配置项与对账周期任务。

**Tech Stack:** Python 3.11+、SQLAlchemy 2 async、Alembic、FastAPI、pydantic（`core.schema.CamelModel`）、React 18 + Vite + React Query + Vitest。

**Spec:** `docs/superpowers/specs/2026-12-04-generation-cost-tracking-design.md`

## Global Constraints

- 金额一律整数「分」；`Decimal` 只在归一化瞬间使用，四舍五入用 `ROUND_HALF_UP`；全部人民币，不做汇率层。
- 事件**只追加**：不改历史、不删除；净额 = `Σ amount_fen WHERE stage IN (settled, refund, correction)`；`estimate` 不计入净额。
- 幂等键 = `provider + external_ref(或 task_id) + kind + stage`；`refund` / `correction` 的键再拼事件序号或供应商流水号。
- 一个任务同时有 `money` 与 `credits` 结算事件时，净额只算 `money`。
- 积分比例按供应商配置：`BILLING_CREDIT_CNY_RATE_<驱动名大写>`，放运维页分组 `计费`，权限 `model_driver:config:write`；未配置 → `amount_fen = NULL`（未知），**绝不默认 0**；扣费时快照比例。
- 端口未注册时所有读接口返回中性值、写接口空操作，不报错。
- 不新增业务模块、不新增权限码；`infra` / `core` 不得 import `modules.*`；模块之间不得互相 import；公共代码不得硬编码供应商名；新端口必须进 `api/ports.py::PORT_CATALOG`。
- `free` 状态由展示方按业务行 `billing_mode` 覆盖（只有 video 有该列）。
- 不回填历史；上线前任务无事件 → 显示「—」。
- 每次改接口跑 `cd api && .venv/Scripts/python -m cli export-openapi`（四份生成物同一次提交）；前端改契约后跑 `npm run gen:mock-coverage`。
- 后端验证：`pytest`、`ruff check src tests migrations`、`mypy --platform win32 src`；前端 `npm run verify`。

---

### Task 1: 计费端口与契约模型

**Files:**
- Create: `api/src/core/ports/billing.py`
- Modify: `api/src/api/ports.py`（`PORT_CATALOG` 增加一项 + import `has_billing`）
- Test: `api/tests/test_billing_port.py`

**Interfaces:**
- Produces: `BillingSample`、`TaskCost`、`TemplateEstimate`、`CostQuery`、`CostBucket`、`CostGroup`、`CostAggregate`、`PendingSettlement`、`SettledCandidate`、协议 `Billing`、`register_billing(impl)`、`reset_billing()`、`has_billing()`、`billing() -> Billing | None`
- Consumes: `core.ports.host.Port`

- [ ] **Step 1: 写失败测试**

```python
"""计费端口：未注册时读接口返回中性值、写接口空操作。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from core.ports.billing import (
    BillingSample,
    CostQuery,
    billing,
    has_billing,
    reset_billing,
)


def test_unregistered_port_is_neutral() -> None:
    reset_billing()
    assert has_billing() is False
    assert billing() is None


def test_registered_impl_is_returned() -> None:
    reset_billing()

    class _Impl:
        async def record_sample(self, **_: object) -> None:
            return None

        async def task_costs(self, **_: object) -> dict[str, object]:
            return {}

        async def template_estimate(self, **_: object) -> object:
            return None

        async def usage_cost(self, query: CostQuery) -> object:
            return None

        async def pending_settlements(self, **_: object) -> tuple[object, ...]:
            return ()

        async def recent_settled(self, **_: object) -> tuple[object, ...]:
            return ()

    from core.ports.billing import register_billing

    register_billing(_Impl())
    assert has_billing() is True
    assert billing() is not None
    reset_billing()


def test_billing_sample_is_frozen() -> None:
    sample = BillingSample(
        kind="credits", value=Decimal("12"), unit="credit", stage="settled", external_ref="x"
    )
    assert sample.value == Decimal("12")
    assert asyncio.run(_noop(sample)) is None


async def _noop(sample: BillingSample) -> None:
    return None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_port.py -q`
Expected: `ModuleNotFoundError: No module named 'core.ports.billing'`

- [ ] **Step 3: 实现端口**

```python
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
```

`api/src/api/ports.py`：在 `from core.ports.usage_metrics import has_usage_metrics` 那组 import 里加 `from core.ports.billing import has_billing`，并在 `PORT_CATALOG` 的 `usage-metrics` 之后追加：

```python
    PortSpec(
        name="billing",
        module="core.ports.billing",
        protocol="Billing",
        implementer="infra.billing.BillingService（框架层唯一实现，模块只经端口读写）",
        when_unregistered="读接口返回中性值（空字典 / 空聚合）、写接口空操作："
        "任务中心与看板显示「暂无花费数据」，不报错",
        is_registered=has_billing,
    ),
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_port.py tests/test_architecture.py -q`
Expected: 全部 PASS（含 `test_every_port_is_catalogued`）

- [ ] **Step 5: 提交**

```bash
git add api/src/core/ports/billing.py api/src/api/ports.py api/tests/test_billing_port.py
git commit -m "feat(billing): 新增计费端口与契约模型"
```

---

### Task 2: 事件表与迁移

**Files:**
- Create: `api/src/db/billing_events.py`
- Create: `api/migrations/versions/<新 revision>_generation_charge_events.py`
- Test: `api/tests/test_billing_events_model.py`

**Interfaces:**
- Produces: `db.billing_events.GenerationChargeEvent`（表 `generation_charge_events`）
- Consumes: `db.base.Base` / `UUIDMixin` / `utcnow`

- [ ] **Step 1: 写失败测试**

```python
"""事件表模型：列、唯一幂等键与索引。"""

from __future__ import annotations

from db.billing_events import GenerationChargeEvent


def test_columns_and_constraints() -> None:
    table = GenerationChargeEvent.__table__
    names = {column.name for column in table.columns}
    assert {
        "id",
        "source",
        "task_id",
        "owner_id",
        "provider",
        "model",
        "template_key",
        "template_version",
        "template_name",
        "billing_mode",
        "task_state",
        "kind",
        "stage",
        "raw_value",
        "raw_unit",
        "rate_snapshot",
        "amount_fen",
        "currency",
        "external_ref",
        "occurred_at",
        "idempotency_key",
        "created_at",
    } <= names
    unique = {tuple(c.name for c in item.columns) for item in table.constraints if item.__class__.__name__ == "UniqueConstraint"}
    assert ("idempotency_key",) in unique
    indexed = {tuple(c.name for c in item.columns) for item in table.indexes}
    assert ("task_id", "source") in indexed
    assert ("owner_id", "occurred_at") in indexed
    assert ("template_key", "template_version", "occurred_at") in indexed
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_events_model.py -q`
Expected: `ModuleNotFoundError: No module named 'db.billing_events'`

- [ ] **Step 3: 实现模型**

```python
"""生成花费事件表（框架层表，不属于任何业务模块）。

只追加：估 / 结 / 退 / 修各一条，净额在读时聚合。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, UUIDMixin, utcnow


class GenerationChargeEvent(UUIDMixin, Base):
    __tablename__ = "generation_charge_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_generation_charge_events_idempotency"),
        Index("ix_generation_charge_events_task", "task_id", "source"),
        Index("ix_generation_charge_events_owner_time", "owner_id", "occurred_at"),
        Index(
            "ix_generation_charge_events_template_time",
            "template_key",
            "template_version",
            "occurred_at",
        ),
    )

    source: Mapped[str] = mapped_column(String(16), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str | None] = mapped_column(String(64), default=None)
    template_key: Mapped[str | None] = mapped_column(String(64), default=None)
    template_version: Mapped[str | None] = mapped_column(String(32), default=None)
    template_name: Mapped[str | None] = mapped_column(String(200), default=None)
    billing_mode: Mapped[str | None] = mapped_column(String(16), default=None)
    #: 写入这条事件时任务的状态（`succeeded` / `failed` / `running`…）。模板预估只认 succeeded。
    task_state: Mapped[str | None] = mapped_column(String(24), default=None)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    raw_value: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    raw_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    rate_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), default=None)
    amount_fen: Mapped[int | None] = mapped_column(BigInteger, default=None)
    currency: Mapped[str] = mapped_column(String(8), default="CNY", nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(128), default=None)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<GenerationChargeEvent {self.task_id} {self.stage} {self.amount_fen}>"
```

- [ ] **Step 4: 写迁移**

`api/migrations/versions/<rev>_generation_charge_events.py`（`down_revision = "i6c9d8e52f13"`，revision 用 12 位十六进制新值）：

```python
"""生成花费事件表。

Revision ID: <rev>
Revises: i6c9d8e52f13
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "<rev>"
down_revision: str | Sequence[str] | None = "i6c9d8e52f13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "generation_charge_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("template_key", sa.String(length=64), nullable=True),
        sa.Column("template_version", sa.String(length=32), nullable=True),
        sa.Column("template_name", sa.String(length=200), nullable=True),
        sa.Column("billing_mode", sa.String(length=16), nullable=True),
        sa.Column("task_state", sa.String(length=24), nullable=True),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("raw_value", sa.Numeric(20, 6), nullable=False),
        sa.Column("raw_unit", sa.String(length=16), nullable=False),
        sa.Column("rate_snapshot", sa.Numeric(20, 8), nullable=True),
        sa.Column("amount_fen", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("external_ref", sa.String(length=128), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_generation_charge_events"),
        sa.UniqueConstraint("idempotency_key", name="uq_generation_charge_events_idempotency"),
    )
    op.create_index(
        "ix_generation_charge_events_task",
        "generation_charge_events",
        ["task_id", "source"],
    )
    op.create_index(
        "ix_generation_charge_events_owner_time",
        "generation_charge_events",
        ["owner_id", "occurred_at"],
    )
    op.create_index(
        "ix_generation_charge_events_template_time",
        "generation_charge_events",
        ["template_key", "template_version", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_generation_charge_events_template_time", "generation_charge_events")
    op.drop_index("ix_generation_charge_events_owner_time", "generation_charge_events")
    op.drop_index("ix_generation_charge_events_task", "generation_charge_events")
    op.drop_table("generation_charge_events")
```

- [ ] **Step 5: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_events_model.py -q`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add api/src/db/billing_events.py api/migrations/versions api/tests/test_billing_events_model.py
git commit -m "feat(billing): 新增花费事件表与迁移"
```

---

### Task 3: 积分比例读取与金额归一化

**Files:**
- Create: `api/src/infra/billing/__init__.py`
- Create: `api/src/infra/billing/rates.py`
- Create: `api/src/infra/billing/normalize.py`
- Test: `api/tests/test_billing_normalize.py`

**Interfaces:**
- Produces: `rates.rate_key(provider) -> str`、`rates.credit_rate(provider) -> Decimal | None`、`normalize.to_amount_fen(sample, rate) -> int | None`
- Consumes: `core.ports.billing.BillingSample`、`infra.runtime_settings.resolve.get_resolver`

- [ ] **Step 1: 写失败测试**

```python
"""归一化：元 / 分 / 积分 × 比例，四舍五入到分；未配比例不换算。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from core.ports.billing import BillingSample
from infra.billing import rates
from infra.billing.normalize import to_amount_fen


def _sample(kind: str, value: str, unit: str, stage: str = "settled") -> BillingSample:
    return BillingSample(kind=kind, value=Decimal(value), unit=unit, stage=stage)  # type: ignore[arg-type]


def test_money_yuan_and_fen() -> None:
    assert to_amount_fen(_sample("money", "1.235", "cny_yuan"), None) == 124
    assert to_amount_fen(_sample("money", "123", "cny_fen"), None) == 123


def test_credits_use_rate_and_round_half_up() -> None:
    assert to_amount_fen(_sample("credits", "12", "credit"), Decimal("0.05")) == 60
    assert to_amount_fen(_sample("credits", "1", "credit"), Decimal("0.005")) == 1


def test_credits_without_rate_are_unknown() -> None:
    assert to_amount_fen(_sample("credits", "12", "credit"), None) is None


def test_refund_is_negative() -> None:
    assert to_amount_fen(_sample("money", "2", "cny_yuan", "refund"), None) == -200


def test_rate_key_and_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    assert rates.rate_key("libtv") == "BILLING_CREDIT_CNY_RATE_LIBTV"

    class _Resolver:
        def effective(self, key: str, default: str = "") -> tuple[str, str]:
            return ("0.05", "database") if key.endswith("LIBTV") else (default, "default")

    monkeypatch.setattr(rates, "get_resolver", lambda: _Resolver())
    assert rates.credit_rate("libtv") == Decimal("0.05")
    assert rates.credit_rate("agnes") is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_normalize.py -q`
Expected: `ModuleNotFoundError: No module named 'infra.billing'`

- [ ] **Step 3: 实现**

`api/src/infra/billing/__init__.py`：

```python
"""生成花费的框架层实现：事件表、比例快照、净额读模型。"""

from __future__ import annotations

__all__: list[str] = []
```

`api/src/infra/billing/rates.py`：

```python
"""积分 → 人民币比例：按供应商从运行时配置读取。

键由驱动名派生（公共代码不写供应商名）。未配置 = 不换算，费用记「未知」。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from infra.runtime_settings.resolve import get_resolver

RATE_KEY_PREFIX = "BILLING_CREDIT_CNY_RATE_"


def rate_key(provider: str) -> str:
    return f"{RATE_KEY_PREFIX}{provider.strip().upper()}"


def credit_rate(provider: str) -> Decimal | None:
    raw, _source = get_resolver().effective(rate_key(provider), "")
    text = raw.strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value > 0 else None
```

`api/src/infra/billing/normalize.py`：

```python
"""把驱动给的原始消耗换算成整数「分」。

`money` 直接换算；`credits` 必须有比例快照，否则返回 `None`（未知）。
退款（`stage="refund"`）取负值。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from core.ports.billing import BillingSample

_ONE = Decimal("1")


def to_amount_fen(sample: BillingSample, rate: Decimal | None) -> int | None:
    if sample.kind == "money":
        amount = (
            sample.value
            if sample.unit == "cny_fen"
            else (sample.value * 100).quantize(_ONE, rounding=ROUND_HALF_UP)
        )
    else:
        if rate is None:
            return None
        amount = (sample.value * rate * 100).quantize(_ONE, rounding=ROUND_HALF_UP)
    fen = int(amount)
    return -abs(fen) if sample.stage == "refund" else fen
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_normalize.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/infra/billing api/tests/test_billing_normalize.py
git commit -m "feat(billing): 积分比例读取与金额归一化"
```

---

### Task 4: 事件写入（幂等、差额修正、退款）

**Files:**
- Create: `api/src/infra/billing/store.py`
- Test: `api/tests/test_billing_store.py`

**Interfaces:**
- Consumes: `db.billing_events.GenerationChargeEvent`、`core.ports.billing.BillingSample`、`infra.billing.rates.credit_rate`、`infra.billing.normalize.to_amount_fen`
- Produces: `store.append_event(**fields) -> None`（自开会话、独立事务）

- [ ] **Step 1: 写失败测试**

```python
"""事件写入：同键同值忽略；同键异值追加 correction；退款为负。"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select

from core.ports.billing import BillingSample
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing import rates, store


@pytest.fixture(autouse=True)
def _rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.05"))


def _fields(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "source": "video",
        "task_id": "t1",
        "owner_id": "u1",
        "provider": "libtv",
        "model": "libtv-x",
        "template_key": None,
        "template_version": None,
        "template_name": None,
        "billing_mode": "credits",
        "task_state": "succeeded",
    }
    base.update(overrides)
    return base


async def _rows() -> list[GenerationChargeEvent]:
    async with get_session_factory()() as session:
        return list(
            (await session.scalars(select(GenerationChargeEvent).order_by(GenerationChargeEvent.created_at))).all()
        )


def test_same_key_same_value_is_ignored() -> None:
    sample = BillingSample(kind="credits", value=Decimal("10"), unit="credit", stage="settled", external_ref="e1")
    asyncio.run(store.append_event(**_fields(), sample=sample))
    asyncio.run(store.append_event(**_fields(), sample=sample))
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled"]
    assert rows[0].amount_fen == 50


def test_same_key_new_value_appends_correction() -> None:
    asyncio.run(store.append_event(**_fields(), sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e1")))
    asyncio.run(store.append_event(**_fields(), sample=BillingSample("credits", Decimal("12"), "credit", "settled", "e1")))
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled", "correction"]
    assert rows[1].amount_fen == 10  # 12*0.05*100 - 10*0.05*100


def test_refund_event_is_negative() -> None:
    asyncio.run(store.append_event(**_fields(), sample=BillingSample("money", Decimal("2"), "cny_yuan", "refund", "e2")))
    rows = asyncio.run(_rows())
    assert rows[0].amount_fen == -200


def test_credits_without_rate_store_null_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "credit_rate", lambda provider: None)
    asyncio.run(store.append_event(**_fields(), sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e3")))
    rows = asyncio.run(_rows())
    assert rows[0].amount_fen is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_store.py -q`
Expected: `AttributeError: module 'infra.billing' has no attribute 'store'`

- [ ] **Step 3: 实现**

```python
"""只追加的事件写入：幂等、差额修正、独立事务。

写事件**不能**和任务状态更新共用事务：任务已经成功落库，计费事件写失败
只该记日志，不该把任务回滚成失败。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from core.logging import get_logger
from core.ports.billing import BillingSample
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing.normalize import to_amount_fen
from infra.billing.rates import credit_rate

logger = get_logger(__name__)


def _idempotency_key(*, provider: str, task_id: str, sample: BillingSample) -> str:
    ref = sample.external_ref or task_id
    return f"{provider}:{ref}:{sample.kind}:{sample.stage}"


async def append_event(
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
) -> None:
    rate = credit_rate(provider) if sample.kind == "credits" else None
    amount = to_amount_fen(sample, rate)
    key = _idempotency_key(provider=provider, task_id=task_id, sample=sample)
    now = occurred_at or datetime.now(tz=UTC)

    async with get_session_factory()() as session:
        existing = await session.scalar(
            select(GenerationChargeEvent).where(GenerationChargeEvent.idempotency_key == key)
        )
        if existing is not None:
            if existing.raw_value == sample.value and existing.raw_unit == sample.unit:
                return
            if sample.stage != "settled":
                # 预估 / 退款不覆盖已落库的结算值，避免把净额改乱。
                return
            delta = (amount or 0) - (existing.amount_fen or 0)
            if delta == 0:
                return
            session.add(
                GenerationChargeEvent(
                    source=source,
                    task_id=task_id,
                    owner_id=owner_id,
                    provider=provider,
                    model=model,
                    template_key=template_key,
                    template_version=template_version,
                    template_name=template_name,
                    billing_mode=billing_mode,
                    task_state=task_state,
                    kind=sample.kind,
                    stage="correction",
                    raw_value=sample.value,
                    raw_unit=sample.unit,
                    rate_snapshot=rate,
                    amount_fen=delta,
                    external_ref=sample.external_ref,
                    occurred_at=now,
                    idempotency_key=f"{key}:correction:{uuid.uuid4().hex}",
                )
            )
            await session.commit()
            return

        session.add(
            GenerationChargeEvent(
                source=source,
                task_id=task_id,
                owner_id=owner_id,
                provider=provider,
                model=model,
                template_key=template_key,
                template_version=template_version,
                template_name=template_name,
                billing_mode=billing_mode,
                task_state=task_state,
                kind=sample.kind,
                stage=sample.stage,
                raw_value=sample.value,
                raw_unit=sample.unit,
                rate_snapshot=rate,
                amount_fen=amount,
                external_ref=sample.external_ref,
                occurred_at=now,
                idempotency_key=key,
            )
        )
        await session.commit()
    logger.debug("计费事件已落库 task=%s stage=%s amount=%s", task_id, sample.stage, amount)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_store.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/infra/billing/store.py api/tests/test_billing_store.py
git commit -m "feat(billing): 事件幂等写入与差额修正"
```

---

### Task 5: 读模型与端口实现注册

**Files:**
- Create: `api/src/infra/billing/read.py`
- Create: `api/src/infra/billing/service.py`
- Modify: `api/src/infra/billing/__init__.py`（注册实现）
- Modify: `api/src/app.py`（`load_extension_points()` 里 import `infra.billing`）
- Test: `api/tests/test_billing_read.py`

**Interfaces:**
- Consumes: `db.billing_events.GenerationChargeEvent`、`core.ports.billing.*`、`core.ports.org_directory.user_names`
- Produces: `read.task_costs`、`read.template_estimate`、`read.usage_cost`、`read.pending_settlements`、`read.recent_settled`、`infra.billing.service.BillingService`

- [ ] **Step 1: 写失败测试**

```python
"""读模型：净额、有效 kind、模板预估口径、看板聚合与覆盖、待结算候选。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from core.ports.billing import BillingSample, CostQuery
from db.session import get_session_factory
from infra.billing import rates, read, store


@pytest.fixture(autouse=True)
def _rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.05"))


def _event(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "source": "video",
        "task_id": "t1",
        "owner_id": "u1",
        "provider": "libtv",
        "model": "libtv-x",
        "template_key": "6036",
        "template_version": "2",
        "template_name": "6036 黑",
        "billing_mode": "credits",
        "task_state": "succeeded",
    }
    base.update(overrides)
    return base


def _settled(value: str, *, occurred_at: datetime | None = None, **overrides: object) -> None:
    asyncio.run(
        store.append_event(
            **_event(**overrides),
            sample=BillingSample("credits", Decimal(value), "credit", "settled", overrides.get("external_ref", "e1")),  # type: ignore[arg-type]
            occurred_at=occurred_at,
        )
    )


def test_net_amount_and_state() -> None:
    _settled("10")
    costs = asyncio.run(read.task_costs(source="video", task_ids=["t1"]))
    cost = costs["t1"]
    assert cost.amount_fen == 50
    assert cost.state == "settled"
    assert cost.converted is True


def test_estimate_only_is_not_settled() -> None:
    asyncio.run(
        store.append_event(
            **_event(task_id="t2"),
            sample=BillingSample("credits", Decimal("10"), "credit", "estimate", "e2"),
        )
    )
    cost = asyncio.run(read.task_costs(source="video", task_ids=["t2"]))["t2"]
    assert cost.state == "estimate"
    assert cost.amount_fen is None


def test_money_wins_over_credits() -> None:
    _settled("10", task_id="t3", external_ref="c1")
    asyncio.run(
        store.append_event(
            **_event(task_id="t3"),
            sample=BillingSample("money", Decimal("1"), "cny_yuan", "settled", "m1"),
        )
    )
    cost = asyncio.run(read.task_costs(source="video", task_ids=["t3"]))["t3"]
    assert cost.amount_fen == 100
    assert cost.kind == "money"


def test_template_estimate_prefers_version_then_key() -> None:
    now = datetime.now(tz=UTC)
    for index in range(3):
        _settled("10", occurred_at=now - timedelta(days=1), task_id=f"v{index}", template_version="2", external_ref=f"ev{index}")
    version = asyncio.run(read.template_estimate(key="6036", version="2"))
    assert version.scope == "version"
    assert version.samples == 3
    assert version.amount_fen == 50

    key_only = asyncio.run(read.template_estimate(key="6036", version="9"))
    assert key_only.scope == "key"
    assert key_only.samples == 3

    empty = asyncio.run(read.template_estimate(key="nope", version=None))
    assert empty.scope == "insufficient"
    assert empty.amount_fen is None


def test_usage_cost_buckets_and_coverage() -> None:
    now = datetime.now(tz=UTC)
    _settled("10", occurred_at=now - timedelta(hours=1), task_id="a", external_ref="ea")
    asyncio.run(
        store.append_event(
            **_event(task_id="b"),
            sample=BillingSample("credits", Decimal("10"), "credit", "estimate", "eb"),
        )
    )
    query = CostQuery(start_at=now - timedelta(days=2), end_at=now, granularity="day", owner_id=None)
    aggregate = asyncio.run(read.usage_cost(query))
    assert aggregate.total_fen == 50
    assert aggregate.covered_tasks == 1
    assert aggregate.uncovered_tasks == 1
    assert [group.key for group in aggregate.by_user] == ["u1"]
    assert [group.key for group in aggregate.by_template] == ["6036"]


def test_pending_settlements_lists_estimate_without_settled() -> None:
    asyncio.run(
        store.append_event(
            **_event(task_id="p1"),
            sample=BillingSample("credits", Decimal("10"), "credit", "estimate", "ep"),
        )
    )
    pending = asyncio.run(read.pending_settlements(lookback_hours=24))
    assert [item.task_id for item in pending] == ["p1"]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_read.py -q`
Expected: `AttributeError: module 'infra.billing' has no attribute 'read'`

- [ ] **Step 3: 实现读模型**

```python
"""净额 / 模板预估 / 看板聚合 / 对账候选。全部按事件聚合，不读业务表。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from core.ports.billing import (
    CostAggregate,
    CostBucket,
    CostGroup,
    CostQuery,
    PendingSettlement,
    SettledCandidate,
    TaskCost,
    TemplateEstimate,
)
from core.ports.org_directory import user_names
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory

_TZ = ZoneInfo("Asia/Shanghai")
_NET_STAGES = ("settled", "refund", "correction")
_SUCCEEDED = "succeeded"


def _bucket(occurred_at: datetime, granularity: str) -> str:
    local = occurred_at.astimezone(_TZ)
    if granularity == "week":
        monday = local - timedelta(days=local.weekday())
        return monday.date().isoformat()
    return local.date().isoformat()


async def task_costs(*, source: str, task_ids: Sequence[str]) -> dict[str, TaskCost]:
    ids = [item for item in dict.fromkeys(task_ids) if item]
    if not ids:
        return {}
    async with get_session_factory()() as session:
        rows = list(
            (
                await session.scalars(
                    select(GenerationChargeEvent).where(
                        GenerationChargeEvent.source == source,
                        GenerationChargeEvent.task_id.in_(ids),
                    )
                )
            ).all()
        )
    by_task: dict[str, list[GenerationChargeEvent]] = {}
    for row in rows:
        by_task.setdefault(row.task_id, []).append(row)

    result: dict[str, TaskCost] = {}
    for task_id in ids:
        events = by_task.get(task_id, [])
        if not events:
            result[task_id] = TaskCost(None, "unknown", None, False, 0, None)
            continue
        net_events = [item for item in events if item.stage in _NET_STAGES]
        effective = [item for item in net_events if item.kind == "money"] or net_events
        amount = sum(item.amount_fen or 0 for item in effective) if effective else None
        refunded = -sum(item.amount_fen or 0 for item in effective if item.stage == "refund")
        settled_at = max(
            (item.occurred_at for item in effective if item.stage == "settled"),
            default=None,
        )
        if effective and amount is not None:
            state = "settled"
        elif not net_events:
            state = "estimate"
        else:
            state = "unknown"
        result[task_id] = TaskCost(
            amount_fen=amount,
            state=state,  # type: ignore[arg-type]
            kind=effective[0].kind if effective else None,  # type: ignore[arg-type]
            converted=bool(effective) and effective[0].kind == "credits",
            refunded_fen=refunded,
            occurred_at=settled_at,
        )
    return result


async def template_estimate(
    *, key: str, version: str | None, window_days: int = 30, min_samples: int = 3
) -> TemplateEstimate:
    since = datetime.now(tz=UTC) - timedelta(days=window_days)

    async def _collect(where_version: str | None) -> tuple[int, int, int]:
        async with get_session_factory()() as session:
            stmt = select(GenerationChargeEvent).where(
                GenerationChargeEvent.template_key == key,
                GenerationChargeEvent.stage.in_(_NET_STAGES),
                GenerationChargeEvent.task_state == _SUCCEEDED,
                GenerationChargeEvent.occurred_at >= since,
            )
            if where_version is not None:
                stmt = stmt.where(GenerationChargeEvent.template_version == where_version)
            rows = list((await session.scalars(stmt)).all())
        per_task: dict[str, list[GenerationChargeEvent]] = {}
        for row in rows:
            per_task.setdefault(row.task_id, []).append(row)
        totals: list[int] = []
        converted = 0
        for events in per_task.values():
            effective = [item for item in events if item.kind == "money"] or events
            amount = sum(item.amount_fen or 0 for item in effective)
            if any(item.amount_fen is None for item in effective):
                continue
            totals.append(amount)
            converted += 1 if effective[0].kind == "credits" else 0
        return len(totals), sum(totals), converted

    samples, total, converted = await _collect(version)
    scope = "version"
    if samples < min_samples and version is not None:
        samples, total, converted = await _collect(None)
        scope = "key"
    if samples < min_samples:
        return TemplateEstimate(None, samples, "insufficient", 0.0)
    return TemplateEstimate(
        amount_fen=total // samples,
        samples=samples,
        scope=scope,  # type: ignore[arg-type]
        converted_share=converted / samples,
    )


async def usage_cost(query: CostQuery) -> CostAggregate:
    async with get_session_factory()() as session:
        stmt = select(GenerationChargeEvent).where(
            GenerationChargeEvent.occurred_at >= query.start_at,
            GenerationChargeEvent.occurred_at < query.end_at,
        )
        if query.owner_id is not None:
            stmt = stmt.where(GenerationChargeEvent.owner_id == query.owner_id)
        rows = list((await session.scalars(stmt)).all())
        names = await user_names(session, sorted({row.owner_id for row in rows}))

    per_task: dict[str, list[GenerationChargeEvent]] = {}
    for row in rows:
        per_task.setdefault(row.task_id, []).append(row)

    trend: dict[str, CostBucket] = {}
    by_user: dict[str, CostGroup] = {}
    by_template: dict[str, CostGroup] = {}
    total = actual = converted = 0
    covered = uncovered = 0

    for task_id, events in per_task.items():
        net = [item for item in events if item.stage in _NET_STAGES]
        effective = [item for item in net if item.kind == "money"] or net
        amount = sum(item.amount_fen or 0 for item in effective) if effective else 0
        is_covered = bool(effective) and all(item.amount_fen is not None for item in effective)
        covered += 1 if is_covered else 0
        uncovered += 0 if is_covered else 1
        total += amount
        is_converted = bool(effective) and effective[0].kind == "credits"
        actual += 0 if is_converted else amount
        converted += amount if is_converted else 0

        bucket_key = _bucket(effective[-1].occurred_at if effective else events[-1].occurred_at, query.granularity)
        bucket = trend.setdefault(bucket_key, CostBucket(bucket_key, 0, 0, 0))
        trend[bucket_key] = CostBucket(
            bucket_key,
            bucket.amount_fen + amount,
            bucket.actual_fen + (0 if is_converted else amount),
            bucket.converted_fen + (amount if is_converted else 0),
        )

        owner_id = events[0].owner_id
        user_group = by_user.setdefault(
            owner_id, CostGroup(owner_id, names.get(owner_id, owner_id), 0, 0, 0, 0)
        )
        by_user[owner_id] = CostGroup(
            owner_id,
            user_group.label,
            user_group.amount_fen + amount,
            user_group.actual_fen + (0 if is_converted else amount),
            user_group.converted_fen + (amount if is_converted else 0),
            user_group.tasks + 1,
        )

        template_key = events[0].template_key or "untemplated"
        template_label = events[0].template_name or events[0].template_key or "未使用模板"
        template_group = by_template.setdefault(
            template_key, CostGroup(template_key, template_label, 0, 0, 0, 0)
        )
        by_template[template_key] = CostGroup(
            template_key,
            template_group.label,
            template_group.amount_fen + amount,
            template_group.actual_fen + (0 if is_converted else amount),
            template_group.converted_fen + (amount if is_converted else 0),
            template_group.tasks + 1,
        )

    return CostAggregate(
        total_fen=total,
        actual_fen=actual,
        converted_fen=converted,
        covered_tasks=covered,
        uncovered_tasks=uncovered,
        trend=tuple(trend[key] for key in sorted(trend)),
        by_user=tuple(sorted(by_user.values(), key=lambda item: -item.amount_fen)),
        by_template=tuple(sorted(by_template.values(), key=lambda item: -item.amount_fen)),
    )


async def pending_settlements(
    *, lookback_hours: int = 24, limit: int = 200
) -> tuple[PendingSettlement, ...]:
    since = datetime.now(tz=UTC) - timedelta(hours=lookback_hours)
    async with get_session_factory()() as session:
        estimated = list(
            (
                await session.scalars(
                    select(GenerationChargeEvent).where(
                        GenerationChargeEvent.stage == "estimate",
                        GenerationChargeEvent.occurred_at >= since,
                    )
                )
            ).all()
        )
        settled_tasks = set(
            (
                await session.scalars(
                    select(GenerationChargeEvent.task_id).where(
                        GenerationChargeEvent.stage.in_(_NET_STAGES),
                        GenerationChargeEvent.occurred_at >= since,
                    )
                )
            ).all()
        )
    seen: set[str] = set()
    items: list[PendingSettlement] = []
    for row in estimated:
        if row.task_id in settled_tasks or row.task_id in seen:
            continue
        seen.add(row.task_id)
        items.append(
            PendingSettlement(
                source=row.source,
                task_id=row.task_id,
                owner_id=row.owner_id,
                provider=row.provider,
                model=row.model,
                external_ref=row.external_ref,
                kind=row.kind,  # type: ignore[arg-type]
                template_key=row.template_key,
                template_version=row.template_version,
                template_name=row.template_name,
                billing_mode=row.billing_mode,
            )
        )
    return tuple(items[:limit])


async def recent_settled(
    *, providers: Sequence[str], lookback_hours: int = 24, limit: int = 200
) -> tuple[SettledCandidate, ...]:
    names = [item for item in dict.fromkeys(providers) if item]
    if not names:
        return ()
    since = datetime.now(tz=UTC) - timedelta(hours=lookback_hours)
    async with get_session_factory()() as session:
        rows = list(
            (
                await session.scalars(
                    select(GenerationChargeEvent)
                    .where(
                        GenerationChargeEvent.provider.in_(names),
                        GenerationChargeEvent.stage == "settled",
                        GenerationChargeEvent.occurred_at >= since,
                    )
                    .order_by(GenerationChargeEvent.occurred_at.desc())
                    .limit(limit)
                )
            ).all()
        )
    return tuple(
        SettledCandidate(
            source=row.source,
            task_id=row.task_id,
            owner_id=row.owner_id,
            provider=row.provider,
            model=row.model,
            external_ref=row.external_ref,
            kind=row.kind,  # type: ignore[arg-type]
            template_key=row.template_key,
            template_version=row.template_version,
            template_name=row.template_name,
            billing_mode=row.billing_mode,
        )
        for row in rows
    )


__all__ = [
    "pending_settlements",
    "recent_settled",
    "task_costs",
    "template_estimate",
    "usage_cost",
]
```

- [ ] **Step 4: 实现端口实现与注册**

`api/src/infra/billing/service.py`：

```python
"""端口实现：把契约方法转给 store / read。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from core.ports.billing import (
    BillingSample,
    CostAggregate,
    CostQuery,
    PendingSettlement,
    SettledCandidate,
    TaskCost,
    TemplateEstimate,
)
from infra.billing import read, store


class BillingService:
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
    ) -> None:
        await store.append_event(
            source=source,
            task_id=task_id,
            owner_id=owner_id,
            provider=provider,
            model=model,
            template_key=template_key,
            template_version=template_version,
            template_name=template_name,
            billing_mode=billing_mode,
            task_state=task_state,
            sample=sample,
            occurred_at=occurred_at,
        )

    async def task_costs(self, *, source: str, task_ids: Sequence[str]) -> dict[str, TaskCost]:
        return await read.task_costs(source=source, task_ids=task_ids)

    async def template_estimate(
        self, *, key: str, version: str | None, window_days: int = 30, min_samples: int = 3
    ) -> TemplateEstimate:
        return await read.template_estimate(
            key=key, version=version, window_days=window_days, min_samples=min_samples
        )

    async def usage_cost(self, query: CostQuery) -> CostAggregate:
        return await read.usage_cost(query)

    async def pending_settlements(
        self, *, lookback_hours: int = 24, limit: int = 200
    ) -> tuple[PendingSettlement, ...]:
        return await read.pending_settlements(lookback_hours=lookback_hours, limit=limit)

    async def recent_settled(
        self, *, providers: Sequence[str], lookback_hours: int = 24, limit: int = 200
    ) -> tuple[SettledCandidate, ...]:
        return await read.recent_settled(
            providers=providers, lookback_hours=lookback_hours, limit=limit
        )
```

`api/src/infra/billing/__init__.py` 改为：

```python
"""生成花费的框架层实现：事件表、比例快照、净额读模型。

import 即注册端口实现（`app.load_extension_points()` 会 import 本包）。
"""

from __future__ import annotations

from core.ports.billing import register_billing
from infra.billing.service import BillingService

register_billing(BillingService())

__all__ = ["BillingService"]
```

`api/src/app.py` 的 `load_extension_points()` 里，`from generation import worker as _generation_worker` 之后加：

```python
    # 计费端口实现：import 即注册（未注册时各读接口返回中性值）。
    from infra import billing as _billing  # noqa: F401
```

- [ ] **Step 5: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_read.py tests/test_billing_port.py -q`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add api/src/infra/billing api/src/app.py api/tests/test_billing_read.py
git commit -m "feat(billing): 净额/模板预估/看板聚合读模型并注册端口"
```

---

### Task 6: 驱动契约与生成记录字段

**Files:**
- Modify: `api/src/infra/ai/base.py`（`GenerationProgress.billing` + 两个可选能力协议）
- Modify: `api/src/generation/spec.py`（`GenerationRecord` 模板字段）
- Modify: `api/src/modules/task/pipeline.py:151-205`、`api/src/modules/image/pipeline.py:127-158`、`api/src/modules/model_driver/store.py:37-60`（填模板字段）
- Test: `api/tests/test_billing_driver_contract.py`

**Interfaces:**
- Produces: `GenerationProgress.billing: BillingSample | None`、`SettledBillingCapable`、`MutableBillingDeclared`、`GenerationRecord.template_key/template_version/template_name`
- Consumes: `core.ports.billing.BillingSample`

- [ ] **Step 1: 写失败测试**

```python
"""驱动侧契约：进度可带计费样本；生成记录带模板快照。"""

from __future__ import annotations

from decimal import Decimal

from core.ports.billing import BillingSample
from generation.spec import GenerationRecord
from infra.ai.base import (
    GenerationProgress,
    GenerationState,
    MutableBillingDeclared,
    SettledBillingCapable,
)


def test_progress_carries_billing_sample() -> None:
    sample = BillingSample("credits", Decimal("8"), "credit", "settled", "ext-1")
    progress = GenerationProgress(external_id="ext-1", state=GenerationState.SUCCEEDED, billing=sample)
    assert progress.billing is sample
    assert GenerationProgress(external_id="x", state=GenerationState.RUNNING).billing is None


def test_optional_capability_protocols() -> None:
    class _Driver:
        billing_mutable = True

        async def fetch_settled_billing(self, *, task_id: str, external_ref: str) -> BillingSample | None:
            return None

    assert isinstance(_Driver(), SettledBillingCapable)
    assert isinstance(_Driver(), MutableBillingDeclared)


def test_record_has_template_snapshot() -> None:
    record = GenerationRecord(
        id="t1",
        kind="video",
        model="libtv-x",
        prompt="",
        status="running",
        owner_id="u1",
        template_key="6036",
        template_version="2",
        template_name="6036 黑",
    )
    assert record.template_key == "6036"
    assert record.template_version == "2"
    assert record.template_name == "6036 黑"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_driver_contract.py -q`
Expected: `TypeError: __init__() got an unexpected keyword argument 'billing'`

- [ ] **Step 3: 实现**

`api/src/infra/ai/base.py`：
- 顶部 import 加 `from core.ports.billing import BillingSample`；
- `GenerationProgress` 增加字段（放在 `persist_required` 之后）：

```python
    # 驱动解析到的消耗（积分或金额）。框架据此落计费事件；不带 = 该驱动不支持计费。
    billing: BillingSample | None = None
```

- 在 `PollCapable` 等可选协议之后追加：

```python
@runtime_checkable
class SettledBillingCapable(Protocol):
    """能在任务终态后再拉一次真实结算值（例：供应商的消费明细接口）。"""

    async def fetch_settled_billing(
        self, *, task_id: str, external_ref: str
    ) -> BillingSample | None: ...


@runtime_checkable
class MutableBillingDeclared(Protocol):
    """声明账务会被供应商事后修正，对账时需要复查已结算值。"""

    billing_mutable: bool
```

`api/src/generation/spec.py` 的 `GenerationRecord` 增加（放在 `timeout_started_at` 之前）：

```python
    #: 任务行上的模板快照（`driver_jobs` 没有模板，恒为 None）。
    template_key: str | None = None
    template_version: str | None = None
    template_name: str | None = None
```

三个 Store 的记录构造各加三行：

```python
            template_key=task.template_key,
            template_version=task.template_version,
            template_name=task.template_name,
```

（`image/pipeline.py` 用 `job.*`，`model_driver/store.py` 不加 —— `DriverJob` 没有模板列。）

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_driver_contract.py tests/test_library_packs.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/infra/ai/base.py api/src/generation/spec.py api/src/modules/task/pipeline.py api/src/modules/image/pipeline.py api/src/modules/model_driver/store.py api/tests/test_billing_driver_contract.py
git commit -m "feat(billing): 进度可带计费样本、生成记录带模板快照"
```

---

### Task 7: runner 接线（提交 / 轮询 / 终态补拉）

**Files:**
- Modify: `api/src/generation/runner.py`
- Test: `api/tests/test_billing_runner_wiring.py`

**Interfaces:**
- Consumes: `core.ports.billing.billing`、`infra.ai.base.SettledBillingCapable`、`GenerationRecord` 模板字段
- Produces: `GenerationRunner._record_billing(...)`、`GenerationRunner._settle_billing(...)`

- [ ] **Step 1: 写失败测试**

```python
"""runner 接线：提交/轮询带样本就落事件；终态调用 fetch_settled_billing。"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

import pytest

from core.ports.billing import BillingSample, TaskCost, register_billing, reset_billing
from generation.spec import GenerationRecord
from infra.ai.base import GenerationProgress, GenerationState


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def record_sample(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, TaskCost]:
        return {}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> Any:
        return None

    async def pending_settlements(self, **_: Any) -> tuple[Any, ...]:
        return ()

    async def recent_settled(self, **_: Any) -> tuple[Any, ...]:
        return ()


@pytest.fixture()
def recorder() -> _Recorder:
    reset_billing()
    impl = _Recorder()
    register_billing(impl)
    yield impl
    reset_billing()


def _record() -> GenerationRecord:
    return GenerationRecord(
        id="t1",
        kind="video",
        model="libtv-x",
        prompt="",
        status="running",
        owner_id="u1",
        template_key="6036",
        template_version="2",
        template_name="6036 黑",
        params={"billingMode": "credits"},
        external_id="ext-1",
    )


def test_poll_sample_is_recorded(recorder: _Recorder) -> None:
    from generation.runner import GenerationRunner

    runner = GenerationRunner.__new__(GenerationRunner)
    sample = BillingSample("credits", Decimal("8"), "credit", "settled", "ext-1")
    asyncio.run(
        runner._record_billing(
            kind="video",
            record=_record(),
            provider_name="libtv",
            sample=sample,
            task_state="succeeded",
        )
    )
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["source"] == "video"
    assert call["task_id"] == "t1"
    assert call["template_key"] == "6036"
    assert call["billing_mode"] == "credits"
    assert call["task_state"] == "succeeded"


def test_settle_billing_calls_driver(recorder: _Recorder) -> None:
    from generation.runner import GenerationRunner

    class _Driver:
        name = "libtv"

        async def fetch_settled_billing(self, *, task_id: str, external_ref: str) -> BillingSample:
            return BillingSample("credits", Decimal("9"), "credit", "settled", external_ref)

    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._settle_billing(kind="video", record=_record(), provider=_Driver(), task_state="succeeded")
    )
    assert recorder.calls[0]["sample"].value == Decimal("9")


def test_port_failure_never_raises(recorder: _Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    from generation import runner as runner_module

    async def _boom(**_: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(recorder, "record_sample", _boom)
    runner = runner_module.GenerationRunner.__new__(runner_module.GenerationRunner)
    asyncio.run(
        runner._record_billing(
            kind="video",
            record=_record(),
            provider_name="libtv",
            sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
            task_state="succeeded",
        )
    )
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_runner_wiring.py -q`
Expected: `AttributeError: 'GenerationRunner' object has no attribute '_record_billing'`

- [ ] **Step 3: 实现**

在 `api/src/generation/runner.py` 顶部 import 区加：

```python
from core.ports.billing import BillingSample, billing
from infra.ai.base import SettledBillingCapable
```

在 `GenerationRunner` 类内新增两个方法（放在 `_settle` 之前）：

```python
    async def _record_billing(
        self,
        *,
        kind: str,
        record: GenerationRecord,
        provider_name: str,
        sample: BillingSample | None,
        task_state: str | None,
    ) -> None:
        """把驱动解析到的消耗落成事件。没接计费端口 / 没有样本就直接返回。"""
        port = billing()
        if port is None or sample is None:
            return
        source = kind if kind in ("video", "image") else "driver"
        params = record.params or {}
        try:
            await port.record_sample(
                source=source,
                task_id=record.id,
                owner_id=record.owner_id,
                provider=provider_name,
                model=record.model or None,
                template_key=record.template_key,
                template_version=record.template_version,
                template_name=record.template_name,
                billing_mode=str(params.get("billingMode") or "") or None,
                task_state=task_state,
                sample=sample,
            )
        except Exception:  # noqa: BLE001 - 计费失败绝不能影响任务状态
            logger.warning("计费事件写入失败 kind=%s id=%s", kind, record.id, exc_info=True)

    async def _settle_billing(
        self,
        *,
        kind: str,
        record: GenerationRecord,
        provider: Any,
        task_state: str | None,
    ) -> None:
        """终态补拉一次真实结算值（驱动没实现就跳过）。"""
        if not isinstance(provider, SettledBillingCapable):
            return
        external_ref = record.external_id or ""
        try:
            sample = await provider.fetch_settled_billing(
                task_id=record.id, external_ref=external_ref
            )
        except Exception:  # noqa: BLE001
            logger.warning("结算补拉失败 kind=%s id=%s", kind, record.id, exc_info=True)
            return
        await self._record_billing(
            kind=kind,
            record=record,
            provider_name=getattr(provider, "name", ""),
            sample=sample,
            task_state=task_state,
        )
```

三处调用：

1. `handle_submit`：`resolved_id` / `sync_result` 判定之后（`if not await store.mark_submitted(...)` 之前）加：

```python
                if sync_result is not None:
                    await self._record_billing(
                        kind=kind,
                        record=record,
                        provider_name=getattr(provider, "name", ""),
                        sample=sync_result.billing,
                        task_state=sync_result.state.value,
                    )
```

2. `handle_poll`：`result = await provider.poll(...)` 之后的 `else:` 分支开头加：

```python
                        await self._record_billing(
                            kind=kind,
                            record=record,
                            provider_name=getattr(provider, "name", ""),
                            sample=result.billing,
                            task_state=result.state.value,
                        )
```

3. 终态补拉：`state == GenerationState.SUCCEEDED` 分支（`succeeded = (record, result)` 之后）与 `FAILED` 落终态前各加一次：

```python
                            await self._settle_billing(
                                kind=kind,
                                record=record,
                                provider=provider,
                                task_state=state.value,
                            )
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_runner_wiring.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/generation/runner.py api/tests/test_billing_runner_wiring.py
git commit -m "feat(billing): runner 在提交/轮询/终态落计费事件"
```

---

### Task 8: LibTV 驱动计费

**Files:**
- Modify: `api/src/modules/model_driver/drivers/libtv.py`
- Test: `api/tests/test_billing_libtv_driver.py`

**Interfaces:**
- Consumes: `core.ports.billing.BillingSample`、`modules.model_driver.libtv.account.consumption`、`libtv.state.LibTVState`、`QueueItem.power`
- Produces: `Driver.billing_mutable = True`、`Driver.fetch_settled_billing(...)`、`poll()` 返回带 `billing` 的 `GenerationProgress`

- [ ] **Step 1: 写失败测试**

```python
"""LibTV：轮询带结算积分；终态补拉走消费明细。"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from core.ports.billing import BillingSample
from modules.model_driver.libtv import account as libtv_account
from modules.model_driver.libtv.account import ConsumptionItem, ConsumptionPage


def test_fetch_settled_billing_reads_consumption(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.model_driver.drivers.libtv import Driver

    async def _consumption(page: int = 1, page_size: int = 20, account: str = "") -> ConsumptionPage:
        items = [ConsumptionItem(amount=37, seconds=1, source_name="", task_id="ext-1", project_name="", model_name="", summary="")]
        return ConsumptionPage(total=1, page=1, page_size=20, items=items)

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    driver = Driver()
    sample = asyncio.run(driver.fetch_settled_billing(task_id="t1", external_ref="ext-1"))
    assert sample == BillingSample("credits", Decimal("37"), "credit", "settled", "ext-1")


def test_fetch_settled_billing_missing_task_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.model_driver.drivers.libtv import Driver

    async def _consumption(page: int = 1, page_size: int = 20, account: str = "") -> ConsumptionPage:
        return ConsumptionPage(total=0, page=1, page_size=20, items=[])

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    assert asyncio.run(Driver().fetch_settled_billing(task_id="t1", external_ref="nope")) is None


def test_driver_declares_mutable_billing() -> None:
    from modules.model_driver.drivers.libtv import Driver

    assert Driver.billing_mutable is True
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_libtv_driver.py -q`
Expected: `AttributeError: 'Driver' object has no attribute 'fetch_settled_billing'`

- [ ] **Step 3: 实现**

`api/src/modules/model_driver/drivers/libtv.py`：
- 顶部 import：`from decimal import Decimal`、`from core.ports.billing import BillingSample`。
- 类属性加：

```python
    # 上游积分会在提交后继续修正（进度里的 power 与消费明细可能不同），对账要复查。
    billing_mutable = True
```

- 新增方法（放在 `poll` 之后）：

```python
    async def fetch_settled_billing(
        self, *, task_id: str, external_ref: str
    ) -> BillingSample | None:
        """以消费明细为准补拉结算积分（`originalBizNo` 就是上游 task_id）。"""
        if not external_ref:
            return None
        for page in range(1, 6):
            result = await libtv_account.consumption(page=page, page_size=20)
            for item in result.items:
                if item.task_id == external_ref:
                    return BillingSample(
                        kind="credits",
                        value=Decimal(item.amount),
                        unit="credit",
                        stage="settled",
                        external_ref=external_ref,
                    )
            if page * 20 >= result.total:
                break
        return None
```

- `poll()` 里构造 `GenerationProgress` 的地方，把当前积分挂上（进度里的 `power` 是已结算积分；没有就退回状态里的 `credits`）：

```python
        credits = getattr(queue_item, "power", None) or state.credits
        billing = (
            BillingSample(
                kind="credits",
                value=Decimal(str(credits)),
                unit="credit",
                stage="settled",
                external_ref=external_id,
            )
            if credits
            else None
        )
```

并在该 `GenerationProgress(...)` 构造里加 `billing=billing`。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_libtv_driver.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/model_driver/drivers/libtv.py api/tests/test_billing_libtv_driver.py
git commit -m "feat(libtv): 解析积分消耗并支持终态补拉结算值"
```

---

### Task 9: 运维页积分比例配置项

**Files:**
- Modify: `api/src/modules/model_driver/runtime_config.py`
- Test: `api/tests/test_billing_rate_config.py`

**Interfaces:**
- Produces: `ConfigField(key="BILLING_CREDIT_CNY_RATE_<NAME>", group="计费", validate=_validate_rate)`
- Consumes: `modules.model_driver.registry.driver_summaries`

- [ ] **Step 1: 写失败测试**

```python
"""积分比例配置项：按驱动名派生键，值必须是正十进制，留空 = 删除该行。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from modules.model_driver import runtime_config


def test_rate_fields_exist_for_loaded_drivers() -> None:
    keys = {field.key for field in runtime_config.FIELDS}
    assert any(key.startswith("BILLING_CREDIT_CNY_RATE_") for key in keys)
    rate_fields = [field for field in runtime_config.FIELDS if field.key.startswith("BILLING_CREDIT_CNY_RATE_")]
    assert all(field.group == "计费" for field in rate_fields)
    assert all(field.secret is False for field in rate_fields)
    assert all(field.required is False for field in rate_fields)


def test_rate_validator() -> None:
    assert runtime_config._validate_rate("0.05") == "0.05"
    assert runtime_config._validate_rate("  ") == ""
    with pytest.raises(ValueError):
        runtime_config._validate_rate("abc")
    with pytest.raises(ValueError):
        runtime_config._validate_rate("0")
    with pytest.raises(ValueError):
        runtime_config._validate_rate("-1")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_rate_config.py -q`
Expected: `AttributeError: module 'modules.model_driver.runtime_config' has no attribute '_validate_rate'`

- [ ] **Step 3: 实现**

`api/src/modules/model_driver/runtime_config.py`：
- 顶部 import 加 `from decimal import Decimal, InvalidOperation`。
- 在 `_validate_bool` 之后加：

```python
def _validate_rate(value: str) -> str:
    """积分 → 人民币比例：正十进制；留空表示不换算（删除该行）。"""
    text = value.strip()
    if not text:
        return ""
    try:
        rate = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("积分换算比例必须是十进制数，例如 0.05") from exc
    if rate <= 0 or rate > Decimal("1000"):
        raise ValueError("积分换算比例必须大于 0 且不超过 1000")
    return format(rate.normalize(), "f")
```

- 在 `_discover_vendor_fields` 之后加：

```python
_BILLING_GROUP = "计费"


def _discover_billing_fields() -> tuple[ConfigField, ...]:
    """按已加载驱动派生积分换算比例项。键用驱动名，公共代码不写供应商名。"""
    from modules.model_driver.registry import driver_summaries

    fields: list[ConfigField] = []
    for item in driver_summaries():
        if not item.loaded:
            continue
        key = f"BILLING_CREDIT_CNY_RATE_{item.name.upper()}"
        fields.append(
            ConfigField(
                key,
                f"{item.name} 积分换算（元/积分）",
                _BILLING_GROUP,
                secret=False,
                validate=_validate_rate,
                hint="仅当该供应商按积分计费时需要；1 积分 = 该值人民币；留空表示不换算（费用显示未知）",
            )
        )
    return tuple(sorted(fields, key=lambda field: field.key))
```

- `FIELDS` 改为：

```python
FIELDS: tuple[ConfigField, ...] = (
    _ALLOWLIST_FIELDS + _discover_vendor_fields() + _discover_billing_fields()
)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_rate_config.py tests/test_architecture.py -q`
Expected: PASS（含 `test_public_code_does_not_hardcode_vendor_names`）

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/model_driver/runtime_config.py api/tests/test_billing_rate_config.py
git commit -m "feat(ops): 运维页新增按供应商的积分换算比例配置项"
```

---

### Task 10: 对账周期任务

**Files:**
- Modify: `api/src/modules/model_driver/maintenance.py`
- Modify: `api/src/modules/model_driver/__init__.py`（`periodic=` 声明）
- Test: `api/tests/test_billing_reconcile.py`

**Interfaces:**
- Consumes: `core.ports.billing.billing`、`infra.ai.get_model_router`、`infra.ai.base.SettledBillingCapable`
- Produces: `@periodic("model_driver.billing.reconcile")` + `run_billing_reconcile()`

- [ ] **Step 1: 写失败测试**

```python
"""对账：有预估无结算的任务补拉；账务可变的驱动复查已结算值。"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

import pytest

from core.ports.billing import (
    BillingSample,
    PendingSettlement,
    SettledCandidate,
    register_billing,
    reset_billing,
)


class _Port:
    def __init__(self) -> None:
        self.recorded: list[dict[str, Any]] = []

    async def record_sample(self, **kwargs: Any) -> None:
        self.recorded.append(kwargs)

    async def task_costs(self, **_: Any) -> dict[str, Any]:
        return {}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> Any:
        return None

    async def pending_settlements(self, **_: Any) -> tuple[PendingSettlement, ...]:
        return (
            PendingSettlement(
                source="video",
                task_id="t1",
                owner_id="u1",
                provider="libtv",
                model="libtv-x",
                external_ref="ext-1",
                kind="credits",
                template_key=None,
                template_version=None,
                template_name=None,
                billing_mode="credits",
            ),
        )

    async def recent_settled(self, **_: Any) -> tuple[SettledCandidate, ...]:
        return ()


class _Driver:
    name = "libtv"
    billing_mutable = True

    async def fetch_settled_billing(self, *, task_id: str, external_ref: str) -> BillingSample:
        return BillingSample("credits", Decimal("37"), "credit", "settled", external_ref)


@pytest.fixture()
def port() -> _Port:
    reset_billing()
    impl = _Port()
    register_billing(impl)
    yield impl
    reset_billing()


def test_reconcile_pulls_missing_settlement(port: _Port, monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.model_driver import maintenance

    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Driver())
    asyncio.run(maintenance.run_billing_reconcile())
    assert len(port.recorded) == 1
    assert port.recorded[0]["task_id"] == "t1"
    assert port.recorded[0]["sample"].value == Decimal("37")


def test_reconcile_skips_driver_without_capability(port: _Port, monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.model_driver import maintenance

    class _Plain:
        name = "agnes"

    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Plain())
    asyncio.run(maintenance.run_billing_reconcile())
    assert port.recorded == []
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_reconcile.py -q`
Expected: `AttributeError: module 'modules.model_driver.maintenance' has no attribute 'run_billing_reconcile'`

- [ ] **Step 3: 实现**

`api/src/modules/model_driver/maintenance.py` 顶部 import 加：

```python
from core.ports.billing import billing
from infra.ai import get_model_router
from infra.ai.base import SettledBillingCapable
```

新增：

```python
def provider_for_model(model: str | None) -> object | None:
    """按事件里的模型解析驱动；解析不出来就放弃这一条（不猜供应商）。"""
    if not model:
        return None
    try:
        return get_model_router().provider_for(model, allow_fallback=False)
    except Exception:  # noqa: BLE001
        return None


async def run_billing_reconcile() -> None:
    port = billing()
    if port is None:
        return
    for item in await port.pending_settlements(lookback_hours=24):
        provider = provider_for_model(item.model)
        if not isinstance(provider, SettledBillingCapable):
            continue
        try:
            sample = await provider.fetch_settled_billing(
                task_id=item.task_id, external_ref=item.external_ref or ""
            )
        except Exception:  # noqa: BLE001
            logger.warning("对账补拉失败 task=%s", item.task_id, exc_info=True)
            continue
        if sample is None:
            continue
        await port.record_sample(
            source=item.source,
            task_id=item.task_id,
            owner_id=item.owner_id,
            provider=item.provider,
            model=item.model,
            template_key=item.template_key,
            template_version=item.template_version,
            template_name=item.template_name,
            billing_mode=item.billing_mode,
            task_state=None,
            sample=sample,
        )

    mutable = tuple(
        name
        for name in get_model_router().provider_names()
        if getattr(provider_for_model_by_name(name), "billing_mutable", False)
    )
    if not mutable:
        return
    for item in await port.recent_settled(providers=mutable, lookback_hours=24):
        provider = provider_for_model(item.model)
        if not isinstance(provider, SettledBillingCapable):
            continue
        try:
            sample = await provider.fetch_settled_billing(
                task_id=item.task_id, external_ref=item.external_ref or ""
            )
        except Exception:  # noqa: BLE001
            logger.warning("对账复查失败 task=%s", item.task_id, exc_info=True)
            continue
        if sample is None:
            continue
        await port.record_sample(
            source=item.source,
            task_id=item.task_id,
            owner_id=item.owner_id,
            provider=item.provider,
            model=item.model,
            template_key=item.template_key,
            template_version=item.template_version,
            template_name=item.template_name,
            billing_mode=item.billing_mode,
            task_state=None,
            sample=sample,
        )


@periodic(
    "model_driver.billing.reconcile",
    every=1800.0,
    immediate=False,
    # 多实例同时补拉会重复打供应商；抢到一台就够。
    leader_only=True,
)
async def billing_reconcile() -> None:
    await run_billing_reconcile()
```

并把 `provider_for_model_by_name` 一并实现（按驱动名取实例，用于判断 `billing_mutable`）：

```python
def provider_for_model_by_name(name: str) -> object | None:
    router = get_model_router()
    for model in router.models():
        if model.provider == name:
            try:
                return router.provider_for(model.id, allow_fallback=False)
            except Exception:  # noqa: BLE001
                return None
    return None
```

`api/src/modules/model_driver/__init__.py` 的 `ModuleSpec` 加：

```python
    periodic=("model_driver.billing.reconcile",),
```

（若该模块已有 `periodic=`，把新名字并进元组。）

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_billing_reconcile.py tests/test_architecture.py -q`
Expected: PASS（含 `test_periodic_jobs_are_namespaced_by_module`）

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/model_driver/maintenance.py api/src/modules/model_driver/__init__.py api/tests/test_billing_reconcile.py
git commit -m "feat(billing): 新增花费对账周期任务"
```

---

### Task 11: 任务中心读接口（video / image）

**Files:**
- Modify: `api/src/modules/task/schema.py`（`TaskCostOut` + `TaskOut.cost`）
- Modify: `api/src/modules/task/feed_schema.py`（`TaskFeedItem.cost`）
- Modify: `api/src/modules/task/service.py`（`present` / `present_many` 填 cost）
- Modify: `api/src/modules/task/feed_service.py`（feed 条目填 cost）
- Test: `api/tests/test_task_cost_out.py`

**Interfaces:**
- Consumes: `core.ports.billing.billing` / `TaskCost`
- Produces: `task.schema.TaskCostOut`、`task.feed_schema.TaskFeedItem.cost`

- [ ] **Step 1: 写失败测试**

```python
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

    async def record_sample(self, **_: Any) -> None:
        return None

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, TaskCost]:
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


def test_free_billing_mode_overrides_state(port: Any) -> None:
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="t1", billing_mode="free"))
    assert out.state == "free"


def test_unknown_task_is_unknown(port: Any) -> None:
    from modules.task.service import TaskService

    service = TaskService.__new__(TaskService)
    out = asyncio.run(service._cost_out(source="video", task_id="nope", billing_mode=None))
    assert out.state == "unknown"
    assert out.amount_fen is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_task_cost_out.py -q`
Expected: `AttributeError: 'TaskService' object has no attribute '_cost_out'`

- [ ] **Step 3: 实现**

`api/src/modules/task/schema.py`：

```python
class TaskCostOut(CamelModel):
    """一次生成的花费。`amount_fen` 为空 = 未知；`state` 见设计 §6.3。"""

    amount_fen: int | None = None
    state: Literal["settled", "estimate", "unknown", "free"] = "unknown"
    kind: Literal["money", "credits"] | None = None
    converted: bool = False
    refunded_fen: int = 0
    occurred_at: UtcDateTime | None = None
```

`TaskOut` 增加：`cost: TaskCostOut = Field(default_factory=TaskCostOut)`。

`api/src/modules/task/feed_schema.py` 的 `TaskFeedItem` 增加同一字段。

`api/src/modules/task/service.py` 顶部 import 加 `from core.ports.billing import billing` 与 `from modules.task.schema import TaskCostOut`，新增方法并在 `present` / `present_many` 里回填：

```python
    async def _cost_out(
        self, *, source: str, task_id: str, billing_mode: str | None
    ) -> TaskCostOut:
        port = billing()
        cost = None
        if port is not None:
            cost = (await port.task_costs(source=source, task_ids=[task_id])).get(task_id)
        if cost is None:
            return TaskCostOut(state="free" if billing_mode == "free" else "unknown")
        return TaskCostOut(
            amount_fen=cost.amount_fen,
            state="free" if billing_mode == "free" else cost.state,
            kind=cost.kind,
            converted=cost.converted,
            refunded_fen=cost.refunded_fen,
            occurred_at=cost.occurred_at,
        )
```

`present()` 里 `out = self.to_out(task, favorited=...)` 之后加：

```python
        out.cost = await self._cost_out(
            source="video", task_id=task.id, billing_mode=task.billing_mode
        )
```

`present_many()` 改成先批量取一次再回填：

```python
        port = billing()
        costs = (
            await port.task_costs(source="video", task_ids=[item.id for item in tasks])
            if port is not None
            else {}
        )
        for out, task in zip(outs, tasks, strict=True):
            cost = costs.get(task.id)
            out.cost = (
                TaskCostOut(state="free" if task.billing_mode == "free" else "unknown")
                if cost is None
                else TaskCostOut(
                    amount_fen=cost.amount_fen,
                    state="free" if task.billing_mode == "free" else cost.state,
                    kind=cost.kind,
                    converted=cost.converted,
                    refunded_fen=cost.refunded_fen,
                    occurred_at=cost.occurred_at,
                )
            )
```

`api/src/modules/task/feed_service.py`：在构造 `TaskFeedItem(...)` 之后，用一次批量调用回填 `cost`（video 用 `source="video"`，image 用 `source="image"`；image 没有 `billing_mode`，不覆盖 free）。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_task_cost_out.py -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/task api/tests/test_task_cost_out.py
git commit -m "feat(task): 任务出参带花费对象"
```

---

### Task 12: 模板预估与用量花费接口

**Files:**
- Modify: `api/src/modules/template_pack/spec_schema.py`（`TemplateCostEstimateOut`）
- Modify: `api/src/modules/template_pack/spec_router.py`（`GET /{key}/estimated-cost`）
- Modify: `api/src/modules/usage/schema.py`（`UsageCostOut` 等 + `UsageRecordOut` 加 `template_key/template_name/cost`）
- Modify: `api/src/modules/usage/service.py`（`cost()` + records 回填）
- Modify: `api/src/modules/usage/router.py`（`GET /usage/cost`）
- Modify: `api/src/core/ports/usage_metrics.py`（`UsageRecord` 加模板字段）
- Modify: `api/src/modules/task/usage_provider.py`、`api/src/modules/image/usage_provider.py`（填模板字段）
- Test: `api/tests/test_usage_cost_api.py`、`api/tests/test_template_cost_api.py`

**Interfaces:**
- Consumes: `core.ports.billing.billing`
- Produces: `GET /template-specs/{key}/estimated-cost`、`GET /usage/cost`、`UsageRecordOut.template_key/template_name/cost`

- [ ] **Step 1: 写失败测试**

```python
"""模板预估接口与用量花费接口。"""

from __future__ import annotations

from fastapi.testclient import TestClient

API = "/api/v1"


def test_template_estimated_cost_route_exists(client: TestClient) -> None:
    response = client.get(f"{API}/template-specs/6036/estimated-cost", params={"version": 2})
    assert response.status_code in (200, 404), response.text
    if response.status_code == 200:
        body = response.json()["data"]
        assert set(body) >= {"amountFen", "samples", "scope", "convertedShare", "windowDays"}


def test_usage_cost_route_shape(client: TestClient) -> None:
    response = client.get(f"{API}/usage/cost", params={"scope": "mine"})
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_usage_cost_api.py tests/test_template_cost_api.py -q`
Expected: 404（路由不存在）

- [ ] **Step 3: 实现模板预估**

`spec_schema.py`：

```python
class TemplateCostEstimateOut(CamelModel):
    """模板预估花费：近 30 天成功任务的结算净额均值。"""

    amount_fen: int | None = None
    samples: int = 0
    scope: Literal["version", "key", "insufficient"] = "insufficient"
    converted_share: float = 0.0
    window_days: int = 30
```

`spec_router.py`（放在 `GET /{key}` 之前）：

```python
@router.get("/{key}/estimated-cost", summary="模板预估花费（近 30 天成功任务均值）")
async def get_estimated_cost(
    key: str,
    actor: TemplatePackReadDep,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> ApiResponse[TemplateCostEstimateOut]:
    port = billing()
    if port is None:
        return ApiResponse.ok(TemplateCostEstimateOut())
    estimate = await port.template_estimate(
        key=key, version=str(version) if version is not None else None
    )
    return ApiResponse.ok(
        TemplateCostEstimateOut(
            amount_fen=estimate.amount_fen,
            samples=estimate.samples,
            scope=estimate.scope,
            converted_share=estimate.converted_share,
        )
    )
```

- [ ] **Step 4: 实现用量花费**

`core/ports/usage_metrics.py` 的 `UsageRecord` 增加：

```python
    template_key: str | None = None
    template_name: str | None = None
```

两个 provider 在构造 `UsageRecord` 时填 `template_key=row.template_key`、`template_name=row.template_name`。

`usage/schema.py`：

```python
class UsageCostSummaryOut(CamelModel):
    total_fen: int
    actual_fen: int
    converted_fen: int
    covered_tasks: int
    uncovered_tasks: int


class UsageCostTrendPointOut(CamelModel):
    bucket: str
    amount_fen: int
    actual_fen: int
    converted_fen: int


class UsageCostGroupOut(CamelModel):
    key: str
    label: str
    amount_fen: int
    actual_fen: int
    converted_fen: int
    tasks: int


class UsageCostOut(CamelModel):
    summary: UsageCostSummaryOut
    trend: list[UsageCostTrendPointOut]
    by_user: list[UsageCostGroupOut]
    by_template: list[UsageCostGroupOut]
```

`UsageRecordOut` 增加（**模块之间不得互相 import**，所以这里定义同形状的 `UsageCostItemOut`，字段与 `task.schema.TaskCostOut` 一致）：

```python
class UsageCostItemOut(CamelModel):
    amount_fen: int | None = None
    state: Literal["settled", "estimate", "unknown", "free"] = "unknown"
    kind: Literal["money", "credits"] | None = None
    converted: bool = False
    refunded_fen: int = 0
    occurred_at: UtcDateTime | None = None
```

并给 `UsageRecordOut` 加：

```python
    template_key: str | None
    template_name: str | None
    cost: UsageCostItemOut
```

`usage/service.py` 新增：

```python
    async def cost(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        granularity: UsageGranularity = UsageGranularity.DAY,
        scope: UsageScope = UsageScope.MINE,
    ) -> UsageCostOut:
        start_at, end_at, _clamped = self._resolve_range(start, end)
        effective_scope = self._resolve_scope(scope)
        port = billing()
        if port is None:
            return UsageCostOut(
                summary=UsageCostSummaryOut(0, 0, 0, 0, 0),
                trend=[],
                by_user=[],
                by_template=[],
            )
        aggregate = await port.usage_cost(
            CostQuery(
                start_at=start_at,
                end_at=end_at,
                granularity="week" if granularity is UsageGranularity.WEEK else "day",
                owner_id=self._actor.id if effective_scope is UsageScope.MINE else None,
            )
        )
        return UsageCostOut(
            summary=UsageCostSummaryOut(
                total_fen=aggregate.total_fen,
                actual_fen=aggregate.actual_fen,
                converted_fen=aggregate.converted_fen,
                covered_tasks=aggregate.covered_tasks,
                uncovered_tasks=aggregate.uncovered_tasks,
            ),
            trend=[
                UsageCostTrendPointOut(
                    bucket=item.bucket,
                    amount_fen=item.amount_fen,
                    actual_fen=item.actual_fen,
                    converted_fen=item.converted_fen,
                )
                for item in aggregate.trend
            ],
            by_user=[UsageCostGroupOut(**_group_kwargs(item)) for item in aggregate.by_user],
            by_template=[UsageCostGroupOut(**_group_kwargs(item)) for item in aggregate.by_template],
        )
```

`records()` 里在构造 `UsageRecordOut` 之前批量取花费：

```python
        port = billing()
        costs_by_source: dict[str, dict[str, TaskCost]] = {}
        if port is not None:
            for source in {record.source for record in window}:
                costs_by_source[source] = await port.task_costs(
                    source=source, task_ids=[record.id for record in window if record.source == source]
                )
```

并把 `template_key` / `template_name` / `cost` 填进每条 `UsageRecordOut`。

`usage/router.py`：

```python
@router.get(
    "/cost",
    summary="用量花费（趋势 / 用户 / 模板）",
    dependencies=[Depends(rate_limit("usage.cost", limit=30))],
)
async def usage_cost(
    service: UsageServiceDep,
    start: StartQuery = None,
    end: EndQuery = None,
    granularity: GranularityQuery = UsageGranularity.DAY,
    scope: ScopeQuery = UsageScope.MINE,
) -> ApiResponse[UsageCostOut]:
    return ApiResponse.ok(
        await service.cost(start=start, end=end, granularity=granularity, scope=scope)
    )
```

- [ ] **Step 5: 跑测试 + 重生成契约**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_usage_cost_api.py tests/test_template_cost_api.py tests/test_openapi_contract.py -q`
Expected: 契约测试先红（生成物过期），随后：

```bash
cd api && .venv/Scripts/python -m cli export-openapi
cd ../studio && npm run gen:mock-coverage
cd api && .venv/Scripts/python.exe -m pytest tests/test_openapi_contract.py -q
```

Expected: 全绿

- [ ] **Step 6: 提交**

```bash
git add api/src/modules/template_pack api/src/modules/usage api/src/core/ports/usage_metrics.py api/src/modules/task/usage_provider.py api/src/modules/image/usage_provider.py api/tests api/docs studio/src/shared/api docs/MOCK_COVERAGE.md
git commit -m "feat(usage): 模板预估花费与用量花费接口"
```

---

### Task 13: 前端货币格式化与任务中心展示

**Files:**
- Modify: `studio/src/shared/lib/format.ts`
- Modify: `studio/src/entities/task/model/types.ts`
- Modify: `studio/src/entities/task/ui/TaskCard.tsx`、`studio/src/entities/task/ui/ImageTaskCard.tsx`
- Modify: `studio/src/features/task-preview/TaskPreviewModal.tsx`、`studio/src/features/task-preview/ImagePreviewModal.tsx`
- Test: `studio/src/shared/lib/format.test.ts`、`studio/src/entities/task/ui/TaskCard.test.tsx`、`studio/src/features/task-preview/TaskPreviewModal.test.tsx`

**Interfaces:**
- Consumes: 生成的 `schema.ts` 中 `TaskOut.cost` / `TaskFeedItem.cost`
- Produces: `formatCny(fen: number | null | undefined): string`

- [ ] **Step 1: 写失败测试**

```ts
import { describe, expect, it } from 'vitest';
import { formatCny } from './format';

describe('formatCny', () => {
  it('分转元并保留两位', () => {
    expect(formatCny(1234)).toBe('¥12.34');
    expect(formatCny(5)).toBe('¥0.05');
    expect(formatCny(0)).toBe('¥0.00');
  });

  it('空值与未知不编造数字', () => {
    expect(formatCny(null)).toBe('—');
    expect(formatCny(undefined)).toBe('—');
  });
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/shared/lib/format.test.ts`
Expected: `formatCny is not a function`

- [ ] **Step 3: 实现**

`studio/src/shared/lib/format.ts` 追加：

```ts
/** 整数「分」→ 人民币文案。未知（null/undefined）显示「—」，绝不显示 ¥0。 */
export function formatCny(fen: number | null | undefined): string {
  if (fen === null || fen === undefined) return '—';
  return `¥${(fen / 100).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}
```

`studio/src/entities/task/model/types.ts` 增加：

```ts
export interface TaskCost {
  amountFen: number | null;
  state: 'settled' | 'estimate' | 'unknown' | 'free';
  kind: 'money' | 'credits' | null;
  converted: boolean;
  refundedFen: number;
  occurredAt: string | null;
}
```

并在手写的 `VideoTask`（`studio/src/entities/task/model/types.ts`）与 `TaskFeedItem` / `ImageFeedItem`（`studio/src/entities/task/model/feed.types.ts`）上加 `cost?: TaskCost`。生成物 `schema.ts` 会带同名同形状字段，以它为准，手写类型只补 `TaskCost` 形状。

`TaskCard.tsx` / `ImageTaskCard.tsx`：在既有 footer 末尾加一行**固定高度**的花费行（不渲染金额时也占位，避免布局跳动）：

```tsx
<p className="mt-1 min-h-4 truncate text-micro text-ink-mute" title={costTitle(task.cost)}>
  {costLabel(task.cost)}
</p>
```

配套（同文件内）：

```tsx
function costLabel(cost?: TaskCost): string {
  if (!cost) return '';
  if (cost.state === 'free') return '免费';
  if (cost.state === 'settled' && cost.amountFen !== null) {
    return `${cost.converted ? '折算 ' : '实付 '}${formatCny(cost.amountFen)}`;
  }
  return '';
}

function costTitle(cost?: TaskCost): string | undefined {
  if (!cost) return undefined;
  if (cost.refundedFen > 0) return `已退款 ${formatCny(cost.refundedFen)}`;
  if (cost.state === 'estimate') return '预估（未结算）';
  if (cost.state === 'unknown') return '暂无花费数据';
  return undefined;
}
```

两个详情弹窗的 `<dl>` 增加一行（放在「创建时间」之后）：

```tsx
<div className="contents">
  <dt className="text-ink-mute">花费</dt>
  <dd className="min-w-0 text-ink">
    {detailCostLabel(task.cost)}
  </dd>
</div>
```

`detailCostLabel` 覆盖五种状态：实付 / 折算 / 预估（未结算）/ 未知（—）/ 免费，有退款时追加「已退款 ¥x」。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/shared/lib/format.test.ts src/entities/task/ui/TaskCard.test.tsx src/features/task-preview/TaskPreviewModal.test.tsx`
Expected: PASS（并给卡片加一条「花费行占位高度不变」的断言）

- [ ] **Step 5: 提交**

```bash
git add studio/src/shared/lib/format.ts studio/src/shared/lib/format.test.ts studio/src/entities/task studio/src/features/task-preview
git commit -m "feat(studio): 任务中心显示单次生成花费"
```

---

### Task 14: 模板右侧栏预估 + 用量「花费」页签与明细两列

**Files:**
- Modify: `studio/src/entities/template-spec/api/spec.api.ts`、`studio/src/entities/template-spec/api/spec.queries.ts`
- Modify: `studio/src/features/template-library/SpecLibrary.tsx`
- Modify: `studio/src/entities/usage/api/usage.api.ts`、`studio/src/entities/usage/api/usage.queries.ts`
- Create: `studio/src/pages/usage/CostSection.tsx`
- Modify: `studio/src/pages/usage/UsagePage.tsx`、`studio/src/pages/usage/RecordsSection.tsx`
- Modify: `studio/src/modules/usage/mock.ts`
- Test: `studio/src/features/template-library/SpecLibrary.test.tsx`、`studio/src/pages/usage/UsagePage.test.tsx`

**Interfaces:**
- Consumes: `GET /template-specs/{key}/estimated-cost`、`GET /usage/cost`、`UsageRecordOut.cost/templateName`
- Produces: `useSpecEstimatedCost(key, version)`、`useUsageCost(params)`

- [ ] **Step 1: 写失败测试**

```tsx
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import CostSection from './CostSection';

describe('CostSection', () => {
  it('样本不足时不显示金额', () => {
    render(
      <CostSection
        data={{
          summary: { totalFen: 0, actualFen: 0, convertedFen: 0, coveredTasks: 0, uncoveredTasks: 0 },
          trend: [],
          byUser: [],
          byTemplate: [],
        }}
        isPending={false}
        error={null}
      />,
    );
    expect(screen.getByText(/暂无花费数据/)).toBeInTheDocument();
  });

  it('有数据时显示实付、折算与未覆盖', () => {
    render(
      <CostSection
        data={{
          summary: { totalFen: 1234, actualFen: 1000, convertedFen: 234, coveredTasks: 3, uncoveredTasks: 1 },
          trend: [{ bucket: '2026-12-04', amountFen: 1234, actualFen: 1000, convertedFen: 234 }],
          byUser: [{ key: 'u1', label: '张三', amountFen: 1234, actualFen: 1000, convertedFen: 234, tasks: 3 }],
          byTemplate: [],
        }}
        isPending={false}
        error={null}
      />,
    );
    expect(screen.getByText('¥12.34')).toBeInTheDocument();
    expect(screen.getByText(/未覆盖 1/)).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/pages/usage/CostSection.test.tsx`
Expected: `Failed to resolve import "./CostSection"`

- [ ] **Step 3: 实现模板右侧栏预估**

`spec.api.ts`：

```ts
  estimatedCost: (key: string, version?: number) =>
    api.get<TemplateCostEstimateOut>(
      `/template-specs/${encodeURIComponent(key)}/estimated-cost`,
      { params: version ? { version } : undefined },
    ),
```

`spec.queries.ts`：

```ts
export function useSpecEstimatedCost(key: string | null, version: number | null) {
  return useQuery({
    queryKey: [...specKeys.all('estimated-cost'), key, version] as const,
    queryFn: () => specApi.estimatedCost(key as string, version ?? undefined),
    enabled: Boolean(key),
    staleTime: 60_000,
  });
}
```

`SpecLibrary.tsx`：在右侧栏 `<header>`（`:837-852`）之后加一段：

```tsx
{focused ? (
  <p className="shrink-0 border-b border-line-soft px-4 py-2 text-micro text-ink-mute">
    {estimateQuery.isPending
      ? '预估花费计算中…'
      : estimate?.scope === 'insufficient'
        ? '近 30 天样本不足，暂无预估'
        : `近 30 天预估 ${formatCny(estimate?.amountFen)}（${estimate?.samples} 次成功任务${
            estimate?.scope === 'key' ? '，跨版本' : ''
          }${estimate && estimate.convertedShare > 0 ? '，含折算' : ''}）`}
  </p>
) : null}
```

其中 `const estimateQuery = useSpecEstimatedCost(focused, version?.version ?? null);`。

- [ ] **Step 4: 实现用量「花费」页签与明细两列**

`usage.api.ts`：

```ts
  cost: (params: UsageCostParams) => api.get<UsageCostOut>('/usage/cost', { params }),
```

`usage.queries.ts`：

```ts
export function useUsageCost(params: UsageCostParams, enabled = true) {
  return useQuery({
    queryKey: [...usageKeys.all, 'cost', params] as const,
    queryFn: () => usageApi.cost(params),
    staleTime: 60_000,
    enabled,
  });
}
```

`UsagePage.tsx`：`TabKey` 增加 `'cost'`；`tabItems` 增加 `{ value: 'cost', label: '花费' }`；`useUsageCost(costParams, tab === 'cost')`；渲染 `<CostSection … />`。

`CostSection.tsx`：页头三块（实付 / 折算 / 未覆盖任务数）、日趋势（复用 `TrendChart` 的桶键，或简单柱状）、「按用户」「按模板」两张表（列：名称 / 金额 / 实付 / 折算 / 任务数）。金额一律 `formatCny`。空数据显示「暂无花费数据」。

`RecordsSection.tsx`：`<th>` 增加「金额」「模板」两列，单元格用 `formatCny(record.cost?.amountFen)` 与 `record.templateName || '—'`。

`studio/src/modules/usage/mock.ts`：新增 `GET /^\/usage\/cost$/` 路由与一条样例数据；`/usage/records` 的行补 `templateKey/templateName/cost`。

- [ ] **Step 5: 跑测试 + 全量验证**

Run: `cd studio && npx vitest run src/pages/usage src/features/template-library`
Expected: PASS

```bash
cd studio && npm run verify
cd ../api && .venv/Scripts/python.exe -m pytest -q
cd api && .venv/Scripts/python.exe -m ruff check src tests migrations && .venv/Scripts/python.exe -m mypy --platform win32 src
```

Expected: 全绿（`test_http_client` 的两条若因本机 `NO_PROXY` 含 `[::1]` 失败，与本改动无关）

- [ ] **Step 6: 提交**

```bash
git add studio/src
git commit -m "feat(studio): 模板右侧栏预估花费与用量花费页签"
```

---

## 自检记录

- 规格覆盖：§5.1 事件表 → Task 2；§5.2 读模型 → Task 5；§5.3 配置 → Task 9；§6.1 驱动契约 → Task 6/8；§6.2 runner → Task 7；§7.1 任务中心 → Task 11/13；§7.2 模板预估 → Task 12/14；§7.3 看板 → Task 12/14；§8 对账 → Task 10；§9 迁移与契约 → Task 2/12/14。
- 占位符：无 TBD / TODO；所有代码步骤给出可粘贴内容。
- 类型一致：端口方法名（`record_sample` / `task_costs` / `template_estimate` / `usage_cost` / `pending_settlements` / `recent_settled`）在 Task 1 定义，Task 5/7/10/11/12 引用一致；`BillingSample` 字段在 Task 1 定义，Task 3/4/6/8 引用一致。
