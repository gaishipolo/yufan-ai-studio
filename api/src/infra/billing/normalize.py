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
