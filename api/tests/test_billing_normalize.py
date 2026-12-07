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


# --- 评审修复：金额与单位校验 -------------------------------------------------


def test_fen_branch_rounds_half_up_instead_of_truncating() -> None:
    """分位小数也要四舍五入：全局口径是 ROUND_HALF_UP，不是 `int()` 截断。"""
    assert to_amount_fen(_sample("money", "123.5", "cny_fen"), None) == 124
    assert to_amount_fen(_sample("money", "123.4", "cny_fen"), None) == 123
    assert to_amount_fen(_sample("money", "0.5", "cny_fen"), None) == 1


@pytest.mark.parametrize(
    ("kind", "unit"),
    [
        ("money", "credit"),
        ("credits", "cny_yuan"),
        ("credits", "cny_fen"),
    ],
)
def test_mismatched_kind_and_unit_are_unknown(kind: str, unit: str) -> None:
    """`kind` 与 `unit` 是两个独立 Literal，非法组合必须「未知」而不是算出一个错数字。"""
    assert to_amount_fen(_sample(kind, "12", unit), Decimal("0.05")) is None


class _FixedResolver:
    def __init__(self, raw: str) -> None:
        self._raw = raw

    def effective(self, key: str, default: str = "") -> tuple[str, str]:
        return (self._raw, "database")


@pytest.mark.parametrize("raw", ["abc", "0", "-1", "Infinity", "NaN", "1E+30"])
def test_invalid_rates_are_unknown_and_never_raise(
    raw: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非有限 / 非正 / 量级溢出的比例一律是「未知」，绝不抛异常。"""
    monkeypatch.setattr(rates, "get_resolver", lambda: _FixedResolver(raw))
    rate = rates.credit_rate("libtv")
    assert rate is None
    assert to_amount_fen(_sample("credits", "12", "credit"), rate) is None
