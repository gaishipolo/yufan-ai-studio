"""读模型：净额、有效 kind、模板预估口径、看板聚合与覆盖、待结算候选。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete

from core.ports.billing import BillingSample, CostQuery
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing import rates, read, store
from infra.billing.service import BillingService


@pytest.fixture(autouse=True)
def _rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.05"))


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(GenerationChargeEvent))
        await session.commit()


@pytest.fixture(autouse=True)
def _clean_events() -> Iterator[None]:
    """每条用例从空表开始：读模型断言的是全表聚合，跨用例残留会让计数失真。"""
    asyncio.run(_wipe())
    yield


def _event(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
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


def _settled(
    value: str,
    *,
    occurred_at: datetime | None = None,
    external_ref: str | None = "e1",
    **overrides: object,
) -> None:
    """落一条 credits 结算事件。`external_ref` 是样本字段，不是事件列，不能进 `_event`。"""
    sample = BillingSample("credits", Decimal(value), "credit", "settled", external_ref)
    asyncio.run(
        store.append_event(**_event(**overrides), sample=sample, occurred_at=occurred_at)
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


def test_refund_reduces_net_and_is_reported_positive() -> None:
    """退款进净额（冲减），`refunded_fen` 是正数展示值。"""
    _settled("10")
    asyncio.run(
        store.append_event(
            **_event(),
            sample=BillingSample("credits", Decimal("5"), "credit", "refund", "e1", "s1"),
        )
    )
    cost = asyncio.run(read.task_costs(source="video", task_ids=["t1"]))["t1"]
    assert cost.amount_fen == 25
    assert cost.refunded_fen == 25
    assert cost.state == "settled"


def test_unknown_credit_rate_is_unknown_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    """积分没配比例 → `amount_fen` 为 NULL。整任务「未知」，不是 0 元。"""
    monkeypatch.setattr(rates, "credit_rate", lambda provider: None)
    _settled("10")
    cost = asyncio.run(read.task_costs(source="video", task_ids=["t1"]))["t1"]
    assert cost.amount_fen is None
    assert cost.state == "unknown"


def test_one_null_net_amount_makes_the_whole_task_unknown() -> None:
    """净额里只要有一条 NULL，就不能拿其余事件做部分求和（100 是错数字）。

    第二条 `money` 事件的 `unit` 与 kind 不匹配，归一化按「未知」落 NULL ——
    这是事件表里出现 NULL 金额的写入口径（见 `infra.billing.normalize`）。
    """
    asyncio.run(
        store.append_event(
            **_event(),
            sample=BillingSample("money", Decimal("1"), "cny_yuan", "settled", "m1"),
        )
    )
    asyncio.run(
        store.append_event(
            **_event(),
            sample=BillingSample("money", Decimal("1"), "credit", "settled", "m2"),
        )
    )
    cost = asyncio.run(read.task_costs(source="video", task_ids=["t1"]))["t1"]
    assert cost.amount_fen is None
    assert cost.state == "unknown"


def test_template_estimate_prefers_version_then_key() -> None:
    now = datetime.now(tz=UTC)
    for index in range(3):
        _settled(
            "10",
            occurred_at=now - timedelta(days=1),
            task_id=f"v{index}",
            template_version="2",
            external_ref=f"ev{index}",
        )
    version = asyncio.run(read.template_estimate(key="6036", version="2"))
    assert version.scope == "version"
    assert version.samples == 3
    assert version.amount_fen == 50

    key_only = asyncio.run(read.template_estimate(key="6036", version="9"))
    assert key_only.scope == "key"
    assert key_only.samples == 3

    # 不指定版本时只有 key 口径，不能报成 version
    unversioned = asyncio.run(read.template_estimate(key="6036", version=None))
    assert unversioned.scope == "key"
    assert unversioned.amount_fen == 50

    empty = asyncio.run(read.template_estimate(key="nope", version=None))
    assert empty.scope == "insufficient"
    assert empty.amount_fen is None


def test_template_estimate_scopes_by_model_and_version() -> None:
    """不同模型单价不同：同一模板的预估不能把模型混在一起平均。"""
    day = datetime.now(tz=UTC) - timedelta(days=1)
    for index in range(3):
        _settled(
            "10",
            occurred_at=day,
            task_id=f"a{index}",
            external_ref=f"ea{index}",
            model="model-a",
            template_version="2",
        )
    for index in range(3):
        _settled(
            "20",
            occurred_at=day,
            task_id=f"b{index}",
            external_ref=f"eb{index}",
            model="model-b",
            template_version="2",
        )

    a = asyncio.run(read.template_estimate(key="6036", version="2", model="model-a"))
    b = asyncio.run(read.template_estimate(key="6036", version="2", model="model-b"))
    mixed = asyncio.run(read.template_estimate(key="6036", version="2"))

    assert (a.scope, a.samples, a.amount_fen) == ("model", 3, 50)
    assert (b.scope, b.samples, b.amount_fen) == ("model", 3, 100)
    # 不传模型仍是「当前版本跨模型」的混合均值（兼容既有调用方）。
    assert (mixed.scope, mixed.samples, mixed.amount_fen) == ("version", 6, 75)


def test_template_estimate_prefers_same_model_across_versions() -> None:
    """当前模型在当前版本样本不足 → 先放宽版本，而不是先换成别的模型。"""
    day = datetime.now(tz=UTC) - timedelta(days=1)
    _settled(
        "10",
        occurred_at=day,
        task_id="a-v2",
        external_ref="eav2",
        model="model-a",
        template_version="2",
    )
    for index in range(2):
        _settled(
            "10",
            occurred_at=day,
            task_id=f"a-v1-{index}",
            external_ref=f"eav1{index}",
            model="model-a",
            template_version="1",
        )
    # 别的模型在当前版本有足够样本，但不能抢在「同模型跨版本」前面。
    for index in range(3):
        _settled(
            "50",
            occurred_at=day,
            task_id=f"b-{index}",
            external_ref=f"eb{index}",
            model="model-b",
            template_version="2",
        )

    estimate = asyncio.run(read.template_estimate(key="6036", version="2", model="model-a"))

    assert (estimate.scope, estimate.samples, estimate.amount_fen) == ("model_key", 3, 50)


def test_template_estimate_falls_back_to_version_then_key() -> None:
    """同模型跨版本也不足 → 当前版本跨模型 → 整个模板。"""
    day = datetime.now(tz=UTC) - timedelta(days=1)
    _settled(
        "10",
        occurred_at=day,
        task_id="a-v2",
        external_ref="eav2",
        model="model-a",
        template_version="2",
    )
    for index in range(2):
        _settled(
            "20",
            occurred_at=day,
            task_id=f"b-v2-{index}",
            external_ref=f"ebv2{index}",
            model="model-b",
            template_version="2",
        )

    cross_model = asyncio.run(
        read.template_estimate(key="6036", version="2", model="model-a")
    )
    # 当前版本共有 3 个样本（model-a 1 个 + model-b 2 个）→ 跨模型均值。
    assert (cross_model.scope, cross_model.samples) == ("version", 3)
    assert cross_model.amount_fen == (50 + 100 + 100) // 3

    # 当前版本也不足时退到整个模板（跨模型 + 跨版本）。这里把 version 换成 9。
    whole = asyncio.run(read.template_estimate(key="6036", version="9", model="model-a"))
    # version=9 下没有任何样本，按「先 model_key（已有 1 个不足）→ version
    # （0 个）→ key（3 个）」的顺序落到 key。
    assert (whole.scope, whole.samples) == ("key", 3)


def test_template_model_estimates_are_per_model_without_cross_fallback() -> None:
    """多模型区间：每个模型各算一份，样本不足不回退到别的模型。"""
    day = datetime.now(tz=UTC) - timedelta(days=1)
    for index in range(3):
        _settled(
            "10",
            occurred_at=day,
            task_id=f"a{index}",
            external_ref=f"ea{index}",
            model="model-a",
            template_version="2",
        )
    for index in range(2):
        _settled(
            "20",
            occurred_at=day,
            task_id=f"b{index}",
            external_ref=f"eb{index}",
            model="model-b",
            template_version="2",
        )

    results = asyncio.run(
        read.template_model_estimates(
            key="6036", version="2", models=["model-a", "model-b", "model-a"]
        )
    )

    # 去重且保序。
    assert [item.model for item in results] == ["model-a", "model-b"]
    a, b = results
    assert (a.scope, a.samples, a.amount_fen) == ("model", 3, 50)
    # model-b 只有 2 个样本：不能拿 model-a 的 3 个来凑。
    assert (b.scope, b.samples, b.amount_fen) == ("insufficient", 2, None)


def test_template_model_estimates_fall_back_to_same_model_versions() -> None:
    """单模型样本不足时只放宽版本，仍不跨模型。"""
    day = datetime.now(tz=UTC) - timedelta(days=1)
    for index in range(3):
        _settled(
            "10",
            occurred_at=day,
            task_id=f"a-v1-{index}",
            external_ref=f"eav1{index}",
            model="model-a",
            template_version="1",
        )
    for index in range(3):
        _settled(
            "50",
            occurred_at=day,
            task_id=f"b-v2-{index}",
            external_ref=f"ebv2{index}",
            model="model-b",
            template_version="2",
        )

    results = asyncio.run(
        read.template_model_estimates(
            key="6036", version="2", models=["model-a", "model-b"]
        )
    )

    a, b = results
    assert (a.scope, a.samples, a.amount_fen) == ("model_key", 3, 50)
    assert (b.scope, b.samples, b.amount_fen) == ("model", 3, 250)


def test_template_estimate_skips_unknown_amounts(monkeypatch: pytest.MonkeyPatch) -> None:
    """金额未知的结算样本不进均值：把它当 0 会把预估拉低。"""
    monkeypatch.setattr(rates, "credit_rate", lambda provider: None)
    now = datetime.now(tz=UTC)
    for index in range(3):
        _settled(
            "10",
            occurred_at=now - timedelta(days=1),
            task_id=f"u{index}",
            external_ref=f"eu{index}",
        )
    estimate = asyncio.run(read.template_estimate(key="6036", version="2"))
    assert estimate.samples == 0
    assert estimate.scope == "insufficient"


def test_template_estimate_qualifies_by_task_then_sums_all_net_rows() -> None:
    """「成功」是**任务级**判定，不是行级：对账写入的 settled 与事后修正都带
    `task_state=None`（runner 不传）。

    逐行过滤会把它们丢掉 ——（a）只靠对账兜底的结算任务永远进不了均值；
    （b）有修正的任务按旧的结算值计价（10 而不是 12）。
    """
    day = datetime.now(tz=UTC) - timedelta(days=1)
    for index in range(2):
        _settled("10", occurred_at=day, task_id=f"n{index}", external_ref=f"en{index}")
    # 结算 10（成功行）+ 修正到 12：修正行没有 task_state。
    _settled("10", occurred_at=day, task_id="nc", external_ref="enc")
    _settled("12", occurred_at=day, task_id="nc", external_ref="enc", task_state=None)
    # 只有对账补写的结算（没有任何 succeeded 行）：保守排除，不进均值。
    _settled("100", occurred_at=day, task_id="nr", external_ref="enr", task_state=None)

    estimate = asyncio.run(read.template_estimate(key="6036", version="2"))

    assert estimate.samples == 3
    # (50 + 50 + 60) / 3 = 53.33 → 53；按逐行口径是 (50 + 50 + 50) / 3 = 50。
    assert estimate.amount_fen == 53


def test_usage_cost_buckets_and_coverage() -> None:
    now = datetime.now(tz=UTC)
    _settled("10", occurred_at=now - timedelta(hours=1), task_id="a", external_ref="ea")
    asyncio.run(
        store.append_event(
            **_event(task_id="b"),
            sample=BillingSample("credits", Decimal("10"), "credit", "estimate", "eb"),
            # 落进窗口内：默认 `occurred_at` 是「此刻」，正好压在 end_at 上（右开区间）。
            occurred_at=now - timedelta(hours=2),
        )
    )
    query = CostQuery(
        start_at=now - timedelta(days=2), end_at=now, granularity="day", owner_id=None
    )
    aggregate = asyncio.run(read.usage_cost(query))
    assert aggregate.total_fen == 50
    assert aggregate.covered_tasks == 1
    assert aggregate.uncovered_tasks == 1
    assert [group.key for group in aggregate.by_user] == ["u1"]
    assert [group.key for group in aggregate.by_template] == ["6036"]


def test_usage_cost_buckets_by_shanghai_day_and_week() -> None:
    """归日按 `Asia/Shanghai`：UTC 2026-12-03 20:30 已经是上海 12 月 4 日凌晨。"""
    occurred_at = datetime(2026, 12, 3, 20, 30, tzinfo=UTC)
    _settled("10", occurred_at=occurred_at)

    day = asyncio.run(
        read.usage_cost(
            CostQuery(
                start_at=occurred_at - timedelta(days=7),
                end_at=occurred_at + timedelta(days=7),
                granularity="day",
                owner_id=None,
            )
        )
    )
    assert [bucket.bucket for bucket in day.trend] == ["2026-12-04"]
    week = asyncio.run(
        read.usage_cost(
            CostQuery(
                start_at=occurred_at - timedelta(days=7),
                end_at=occurred_at + timedelta(days=7),
                granularity="week",
                owner_id=None,
            )
        )
    )
    assert [bucket.bucket for bucket in week.trend] == ["2026-11-30"]


def test_pending_settlements_lists_estimate_without_settled() -> None:
    asyncio.run(
        store.append_event(
            **_event(task_id="p1"),
            sample=BillingSample("credits", Decimal("10"), "credit", "estimate", "ep"),
        )
    )
    # p2 预估之后已经结算：不再是「待结算」，不能被对账任务重复追。
    asyncio.run(
        store.append_event(
            **_event(task_id="p2"),
            sample=BillingSample("credits", Decimal("10"), "credit", "estimate", "ep2"),
        )
    )
    _settled("10", task_id="p2", external_ref="ep2")
    pending = asyncio.run(read.pending_settlements(lookback_hours=24))
    assert [item.task_id for item in pending] == ["p1"]


def test_empty_table_is_neutral() -> None:
    """没有事件时读接口给中性值：空字典 / 全零聚合，不报错也不假装 0 元。"""
    assert asyncio.run(read.task_costs(source="video", task_ids=[])) == {}
    now = datetime.now(tz=UTC)
    aggregate = asyncio.run(
        read.usage_cost(
            CostQuery(
                start_at=now - timedelta(days=1), end_at=now, granularity="day", owner_id=None
            )
        )
    )
    assert (aggregate.total_fen, aggregate.covered_tasks, aggregate.uncovered_tasks) == (0, 0, 0)
    assert aggregate.trend == () and aggregate.by_user == () and aggregate.by_template == ()
    assert asyncio.run(read.pending_settlements()) == ()


def test_service_delegates_to_read_models() -> None:
    """端口实现只是把契约方法转给 store / read，不另写一套口径。"""
    service = BillingService()
    _settled("10")
    costs = asyncio.run(service.task_costs(source="video", task_ids=["t1"]))
    assert costs["t1"].amount_fen == 50
    settled = asyncio.run(service.recent_settled(providers=["libtv"]))
    assert [item.task_id for item in settled] == ["t1"]