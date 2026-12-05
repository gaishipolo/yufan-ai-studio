"""事件 outbox：与业务同事务、补投、退避、至少一次。

关键验收只有一条：**提交成功的事件，即使进程在 publish 之前就崩了，也必须被投出去。**
这条用「只 commit 不 publish，然后再 dispatch」来复现——它正是崩溃后的现场。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, timedelta

import pytest
from sqlalchemy import delete, select, update

from core.config import settings
from core.events import DomainEvent, get_event_bus
from db.base import utcnow
from db.outbox import (
    OUTBOX_DELIVERED,
    OUTBOX_FAILED,
    OUTBOX_PENDING,
    OutboxEvent,
    dispatch_loop,
    dispatch_pending,
    prune_finished,
    record,
)
from db.session import get_session_factory


async def _reset() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(OutboxEvent))
        await session.commit()


async def _rows() -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        return list((await session.scalars(select(OutboxEvent))).all())


def test_record_is_rolled_back_with_the_business_transaction() -> None:
    """`record()` 不 commit：业务回滚时事件也必须一起消失，否则会发出「没发生的事」。"""
    asyncio.run(_reset())

    async def scenario() -> None:
        async with get_session_factory()() as session:
            await record(session, "demo.ghost", x=1)
            await session.rollback()

    asyncio.run(scenario())
    assert asyncio.run(_rows()) == []


def test_committed_event_survives_crash_before_publish() -> None:
    """提交后不发（模拟进程立刻崩掉）→ 之后 dispatch 仍然投得出去。"""
    asyncio.run(_reset())
    bus = get_event_bus()
    seen: list[dict[str, object]] = []

    async def handler(event: DomainEvent) -> None:
        seen.append(dict(event.payload))

    bus.add("demo.crash", handler)
    try:

        async def commit_only() -> None:
            async with get_session_factory()() as session:
                await record(session, "demo.crash", record_id="t-1", note="中文")
                await session.commit()

        asyncio.run(commit_only())
        # 此刻进程「崩溃」：事件只在表里
        rows = asyncio.run(_rows())
        assert [row.status for row in rows] == [OUTBOX_PENDING]
        assert seen == []

        report = asyncio.run(dispatch_pending())
        assert report.delivered == 1
        assert seen == [{"record_id": "t-1", "note": "中文"}]
        assert [row.status for row in asyncio.run(_rows())] == [OUTBOX_DELIVERED]

        # 已投递的不会被重复投递
        assert asyncio.run(dispatch_pending()).delivered == 0
        assert len(seen) == 1
    finally:
        # 只摘自己那一个：`clear()` 会连 import 期注册的生产订阅者一起清掉，
        # 后续用例（`test_generation_ingest`）随即静默失效。
        bus.remove("demo.crash", handler)


def test_failed_subscriber_backs_off_instead_of_hot_looping() -> None:
    """订阅者抛异常必须算「投递失败」，不能被记成 delivered。

    这里刻意用**真实的 EventBus**：以前用的是「publish 会抛异常」的假 bus，
    而真实实现是永不抛的——那份测试验证的是一份不存在的契约，绿着，事件照丢。
    """
    asyncio.run(_reset())
    bus = get_event_bus()

    async def boom(event: DomainEvent) -> None:
        raise RuntimeError("bus down")

    bus.add("demo.broken", boom)
    try:

        async def commit_event() -> None:
            async with get_session_factory()() as session:
                await record(session, "demo.broken")
                await session.commit()

        asyncio.run(commit_event())
        report = asyncio.run(dispatch_pending())
        assert report.failed == 1
        assert report.delivered == 0
        assert report.healthy is False

        row = asyncio.run(_rows())[0]
        assert row.status == OUTBOX_PENDING
        assert row.attempts == 1
        # 失败原因里带订阅者名字与原始异常，排查时不必再去日志里捞
        assert row.last_error.startswith("EventDeliveryError")
        assert "boom" in row.last_error and "bus down" in row.last_error
        # 退避：available_at 被推到将来，下一轮不会立刻再试。
        # sqlite 读回来是 naive datetime（列声明了 timezone 也不带 tzinfo），比较前补上
        assert row.available_at.replace(tzinfo=UTC) > utcnow()
        assert asyncio.run(dispatch_pending()).delivered == 0
    finally:
        bus.remove("demo.broken", boom)


def test_one_broken_subscriber_does_not_block_the_others() -> None:
    """同一条事件有多个订阅者时，坏的那个不该让好的那个也不执行。"""
    asyncio.run(_reset())
    bus = get_event_bus()
    seen: list[str] = []

    async def ok(event: DomainEvent) -> None:
        seen.append("ok")

    async def boom(event: DomainEvent) -> None:
        raise RuntimeError("只有我坏了")

    bus.add("demo.mixed", ok, priority=1)
    bus.add("demo.mixed", boom, priority=2)
    try:

        async def commit_event() -> None:
            async with get_session_factory()() as session:
                await record(session, "demo.mixed")
                await session.commit()

        asyncio.run(commit_event())
        report = asyncio.run(dispatch_pending())
        assert seen == ["ok"]
        # 整条事件仍是失败（要重试），但成功过的订阅者不会再丢
        assert report.failed == 1
        assert asyncio.run(_rows())[0].status == OUTBOX_PENDING
    finally:
        bus.remove("demo.mixed", ok)
        bus.remove("demo.mixed", boom)


def test_exhausted_event_is_marked_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(_reset())
    bus = get_event_bus()
    monkeypatch.setattr(settings, "outbox_max_attempts", 1)

    async def boom(event: DomainEvent) -> None:
        raise RuntimeError("bus down")

    bus.add("demo.giveup", boom)
    try:

        async def commit_event() -> None:
            async with get_session_factory()() as session:
                await record(session, "demo.giveup")
                await session.commit()

        asyncio.run(commit_event())
        asyncio.run(dispatch_pending())

        row = asyncio.run(_rows())[0]
        assert row.status == OUTBOX_FAILED
        assert row.attempts == 1
    finally:
        bus.remove("demo.giveup", boom)


def test_prune_removes_only_old_finished_events() -> None:
    """终态行要清（否则只增不减），pending 再老也不许清——那是还没发出去的事件。"""
    asyncio.run(_reset())

    async def age(event_id: str, days: float) -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id == event_id)
                .values(updated_at=utcnow() - timedelta(days=days))
                .execution_options(synchronize_session=False)
            )
            await session.commit()

    async def record_one(name: str) -> str:
        async with get_session_factory()() as session:
            event_id = await record(session, name)
            await session.commit()
        return event_id

    old_done = asyncio.run(record_one("demo.old.done"))
    asyncio.run(dispatch_pending())
    asyncio.run(age(old_done, 30))

    # 新事件单独投一轮，免得把后面那条「故意留着的 pending」也投出去
    fresh_done = asyncio.run(record_one("demo.fresh.done"))
    asyncio.run(dispatch_pending())
    assert fresh_done != old_done

    # 一条很老但**没投出去**的事件：不许被清理掉
    old_pending = asyncio.run(record_one("demo.old.pending"))
    asyncio.run(age(old_pending, 30))

    removed = asyncio.run(prune_finished())
    assert removed == 1

    remaining = {row.name: row.status for row in asyncio.run(_rows())}
    assert remaining == {"demo.old.pending": OUTBOX_PENDING, "demo.fresh.done": OUTBOX_DELIVERED}


def test_dispatch_jobs_are_registered() -> None:
    """两个框架级周期任务必须真的注册上。没注册的症状是「事件写了但永远不发」。"""
    from core.scheduler import periodic_jobs

    names = {job.name for job in periodic_jobs()}
    assert {"core.outbox", "core.outbox.prune"} <= names


def test_delivered_progress_survives_a_cancelled_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """批次中途被取消时，**已经投递成功的那几条不能丢**。

    整批结束才写 delivered 的形状下，取消会让这批进度全丢 → 同一批从头再来
    → outbox 只涨不消、下游收尾永不执行。调度器的 handler 超时就是这种取消。
    """
    # 关掉 app 的周期投递器：它与本用例赛跑（每 5 秒扫一次 pending），
    # 会在断言之前把事件投掉，测试就成了「看谁先跑」。
    monkeypatch.setattr(settings, "outbox_enabled", False)
    asyncio.run(_reset())
    bus = get_event_bus()

    async def quick(event: DomainEvent) -> None:
        return None

    async def slow(event: DomainEvent) -> None:
        await asyncio.sleep(30)

    bus.add("demo.batch.first", quick)
    bus.add("demo.batch.second", slow)
    try:

        async def commit_events() -> None:
            async with get_session_factory()() as session:
                await record(session, "demo.batch.first", n=1)
                await record(session, "demo.batch.second", n=2)
                await session.commit()

        asyncio.run(commit_events())

        async def scenario() -> None:
            task = asyncio.create_task(dispatch_pending())
            await asyncio.sleep(0.3)  # 让第一条先投完、第二条卡住
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(scenario())

        rows = {row.name: row for row in asyncio.run(_rows())}
        assert rows["demo.batch.first"].status == OUTBOX_DELIVERED, (
            "已投递的那条被整批回滚了 → 它会被无限重投"
        )
        assert rows["demo.batch.second"].status == OUTBOX_PENDING
    finally:
        bus.remove("demo.batch.first", quick)
        bus.remove("demo.batch.second", slow)


def test_attempts_are_incremented_by_the_database() -> None:
    """attempts 必须由数据库自增，不能读-改-写。

    投递器是**故意**不用 `leader_only` 的（多实例各跑一份，只造成重复投递），
    所以两个副本完全可能同时给同一条事件记失败。读-改-写会让两边都读到
    `attempts=0`、各写 1 → 丢更新 → 重试上限实际要 5N 轮才到，
    退避也永远停在第一档。

    这里用**源码形状**守住：自增必须写在同一条 UPDATE 里。
    """
    import inspect

    from db import outbox as outbox_mod

    source = inspect.getsource(outbox_mod._defer)
    assert "OutboxEvent.attempts + 1" in source, "attempts 不是原子自增"
    assert "session.get(OutboxEvent" not in source, "attempts 走了读-改-写"


def test_temporarily_unavailable_port_parks_the_event_instead_of_failing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """依赖的注入口还没接上 → **挂起**：不涨 attempts、不转 failed。

    涨 attempts 就会在几次重试后转 `failed` 留档 —— 那样「等库上线后补齐」
    这条承诺就落空了（生成成功，但草稿箱永远缺一条）。
    """
    from core.ports.host import PortUnavailable

    # 同上：周期投递器会在断言前把挂起的事件投掉
    monkeypatch.setattr(settings, "outbox_enabled", False)
    asyncio.run(_reset())
    bus = get_event_bus()

    async def no_port(event: DomainEvent) -> None:
        raise PortUnavailable("资产库入库端口未注册，等待可用后重试")

    bus.add("demo.parked", no_port)
    try:

        async def commit_event() -> None:
            async with get_session_factory()() as session:
                await record(session, "demo.parked")
                await session.commit()

        asyncio.run(commit_event())
        report = asyncio.run(dispatch_pending())

        row = asyncio.run(_rows())[0]
        assert row.status == OUTBOX_PENDING, "暂时失败不该转终态"
        assert row.attempts == 0, "挂起不该涨 attempts（否则几次就转 failed 留档）"
        assert report.parked == 1
        assert report.failed == 0
    finally:
        bus.remove("demo.parked", no_port)


def test_dispatch_loop_respects_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    """关掉 outbox 时，周期任务不能偷偷清空历史——它只是不动。"""
    asyncio.run(_reset())
    monkeypatch.setattr(settings, "outbox_enabled", False)

    async def commit_event() -> None:
        async with get_session_factory()() as session:
            await record(session, "demo.off")
            await session.commit()

    asyncio.run(commit_event())
    asyncio.run(dispatch_loop())
    assert [row.status for row in asyncio.run(_rows())] == [OUTBOX_PENDING]
