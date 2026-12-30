"""墙钟预算的时钟源：起点与判定都必须来自**数据库时钟**。

多实例部署时，两台机器的本地时钟只要有偏差（宿主机没同步 NTP、容器从快照
恢复、有人手改过时钟），「起点」和「判定」就会用两个不同的钟 → 误差**随时长
累积** → 在飞、可能已经付费的任务被提前判「生成超时」，用户点重试就是第二笔
账单；反过来则超期继续轮询，占着队列槽位与上游配额。

这里钉住三件事：

1. **写入侧**：本轮起点由数据库写，不是调用方的本机时钟；
2. **判定侧**：超时判定读数据库时钟，不是本机时钟；
3. **读不到时钟时不许静默回退**本机时钟 —— 回退等于把刚赶走的漂移请回来，
   而且是静默的：有时按数据库时钟判、有时按本机时钟判，比一直判错更难排查。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from core.config import settings
from generation.runner import GenerationRunner
from generation.spec import GenerationRecord

_RECORD_ID = "c" * 32


def _record(started: datetime) -> GenerationRecord:
    return GenerationRecord(
        id=_RECORD_ID,
        kind="video",
        model="libtv-wan3-replacement",
        prompt="p",
        status="running",
        owner_id="u_001",
        created_at=started,
        timeout_started_at=started,
        external_id=f"{_RECORD_ID}:upstream",
        progress=42,
    )


async def test_started_at_is_written_by_the_database_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """把「本机时钟」拨快一小时，库里写的起点仍应是数据库时刻。"""
    import modules.task.pipeline as pipeline_mod
    from db.clock import read_now
    from db.session import get_session_factory
    from modules.task.models import VideoTask
    from modules.task.pipeline import VideoTaskStore

    class _SkewedDatetime(datetime):
        """一台本地时钟快了一小时的机器。"""

        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return super().now(tz) + timedelta(hours=1)  # type: ignore[arg-type]

    task_id = uuid.uuid4().hex
    monkeypatch.setattr(pipeline_mod, "datetime", _SkewedDatetime)

    async with get_session_factory()() as session:
        session.add(
            VideoTask(
                id=task_id,
                title="clock-source",
                prompt="p",
                model="libtv-wan3-replacement",
                model_id="libtv-wan3-replacement",
                status="running",
                progress=48,
                author_id="test-user",
                external_id=f"{task_id}:upstream",
                started_at=datetime.now(tz=UTC) - timedelta(minutes=5),
            )
        )
        await session.commit()
        try:
            assert await VideoTaskStore(session).extend_deadline(task_id) is True
            await session.commit()
            row = await session.get(VideoTask, task_id)
            assert row is not None
            assert row.started_at is not None
            started = row.started_at
            if started.tzinfo is None:  # sqlite 读回来是 naive，按 UTC 解释
                started = started.replace(tzinfo=UTC)
            db_now = await read_now(session)
        finally:
            fresh = await session.get(VideoTask, task_id)
            if fresh is not None:
                await session.delete(fresh)
                await session.commit()

    # 起点 ≈ 数据库时钟
    assert abs((started - db_now).total_seconds()) <= 5, started
    # 而不是「被拨快一小时的本地时钟」：那条路会让 elapsed 白算一小时
    assert started < datetime.now(tz=UTC) + timedelta(seconds=30), started


def test_timeout_decision_follows_the_database_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超时判定读数据库时钟：把「现在」拨回起点之前，就不该判超时。

    这条钉的是**判定链路**（不是纯函数）：记录按本机时钟看已经超过墙钟预算
    （`generation_timeout_sec` + 10 分钟），但数据库时钟说「起点还没到」——此时若还用本机时钟，
    一条在飞的已付费任务会被当场判死。
    """
    import asyncio

    import generation.runner as runner_mod
    from infra.ai.base import GenerationProgress, GenerationState
    from infra.queue.base import Job
    from infra.queue.memory import MemoryJobQueue

    started = datetime.now(tz=UTC) - timedelta(seconds=settings.generation_timeout_sec + 600)
    record = _record(started)
    scheduled: list[tuple[str, str, int, float]] = []
    failed: list[str] = []

    class _FakeSession:
        async def __aenter__(self):  # noqa: ANN204
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    class _FakeStore:
        async def load(self, record_id: str) -> GenerationRecord:
            return record

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            return False

        async def mark_failed(self, record_id: str, error: str) -> bool:
            failed.append(record_id)
            return True

    class _FakeProvider:
        poll_interval_sec = 5.0

        async def poll(self, external_id: str, *, model: str = "") -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.RUNNING,
                progress=42,
            )

    async def fake_schedule(
        kind: str,
        record_id: str,
        *,
        polls: int,
        delay: float,
        external_id: str | None = None,
    ) -> None:
        scheduled.append((kind, record_id, polls, delay))

    async def fake_read_now(session: object) -> datetime:
        # 「现在」在起点之前 10 分钟：这台机器的钟比写起点的那台慢得多
        return started - timedelta(minutes=10)

    def _pipeline(kind: str) -> object:
        return type("P", (), {"store": staticmethod(lambda s: _FakeStore())})()

    monkeypatch.setattr(runner_mod, "get_session_factory", lambda: lambda: _FakeSession())
    monkeypatch.setattr(runner_mod, "get_pipeline", _pipeline)
    monkeypatch.setattr(runner_mod, "_provider_for", lambda pipeline, model: _FakeProvider())
    monkeypatch.setattr(runner_mod, "read_now", fake_read_now)

    runner = GenerationRunner(MemoryJobQueue())
    monkeypatch.setattr(runner, "_schedule_poll", fake_schedule)

    asyncio.run(
        runner.handle_poll(
            Job(
                name="generation.poll",
                payload={"kind": "video", "record_id": _RECORD_ID, "polls": 7},
            )
        )
    )

    assert failed == [], "被判超时了：判定用的不是数据库时钟"
    assert scheduled, "应该继续排下一跳，而不是把任务判死"


