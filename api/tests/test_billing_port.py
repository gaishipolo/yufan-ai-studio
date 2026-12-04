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


def test_billing_sample_is_frozen() -> None:
    sample = BillingSample(
        kind="credits", value=Decimal("12"), unit="credit", stage="settled", external_ref="x"
    )
    assert sample.value == Decimal("12")
    with pytest.raises(FrozenInstanceError):
        sample.value = Decimal("13")
