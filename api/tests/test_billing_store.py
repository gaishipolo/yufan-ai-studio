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
    """金额未知时不能把 `None` 当 0 算出一个差额。

    首条结算时积分没有比例 → `amount_fen` 为 NULL。之后即使配上了比例也不补修正：
    差额要对着「已落库净额」算，而那个值是未知的。修正是把**已知**的新值折算回结算
    时的比例，不是用一个后配的比例去猜历史。
    """
    monkeypatch.setattr(rates, "credit_rate", lambda provider: None)
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e8"),
        )
    )
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.05"))
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("12"), "credit", "settled", "e8"),
        )
    )
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled"]
    assert rows[0].amount_fen is None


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


# --- 评审修复轮 2：键长守卫覆盖、stage 白名单、比例快照、并发撞键 --------------------


@pytest.mark.parametrize(
    ("overrides", "ref"),
    [
        ({"provider": "p" * 300}, "e11"),
        # `external_ref` 留空时键里的引用段就是 `task_id`，它同样没人守。
        ({"task_id": "t" * 300}, None),
    ],
)
def test_overlong_idempotency_key_raises_instead_of_truncating(
    overrides: dict[str, object], ref: str | None
) -> None:
    """截断会撞键，超长必须直接报错。

    这里刻意用 `provider` / `task_id`（都没有列宽守卫）把键撑破：早前用超长
    `external_ref` 时，`_guard_ref` 先一步抛错，255 这道闸门一次都没被走到。
    """
    sample = BillingSample("credits", Decimal("1"), "credit", "settled", ref)
    with pytest.raises(ValueError, match="幂等键"):
        asyncio.run(
            store.append_event(**_fields(**overrides), sample=sample)  # type: ignore[arg-type]
        )
    assert asyncio.run(_rows()) == []


def test_overlong_correction_key_raises_and_writes_nothing() -> None:
    """基础键放得下、修正键放不下时，也必须报错而不是截断。

    近列宽的 `external_ref`（128）加一个长得离谱的积分值，把 `:correction:<值>:<单位>`
    这段后缀顶过 255。修正键的守卫在 `_settled_total` 之前，所以此时还没有任何写入。
    """
    ref = "x" * 128
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("10"), "credit", "settled", ref),
        )
    )
    huge = Decimal("1" + "0" * 99)  # str() 长 100，够把修正键顶过 255
    with pytest.raises(ValueError, match="幂等键"):
        asyncio.run(
            store.append_event(  # type: ignore[arg-type]
                **_fields(),
                sample=BillingSample("credits", huge, "credit", "settled", ref),
            )
        )
    rows = asyncio.run(_rows())
    assert [(row.stage, row.external_ref) for row in rows] == [("settled", ref)]


def test_correction_stage_sample_is_rejected() -> None:
    """`correction` 只能由 store 从差额里合成，驱动报一条就得报错。"""
    sample = BillingSample(
        kind="credits",
        value=Decimal("1"),
        unit="credit",
        stage="correction",  # type: ignore[arg-type]
        external_ref="e12",
    )
    with pytest.raises(ValueError, match="stage"):
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]
    assert asyncio.run(_rows()) == []


def test_rate_snapshot_is_frozen_at_write_time() -> None:
    """比例快照必须随事件落库：事后改配置不能改写历史花费。

    `money` 事件不经积分换算，快照留 `None`——写一个比例进去会让人以为它参与过计算。
    """
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e13"),
        )
    )
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("money", Decimal("2"), "cny_yuan", "refund", "e14", "r1"),
        )
    )
    rows = asyncio.run(_rows())
    assert {row.kind: row.rate_snapshot for row in rows} == {
        "credits": Decimal("0.05"),
        "money": None,
    }


