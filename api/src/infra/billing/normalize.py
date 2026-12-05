"""把驱动给的原始消耗换算成整数「分」。

`money` 直接换算；`credits` 必须有比例快照，否则返回 `None`（未知）。
退款（`stage="refund"`）取负值。

`(kind, unit)` 必须成对合法：`money` 只认 `cny_yuan` / `cny_fen`，`credits` 只认
`credit`。任何其它组合一律返回 `None`（未知）—— 计费宁可「未知」也不能给出一个
看起来合理的错数字。`BillingKind` 与 `BillingUnit` 是两个独立的 Literal，类型上
`kind="money", unit="credit"` 完全合法，不显式校验就会被静默算成「元 × 100」。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from core.ports.billing import BillingSample

_ONE = Decimal("1")
_YUAN_TO_FEN = Decimal("100")


def to_amount_fen(sample: BillingSample, rate: Decimal | None) -> int | None:
    try:
        if sample.kind == "money":
            if sample.unit == "cny_yuan":
                amount = sample.value * _YUAN_TO_FEN
            elif sample.unit == "cny_fen":
                amount = sample.value
            else:
                return None
        elif sample.kind == "credits":
            if sample.unit != "credit" or rate is None:
                return None
            amount = sample.value * rate * _YUAN_TO_FEN
        else:
            return None
        # 两个 money 分支与 credits 分支统一 ROUND_HALF_UP：分位小数同样四舍五入，
        # 不能用 `int()` 截断（`Decimal("123.5")` 分 = 124，不是 123）。
        fen = int(amount.quantize(_ONE, rounding=ROUND_HALF_UP))
    except (ArithmeticError, ValueError):
        # 非有限 / 量级溢出：异常一律翻译成「未知」，绝不把异常抛给调用方。
        return None
    return -abs(fen) if sample.stage == "refund" else fen
