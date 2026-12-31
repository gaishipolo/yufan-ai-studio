"""框架级启动恢复（R11-01）与审计启动自检（R11-05）。

恢复分成四类：续轮询 / 同步供应商孤儿 / 提交结果未知 / 建了记录没进队列。
最容易漏的是第二类：同步供应商的 `poll()` 恒返回 FAILED，照抄 task 的恢复器
会把一条本来该等人重试的记录判死，还多发一条失败事件。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.events import get_event_bus
from db.outbox import OutboxEvent
from db.session import get_session_factory
from generation.events import (
    EVT_GENERATION_FAILED,
    EVT_GENERATION_FINALIZE,
    EVT_GENERATION_REDISPATCH,
)
from generation.recovery import (
    SYNC_PROVIDER_ORPHAN_MESSAGE,
    recover_declared,
    recover_kind,
)
from generation.spec import STATUS_FAILED, STATUS_QUEUED, STATUS_RUNNING
from modules.image.models import ImageJob

_OLD = datetime.now(tz=UTC) - timedelta(hours=2)


class _Runner:
    def __init__(self) -> None:
        self.resumed: list[str] = []
        self.dispatched: list[str] = []

    async def resume(self, kind: str, rid: str, *, delay: float = 0) -> None:
        self.resumed.append(rid)

    async def dispatch(self, kind: str, rid: str) -> str:
        self.dispatched.append(rid)
        return "ok"


def _router(
    monkeypatch: pytest.MonkeyPatch, *, supports_poll: bool | None, known: bool = True
) -> None:
    class _Provider:
        pass

    if supports_poll is not None:
        _Provider.supports_poll = supports_poll

    class _Spec:
        provider = "fake"

    class _Router:
        def resolve(self, model: str) -> _Spec | None:
            return _Spec() if known else None

        def provider_for(self, model: str) -> _Provider:
            return _Provider()

    monkeypatch.setattr("generation.recovery.get_model_router", lambda: _Router())


async def _insert(**overrides: Any) -> str:
    base: dict[str, Any] = {
        "name": "recovery-probe",
        "prompt": "probe",
        "status": STATUS_QUEUED,
        "owner_id": "owner-1",
        "model": "echo",
        "model_id": "echo-image",
        "created_at": _OLD,
    }
    base.update(overrides)
    job = ImageJob(**base)
    async with get_session_factory()() as session:
        session.add(job)
        await session.commit()
        return job.id


async def _delete(ids: list[str]) -> None:
    async with get_session_factory()() as session:
        for rid in ids:
            obj = await session.get(ImageJob, rid)
            if obj is not None:
                await session.delete(obj)
        await session.commit()


async def _status(rid: str) -> tuple[str, str | None]:
    async with get_session_factory()() as session:
        job = await session.get(ImageJob, rid)
        assert job is not None
        return job.status, job.error_message


@pytest.fixture
def created_ids() -> Iterator[list[str]]:
    ids: list[str] = []
    yield ids
    if ids:
        asyncio.run(_delete(ids))


@pytest.fixture(autouse=True)
def _needs_db(client: TestClient) -> None:
    """触发 session 级夹具：建表 + seed，后面才能直接开会话。"""


async def test_async_running_job_is_resumed_not_resubmitted(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _router(monkeypatch, supports_poll=True)
    rid = await _insert(status=STATUS_RUNNING, external_id="task-123")
    created_ids.append(rid)

    runner = _Runner()
    counts = await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    # 库里可能有别的测试留下的未终态记录，只断言自己造的这条
    assert counts["resume_poll"] >= 1
    assert rid in runner.resumed
    assert rid not in runner.dispatched, "已有 external_id 绝不重新提交（会二次计费）"


async def test_sync_provider_orphan_is_failed_not_resumed(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Agnes 的 poll() 恒返回 FAILED，不能让 runner.resume 把它判死后再发事件。"""
    _router(monkeypatch, supports_poll=False)
    rid = await _insert(status=STATUS_RUNNING, external_id="task-sync")
    created_ids.append(rid)

    runner = _Runner()
    counts = await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert counts["sync_orphan"] >= 1
    assert rid not in runner.resumed
    assert rid not in runner.dispatched
    status, error = await _status(rid)
    assert status == STATUS_FAILED
    assert error == SYNC_PROVIDER_ORPHAN_MESSAGE