def test_correction_reuses_the_settled_rate_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """扣费时快照比例，历史不重算：修正是原结算的差额，不能按今天的比例把整单重定价。

    对账/轮询的修正可能落在运维改过比例之后；用当前比例算「新值」，差额会凭空多出
    一段，净额不再等于「新积分值 × 扣费时比例」。
    """
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.05"))
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("10"), "credit", "settled", "e16"),
        )
    )
    monkeypatch.setattr(rates, "credit_rate", lambda provider: Decimal("0.10"))
    asyncio.run(
        store.append_event(  # type: ignore[arg-type]
            **_fields(),
            sample=BillingSample("credits", Decimal("12"), "credit", "settled", "e16"),
        )
    )
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled", "correction"]
    assert rows[0].rate_snapshot == Decimal("0.05")
    assert rows[0].amount_fen == 50  # 10 × 0.05
    # 12 × 0.05 − 50 = 10；按当前比例 0.10 会变成 120 − 50 = 70。
    assert rows[1].amount_fen == 10
    assert rows[1].rate_snapshot == Decimal("0.05")


def test_concurrent_same_key_insert_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """另一 worker 在 SELECT 与 COMMIT 之间抢先落库时，后来者不该抛 `IntegrityError`。

    真实交错（两个协程在同一瞬间各查一次空表再提交）没法稳定复现，所以只伪装那一步：
    先真造出一条同键行，再让新会话的 SELECT 装瞎——之后的写入走的是**真的**唯一约束
    与真的 `IntegrityError`，吞掉它才是被测的行为。
    """
    sample = BillingSample("credits", Decimal("10"), "credit", "settled", "e15")
    asyncio.run(store.append_event(**_fields(), sample=sample))  # 另一个 worker 已落库

    real_factory = store.get_session_factory

    async def _blind_scalar(*args: object, **kwargs: object) -> None:
        return None

    def factory() -> object:
        maker = real_factory()

        def make() -> object:
            session = maker()
            session.scalar = _blind_scalar  # type: ignore[method-assign]
            return session

        return make

    monkeypatch.setattr(store, "get_session_factory", factory)
    asyncio.run(store.append_event(**_fields(), sample=sample))  # 不抛
    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled"]
    assert rows[0].idempotency_key == "libtv:e15:credits:settled"


# --- 修复轮：列宽守卫、LIKE 通配符转义 ----------------------------------------------


def test_concurrent_same_key_new_value_still_appends_correction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """并发同键异值：后到者撞唯一约束后必须重读并补差额，不能把修正当「重复」吞掉（审查 P2-15）。"""
    first = BillingSample("credits", Decimal("10"), "credit", "settled", "e-race")
    asyncio.run(store.append_event(**_fields(), sample=first))  # type: ignore[arg-type]

    real_factory = store.get_session_factory
    state = {"blinded": False}

    def factory() -> object:
        maker = real_factory()

        def make() -> object:
            session = maker()
            if not state["blinded"]:
                state["blinded"] = True

                async def _blind(*args: object, **kwargs: object) -> None:
                    return None

                session.scalar = _blind  # type: ignore[method-assign]
            return session

        return make

    monkeypatch.setattr(store, "get_session_factory", factory)
    second = BillingSample("credits", Decimal("12"), "credit", "settled", "e-race")
    asyncio.run(store.append_event(**_fields(), sample=second))  # type: ignore[arg-type]

    rows = asyncio.run(_rows())
    assert [row.stage for row in rows] == ["settled", "correction"], (
        "并发同键异值的差额修正被吞掉了"
    )
    assert [row.amount_fen for row in rows] == [50, 10]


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


def test_family_net_is_case_sensitive() -> None:
    """`LIKE` 的大小写折叠是方言相关的：sqlite 折叠 `E7`/`e7`，PostgreSQL 不折叠。

    SQL 只当粗筛，族成员必须再按大小写敏感定案——否则同一份数据在测试库与生产库上
    会算出两个净额。
    """

    def settle(ref: str, value: str) -> None:
        sample = BillingSample("credits", Decimal(value), "credit", "settled", ref)
        asyncio.run(store.append_event(**_fields(), sample=sample))  # type: ignore[arg-type]

    for ref in ("E7", "e7"):
        settle(ref, "10")
        settle(ref, "12")  # 两族各留一条 +10 的修正行
    settle("E7", "15")

    rows = asyncio.run(_rows())

    def net(ref: str) -> tuple[int, int]:
        mine = [row.amount_fen for row in rows if row.external_ref == ref]
        return len(mine), sum(amount or 0 for amount in mine)

    assert net("E7") == (3, 75)  # 差额对着 60（本族），不是 70（被 e7 抬高的那个）
    assert net("e7") == (2, 60)
