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

    async def _consumption(
        page: int = 1, page_size: int = 20, account: str = ""
    ) -> ConsumptionPage:
        items = [
            ConsumptionItem(
                amount=37,
                seconds=1,
                source_name="",
                task_id="ext-1",
                project_name="",
                model_name="",
                summary="",
            )
        ]
        return ConsumptionPage(total=1, page=1, page_size=20, items=items)

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    driver = Driver()
    sample = asyncio.run(driver.fetch_settled_billing(task_id="t1", external_ref="ext-1"))
    assert sample == BillingSample("credits", Decimal("37"), "credit", "settled", "ext-1")


def test_fetch_settled_billing_missing_task_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from modules.model_driver.drivers.libtv import Driver

    async def _consumption(
        page: int = 1, page_size: int = 20, account: str = ""
    ) -> ConsumptionPage:
        return ConsumptionPage(total=0, page=1, page_size=20, items=[])

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    assert asyncio.run(Driver().fetch_settled_billing(task_id="t1", external_ref="nope")) is None


def test_driver_declares_mutable_billing() -> None:
    from modules.model_driver.drivers.libtv import Driver

    assert Driver.billing_mutable is True