"""事件写入：同键同值忽略；同键异值追加 correction；退款为负。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from core.ports.billing import BillingSample
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory
from infra.billing import rates, store


@pytest.fixture(autouse=True)
def _rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.05"))


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(GenerationChargeEvent))
        await session.commit()


@pytest.fixture(autouse=True)
def _clean_events() -> Iterator[None]:
    """每条用例从空表开始：断言读的是全表，跨用例残留会让计数失真。"""
    asyncio.run(_wipe())
    yield


def _fields(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "source": "video",
        "task_id": "t1",
        "owner_id": "u1",
        "provider": "libtv",
        "model": "libtv-x",
        "template_key": None,
        "template_version": None,
        "template_name": None,
        "billing_mode": "credits",
        "task_state": "succeeded",
    }
    base.update(overrides)
    return base


async def _rows() -> list[GenerationChargeEvent]:
    async with get_session_factory()() as session:
        return list(
            (
                await session.scalars(
                    select(GenerationChargeEvent).order_by(GenerationChargeEvent.created_at)
                )
            ).all()
        )


def test_same_key_same_value_is_ignored() -> None:
    sample = BillingSample(
        kind="credits", value=Decimal("10"), unit="credit", stage="settled", external_ref="e1"
    )
    asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled"]
    assert rows[0].amount_fen == 50


def test_same_key_new_value_appends_correction() -> None:
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(), sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e1")
        )
    )
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(), sample=BillingSample("credits", Decimal("12"), "credit", "settled", "e1")
        )
    )
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled", "correction"]
    assert rows[1].amount_fen == 10  # 12*0.05*100 - 10*0.05*100


def test_refund_event_is_negative() -> None:
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample(
                "money", Decimal("2"), "cny_yuan", "refund", "e2", event_seq="r1"
            ),
        )
    )
    rows = asyncio.run(_rows())
    assert rows[0].amount_fen == -200


def test_credits_without_rate_store_null_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "credit_rate", lambda provider: None)
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e3"),
        )
    )
    rows = asyncio.run(_rows())
    assert rows[0].amount_fen is None


# --- 裁决：幂等键、确定性修正键、退款 fail-closed、取值校验 ----------------------


def test_refund_without_event_seq_is_not_persisted() -> None:
    """没有消歧位就分不清「重放」与「第二笔退款」，宁可漏记也不能重复冲减。"""
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("money", Decimal("2"), "cny_yuan", "refund", "e4"),
        )
    )
    assert asyncio.run(_rows()) == []


def test_two_refunds_with_distinct_event_seq_both_persist() -> None:
    for seq in ("r1", "r2"):
        asyncio.run(
            store.append_event(  # type: ignore[arg-type]
                **_fields(),
                sample=BillingSample(
                    "money", Decimal("2"), "cny_yuan", "refund", "e5", event_seq=seq
                ),
            )
        )
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["refund", "refund"]
    assert [row.amount_fen for row in rows] == [-200, -200]


def test_replayed_correction_is_ignored() -> None:
    """修正键必须是确定性的：同一条修正重放不能追加第二条。"""
    first = BillingSample("credits", Decimal("10"), "credit", "settled", "e6")
    corrected = BillingSample("credits", Decimal("12"), "credit", "settled", "e6")
    for sample in (first, corrected, corrected):
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled", "correction"]
    assert [row.amount_fen for row in rows] == [50, 10]


def test_third_distinct_value_appends_delta_against_running_total() -> None:
    """第三次的差额必须对着「已落库的净额」，而不是只对着首条结算值。"""
    for value in ("10", "12", "15"):
        asyncio.run(
            store.append_event(  # type: ignore[arg-type]
                **_fields(),
                sample=BillingSample("credits", Decimal(value), "credit", "settled", "e7"),
            )
        )
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled", "correction", "correction"]
    assert [row.amount_fen for row in rows] == [50, 10, 15]
    assert sum(row.amount_fen or 0 for row in rows) == 75  # 15*0.05*100


def test_unknown_amount_never_appends_a_fake_correction(monkeypatch: pytest.MonkeyPatch) -> None:
    """金额未知时不能把 `None` 当 0 算出一个差额。"""
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e8"),
        )
    )
    monkeypatch.setattr(rates, "credit_rate", lambda provider: None)
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("12"), "credit", "settled", "e8"),
        )
    )
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled"]
    assert rows[0].amount_fen == 50


@pytest.mark.parametrize("stage", ["estimated", "corrected", "SETTLED", ""])
def test_invalid_stage_raises(stage: str) -> None:
    sample = BillingSample(
        kind="credits",  # type: ignore[arg-type]
        value=Decimal("1"),
        unit="credit",  # type: ignore[arg-type]
        stage=stage,  # type: ignore[arg-type]
        external_ref="e9",
    )
    with pytest.raises(ValueError):
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    assert asyncio.run(_rows()) == []


@pytest.mark.parametrize("kind", ["credit", "money ", "CREDITS", ""])
def test_invalid_kind_raises(kind: str) -> None:
    sample = BillingSample(
        kind=kind,  # type: ignore[arg-type]
        value=Decimal("1"),
        unit="credit",  # type: ignore[arg-type]
        stage="settled",  # type: ignore[arg-type]
        external_ref="e10",
    )
    with pytest.raises(ValueError):
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    assert asyncio.run(_rows()) == []


def test_overlong_idempotency_key_raises_instead_of_truncating() -> None:
    """截断会撞键，超长必须直接报错。"""
    sample = BillingSample(
        kind="credits",
        value=Decimal("1"),
        unit="credit",
        stage="settled",
        external_ref="x" * 300,
    )
    with pytest.raises(ValueError):
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    assert asyncio.run(_rows()) == []


# --- 修复轮：列宽守卫、LIKE 通配符转义 ----------------------------------------------


def test_overlong_external_ref_raises_instead_of_truncating() -> None:
    """`external_ref` 是 `String(128)`：129 字符过得了键长校验，但 PG 会整条拒收。"""
    sample = BillingSample(
        kind="credits",
        value=Decimal("1"),
        unit="credit",
        stage="settled",
        external_ref="x" * 129,
    )
    with pytest.raises(ValueError):
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    assert asyncio.run(_rows()) == []


def test_external_ref_at_column_width_is_accepted() -> None:
    """边界的另一侧：正好 128 字符还能落库，守卫不能误伤合法引用。"""
    ref = "x" * 128
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("1"), "credit", "settled", ref),
        )
    )
    rows = asyncio.run(_rows())
    assert [(row.stage, row.external_ref) for row in rows] == [("settled", ref)]


def test_like_wildcards_in_external_ref_do_not_leak_across_families() -> None:
    """`_` 在 LIKE 里是通配符：找同键族必须 autoescape，否则邻居的修正会算进净额。"""

    def settle(ref: str, value: str) -> None:
        sample = BillingSample("credits", Decimal(value), "credit", "settled", ref)
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]

    for ref in ("a_b", "axb"):
        settle(ref, "10")
        settle(ref, "12")  # 两族各留一条 +10 的修正行
    settle("a_b", "15")  # 不转义时，`a_b` 的前缀会连 `axb` 的修正行一起匹配

    rows = asyncio.run(_rows())

    def net(ref: str) -> tuple[int, int]:
        mine = [row.amount_fen for row in rows if row.external_ref == ref]
        return len(mine), sum(amount or 0 for amount in mine)

    assert net("a_b") == (3, 75)  # 50 + 10 + 15：差额仍对着本族净额 60
    assert net("axb") == (2, 60)  # 50 + 10：邻居的第三条没有漏进来
