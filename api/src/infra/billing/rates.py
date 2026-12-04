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
