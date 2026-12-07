"""计费端口：未注册时读接口返回中性值、写接口空操作。"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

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


def test_restore_helper_registers_real_impl_again() -> None:
    """清空之后能恢复成真实的 `BillingService`，而不是一直 `None`。

    `reset_billing()` 是上面两个用例正文里要做的事（验未注册的中性值），但实现是
    **import 期注册**的，模块已在 `sys.modules` 里不会重跑，不复位的话整场会话后续
    `billing()` 都是 `None`——后续用例（T6/T7）拿到的是不报错的中性值。
    `conftest._restore_billing_port` 在每个用例正文之后调这个助手；这里在**同一个用例里**
    把「清空 → 恢复」走完，不依赖任何跨用例的执行顺序。
    """
    from billing_support import restore_billing_port

    from infra.billing.service import BillingService

    reset_billing()
    assert has_billing() is False
    assert billing() is None

    restore_billing_port()

    assert has_billing() is True
    assert isinstance(billing(), BillingService)


def test_billing_sample_is_frozen() -> None:
    sample = BillingSample(
        kind="credits", value=Decimal("12"), unit="credit", stage="settled", external_ref="x"
    )
    assert sample.value == Decimal("12")
    with pytest.raises(FrozenInstanceError):
        sample.value = Decimal("13")


def test_event_seq_disambiguates_same_ref_refunds() -> None:
    """同一 `external_ref` 的两笔退款靠 `event_seq` 区分。

    幂等键是 `provider + external_ref(或 task_id) + kind + stage`，`refund`（以及
    store 侧合成的 correction）必须再拼事件序号 / 供应商流水号。只靠 `external_ref`
    的话，第二笔退款会算出**完全相同**的键，被静默丢弃或重复扣减。
    """
    first = BillingSample(
        kind="money",
        value=Decimal("2"),
        unit="cny_yuan",
        stage="refund",
        external_ref="task-1",
        event_seq="seq-1",
    )
    second = BillingSample(
        kind="money",
        value=Decimal("2"),
        unit="cny_yuan",
        stage="refund",
        external_ref="task-1",
        event_seq="seq-2",
    )

    assert first.event_seq == "seq-1"
    assert second.event_seq == "seq-2"
    # `external_ref` 仍是原始任务引用，两笔退款共用它
    assert first.external_ref == second.external_ref == "task-1"
    # 只差 `event_seq` 也必须是两个不同的值，否则幂等键无法区分
    assert first != second
    assert len({first, second}) == 2