def test_clock_read_failure_is_not_silently_replaced(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """读不到数据库时钟就让这一跳失败，不许悄悄换成本机时钟。

    回退到本机时钟是最坏的一种失败：它把刚赶走的漂移请回来，而且**静默**——
    「有时按数据库时钟判、有时按本机时钟判」比一直判错更难排查。所以这一跳
    要**明确失败**（留下错误日志、交给 worker 重试），而不是继续判超时。
    """
    import asyncio

    import generation.runner as runner_mod
    from infra.ai.base import GenerationProgress, GenerationState
    from infra.queue.base import Job
    from infra.queue.memory import MemoryJobQueue

    # 按本机时钟看已经超时（超过 generation_timeout_sec 预算 10 分钟）：一旦回退到本机时钟，
    # 这条记录会被当场判死 —— 那正是这里要防的。
    started = datetime.now(tz=UTC) - timedelta(seconds=settings.generation_timeout_sec + 600)
    record = _record(started)
    failed: list[str] = []

    class _FakeSession:
        async def __aenter__(self):  # noqa: ANN204
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    class _FakeStore:
        async def load(self, record_id: str) -> GenerationRecord:
            return record

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            return False

        async def mark_failed(self, record_id: str, error: str) -> bool:
            failed.append(record_id)
            return True

    class _FakeProvider:
        poll_interval_sec = 5.0

        async def poll(self, external_id: str, *, model: str = "") -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.RUNNING,
                progress=42,
            )

    async def boom(session: object) -> datetime:
        raise RuntimeError("读不到数据库时钟")

    def _pipeline(kind: str) -> object:
        return type("P", (), {"store": staticmethod(lambda s: _FakeStore())})()

    monkeypatch.setattr(runner_mod, "get_session_factory", lambda: lambda: _FakeSession())
    monkeypatch.setattr(runner_mod, "get_pipeline", _pipeline)
    monkeypatch.setattr(runner_mod, "_provider_for", lambda pipeline, model: _FakeProvider())
    monkeypatch.setattr(runner_mod, "read_now", boom)

    runner = GenerationRunner(MemoryJobQueue())
    caplog.set_level("ERROR", logger="generation.runner")

    asyncio.run(
        runner.handle_poll(
            Job(
                name="generation.poll",
                payload={"kind": "video", "record_id": _RECORD_ID, "polls": 7},
            )
        )
    )

    assert failed == [], "读不到时钟却仍按某个钟判了超时"
    assert "读不到数据库时钟" in caplog.text, "这一跳必须明确失败，不能静默继续"
