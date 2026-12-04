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