async def test_fresh_sync_running_job_is_left_for_owner_instance(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """已提交的同步记录在落盘窗口内属于另一个实例正在执行的活：启动恢复不能判死。"""
    _router(monkeypatch, supports_poll=False)
    now = datetime.now(tz=UTC)
    rid = await _insert(
        status=STATUS_RUNNING,
        external_id="task-sync-live",
        submit_mode="sync",
        started_at=now,
        created_at=now,
    )
    created_ids.append(rid)

    runner = _Runner()
    counts = await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert rid not in runner.resumed
    assert rid not in runner.dispatched
    assert (await _status(rid))[0] == STATUS_RUNNING, "落盘窗口内不能被判成 sync_orphan"
    assert counts["skipped"] >= 1


async def test_submit_unknown_is_failed_directly_for_review(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _router(monkeypatch, supports_poll=True)
    rid = await _insert(submit_attempts=1)
    created_ids.append(rid)

    runner = _Runner()
    counts = await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert counts["needs_review"] >= 1
    assert rid not in runner.dispatched, "已确定结果未知，不再投注定失败的 job"
    assert rid not in runner.resumed
    assert (await _status(rid))[0] == STATUS_FAILED


async def test_failed_recovery_writes_durable_outbox_event(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """恢复判死必须把失败事件写进 outbox，而不是 commit 后再 publish。"""
    _router(monkeypatch, supports_poll=True)
    rid = await _insert(submit_attempts=1)
    created_ids.append(rid)

    await recover_kind("image", runner=_Runner())  # type: ignore[arg-type]

    async with get_session_factory()() as session:
        rows = (
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.name == EVT_GENERATION_FAILED)
            )
        ).all()
    payloads = [json.loads(row.payload) for row in rows]
    assert any(item.get("record_id") == rid for item in payloads), payloads


async def test_queued_without_attempt_is_resubmitted(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _router(monkeypatch, supports_poll=True)
    rid = await _insert()
    created_ids.append(rid)

    runner = _Runner()
    counts = await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert counts["resubmit"] >= 1
    assert rid in runner.dispatched


async def test_dispatch_failure_during_recovery_is_retried_from_outbox(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """入队失败不能停在 queued 等人重启：写 outbox 补偿事件让投递器重投。"""

    class _FailingRunner(_Runner):
        async def dispatch(self, kind: str, rid: str) -> str:
            raise RuntimeError("queue down")

    _router(monkeypatch, supports_poll=True)
    rid = await _insert()
    created_ids.append(rid)

    counts = await recover_kind("image", runner=_FailingRunner())  # type: ignore[arg-type]
    assert counts["resubmit_deferred"] >= 1

    async with get_session_factory()() as session:
        rows = (
            await session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.name == EVT_GENERATION_REDISPATCH
                )
            )
        ).all()
    payloads = [json.loads(row.payload) for row in rows]
    assert any(item.get("record_id") == rid for item in payloads), payloads


async def test_recover_declared_skips_modules_with_own_startup(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """旧模块有自己的恢复器时框架不插手，避免同一条记录被处置两次。"""
    _router(monkeypatch, supports_poll=True)
    rid = await _insert()
    created_ids.append(rid)

    class _Spec:
        recovery_kinds = ("image",)
        startup = object()

    assert await recover_declared([_Spec()]) == {}
    assert (await _status(rid))[0] == STATUS_QUEUED


async def test_submit_mode_snapshot_wins_over_current_catalog(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """记录自身的形态快照优先：供应商换配置不能把历史记录重新分类（R12-05）。"""
    _router(monkeypatch, supports_poll=False)  # 当前目录说「同步」
    rid = await _insert(
        status=STATUS_RUNNING, external_id="task-x", submit_mode="async"
    )
    created_ids.append(rid)

    runner = _Runner()
    await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert rid in runner.resumed, "快照说可轮询，就不能按当前目录置失败"
    assert rid not in runner.dispatched, "已有 external_id 绝不重新提交"


async def test_sync_snapshot_is_failed_not_resumed(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _router(monkeypatch, supports_poll=True)  # 当前目录说「可轮询」
    rid = await _insert(
        status=STATUS_RUNNING, external_id="task-x", submit_mode="sync"
    )
    created_ids.append(rid)

    runner = _Runner()
    await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert rid not in runner.resumed
    assert (await _status(rid))[0] == STATUS_FAILED


async def test_provider_without_supports_poll_defaults_to_not_pollable(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """缺省选安全的一边：新同步供应商忘了声明也不会被 resume 判死（R12-05）。"""
    _router(monkeypatch, supports_poll=None)
    rid = await _insert(status=STATUS_RUNNING, external_id="task-x")
    created_ids.append(rid)

    runner = _Runner()
    await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert rid not in runner.resumed
    assert (await _status(rid))[0] == STATUS_FAILED


async def test_unknown_model_without_snapshot_is_not_resumed(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """老记录 + 当前目录已没这个模型：不许走 provider_for 的单供应商兜底（R12-05）。"""
    _router(monkeypatch, supports_poll=True, known=False)
    rid = await _insert(
        status=STATUS_RUNNING, external_id="task-x", model_id="retired-model"
    )
    created_ids.append(rid)

    runner = _Runner()
    await recover_kind("image", runner=runner)  # type: ignore[arg-type]

    assert rid not in runner.resumed
    assert (await _status(rid))[0] == STATUS_FAILED


async def test_double_declaration_is_logged_but_not_an_alarm(caplog: Any) -> None:
    """「自带恢复器 + 声明负责的 kind」必须留痕，但**不是告警**（R12-07）。

    这组合是预期状态（task 就是：自己的 `startup` 处理三条恢复路径，同时声明
    `recovery_kinds=("video",)` 让矩阵守卫画得出来）。按 WARNING 打等于每次启动
    响一次，只会教人忽略告警。
    """

    class _Spec:
        name = "both"
        recovery_kinds = ("image",)
        startup = object()

    with caplog.at_level("INFO"):
        assert await recover_declared([_Spec()]) == {}
    assert "自带恢复器" in caplog.text
    assert "由该模块的 startup 负责" in caplog.text
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_audit_sink_is_catalogued() -> None:
    from api.ports import PORT_CATALOG, port_status

    assert any(spec.name == "audit-sink" for spec in PORT_CATALOG)
    names = [spec.name for spec, _ in port_status()]
    assert "audit-sink" in names, "启动日志必须能看到审计写入端有没有接上"


def test_prod_startup_requires_audit_sink() -> None:
    import core.audit as audit
    from db.audit_sink import write

    had_sink = audit.has_audit_sink()
    try:
        audit.reset_audit_sink()
        assert audit.ensure_audit_sink("test") is None, "非 prod 允许静默跳过"
        with pytest.raises(RuntimeError, match="审计写入端"):
            audit.ensure_audit_sink("prod")
        audit.set_audit_sink(write)
        assert audit.ensure_audit_sink("prod") is None
    finally:
        if had_sink:
            audit.set_audit_sink(write)
        else:
            audit.reset_audit_sink()


async def test_submit_unknown_inside_driver_budget_is_not_failed(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _router(monkeypatch, supports_poll=True)
    monkeypatch.setattr(
        "generation.recovery.submit_budget_sec",
        lambda kind, model: 600.0,
    )
    rid = await _insert(submit_attempts=1, started_at=datetime.now(tz=UTC))
    created_ids.append(rid)

    counts = await recover_kind("image", runner=_Runner())  # type: ignore[arg-type]

    assert counts["needs_review"] == 0
    assert (await _status(rid))[0] != STATUS_FAILED


async def test_submit_unknown_past_driver_budget_is_failed(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _router(monkeypatch, supports_poll=True)
    monkeypatch.setattr(
        "generation.recovery.submit_budget_sec",
        lambda kind, model: 600.0,
    )
    rid = await _insert(
        submit_attempts=1,
        started_at=datetime.now(tz=UTC) - timedelta(seconds=601),
    )
    created_ids.append(rid)

    counts = await recover_kind("image", runner=_Runner())  # type: ignore[arg-type]

    assert counts["needs_review"] >= 1
    assert (await _status(rid))[0] == STATUS_FAILED


async def test_submit_window_follows_the_database_clock(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """提交窗口的「现在」取数据库时钟：把时钟拨回起点之前，窗口仍开着。

    提交窗口的起点是**别的机器**写的（那一台负责提交）。若判定用本机时钟，
    两台机器的时钟偏差会随时长累积 —— 窗口内的记录会被提前判死，而上游可能
    已经受理并计费，用户重试就是第二笔账单。
    """
    _router(monkeypatch, supports_poll=True)
    monkeypatch.setattr(
        "generation.recovery.submit_budget_sec",
        lambda kind, model: 600.0,
    )
    rid = await _insert(
        submit_attempts=1,
        started_at=datetime.now(tz=UTC) - timedelta(seconds=601),
    )
    created_ids.append(rid)

    # 数据库时钟被拨回 10 分钟前：「已过去 601 秒」其实是「才过去 1 秒」
    shifted = datetime.now(tz=UTC) - timedelta(seconds=600)

    async def fake_read_now(session: object) -> datetime:
        return shifted

    monkeypatch.setattr("generation.recovery.read_now", fake_read_now)

    counts = await recover_kind("image", runner=_Runner())  # type: ignore[arg-type]

    assert counts["needs_review"] == 0
    assert (await _status(rid))[0] != STATUS_FAILED


def test_video_reconcile_threshold_covers_submit_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import modules.task.maintenance as maintenance

    monkeypatch.setattr(maintenance.settings, "task_reconcile_stale_sec", 900)
    monkeypatch.setattr(maintenance, "max_submit_budget_sec", lambda kind: 1680.0)

    assert maintenance._effective_stale_after_sec() >= 1680


async def test_finalize_event_replays_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    import generation.recovery as recovery

    seen: list[tuple[str, str]] = []

    class _Runner:
        async def finalize(self, kind: str, record_id: str) -> None:
            seen.append((kind, record_id))

    monkeypatch.setattr(recovery, "get_runner", lambda: _Runner())

    await get_event_bus().publish_strict(
        EVT_GENERATION_FINALIZE, kind="image", record_id="probe-finalize"
    )

    assert seen == [("image", "probe-finalize")]


def test_recover_declared_isolates_a_failing_kind() -> None:
    """一个 kind 未注册（或 DB 抖动）不能让进程起不来，也不能连累其余 kind。"""
    from types import SimpleNamespace

    from generation.pipeline import register_pipeline
    from infra.ai.base import Capability

    class _OkPipeline:
        kind = "test-recovery-ok"
        capability = Capability.IMAGE

        async def list_unfinished(
            self, session: object, limit: int | None = None, *, stale_after_sec: int | None = None
        ) -> list[object]:
            return []

        def store(self, session: object) -> object:  # pragma: no cover - 没有记录
            raise AssertionError("空恢复不该碰 store")

    from generation.pipeline import pipelines

    register_pipeline(_OkPipeline)
    broken = SimpleNamespace(name="broken", recovery_kinds=("no-such-kind",))
    healthy = SimpleNamespace(name="healthy", recovery_kinds=("test-recovery-ok",))

    try:
        result = asyncio.run(recover_declared([broken, healthy]))
    finally:
        # 注册表是进程单例：留着这个假 kind，后面的 libtv 对账会遍历所有
        # pipeline 并调用它的 store()，把无关用例带红。
        pipelines.remove("test-recovery-ok")

    assert "test-recovery-ok" in result, "前一个 kind 失败不该让后面的不执行"
    assert "no-such-kind" not in result


async def test_recovery_counts_records_finished_elsewhere(
    created_ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """续接前发现已终态：要计入 skipped，让「0 条」与「没有记录」可区分。"""
    import generation.recovery as recovery_module

    rid = await _insert(
        status=STATUS_RUNNING,
        external_id="ext-done",
        submit_mode="async",
    )
    created_ids.append(rid)

    async def _already_done(kind: str, record: object) -> bool:
        return False

    monkeypatch.setattr(recovery_module, "_mark_running", _already_done)
    counts = await recover_kind("image")
    assert counts["skipped"] >= 1


def test_submit_budget_falls_back_to_driver_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """模型目录半初始化时，预算仍要从驱动配置里拿到，不能悄悄回落到 900。"""
    import generation.recovery as recovery

    def explode(kind: str) -> list[float]:
        return [1650.0]

    monkeypatch.setattr(
        recovery,
        "get_model_router",
        lambda: (_ for _ in ()).throw(RuntimeError("catalog half-init")),
    )
    monkeypatch.setattr(recovery, "registered_submit_budgets", explode)
    assert recovery.max_submit_budget_sec("video") == 1680.0


def test_low_threshold_warning_is_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import modules.task.maintenance as maintenance

    monkeypatch.setattr(maintenance.settings, "task_reconcile_stale_sec", 777)
    monkeypatch.setattr(maintenance, "max_submit_budget_sec", lambda kind: 4321.0)
    caplog.set_level("WARNING", logger=maintenance.__name__)

    assert maintenance._effective_stale_after_sec() == 4321
    assert maintenance._effective_stale_after_sec() == 4321
    hits = [record for record in caplog.records if "4321 秒执行" in record.message]
    assert len(hits) == 1
