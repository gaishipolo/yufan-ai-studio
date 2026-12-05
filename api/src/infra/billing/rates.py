"""积分 → 人民币比例：按供应商从运行时配置读取。

键由驱动名派生（公共代码不写供应商名）。未配置 = 不换算，费用记「未知」。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from infra.runtime_settings.resolve import get_resolver

RATE_KEY_PREFIX = "BILLING_CREDIT_CNY_RATE_"

_ONE = Decimal("1")


def _fits_fen(value: Decimal) -> bool:
    """有限值必须能落到整数「分」，否则 `to_amount_fen` 的 quantize 会溢出。

    比例是运维在配置页手敲的自由文本：`1E+30` 这类「有限但大到离谱」的值能通过
    `Decimal()` 与 `> 0` 两道检查，却会在 `quantize(Decimal("1"))` 上抛
    `InvalidOperation`（结果位数超过上下文精度）。这里用它自己试一次量化来挡掉，
    保证 `credit_rate` 返回的任何比例都不会让 `to_amount_fen` 抛异常。
    """
    try:
        value.quantize(_ONE, rounding=ROUND_HALF_UP)
    except (ArithmeticError, ValueError):
        return False
    return True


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
    # `is_finite()` 必须在 `> 0` 之前：`Decimal("NaN") > 0` 本身就抛 InvalidOperation。
    if not value.is_finite() or not value > 0:
        return None
    return value if _fits_fen(value) else None
