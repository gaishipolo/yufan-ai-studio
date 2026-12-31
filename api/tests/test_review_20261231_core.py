"""2026-12-31 核心骨架审查修复的回归用例（generation 部分）。

每条用例对应 docs/REVIEW_2026-12-31_CORE.md 的编号：
P2-3 / P2-5 / P2-6 / P2-7。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from generation.pipeline import pipelines, register_pipeline
from generation.spec import GenerationRecord
from infra.ai.base import Capability, GenerationProgress, GenerationState
from infra.queue.base import Job
from infra.queue.memory import MemoryJobQueue


@pytest.fixture(autouse=True)
def _drop_probe_pipelines():
    before = set(pipelines.names())
    yield
    for kind in set(pipelines.names()) - before:
        pipelines.remove(kind)


# --------------------------------------------------------------------------- #
# P2-3：submit_unknown 不能在提交窗口内被重投的 submit job 立刻判死
# --------------------------------------------------------------------------- #
def _unknown_store(started: datetime):
    class _Store:
        def __init__(self) -> None:
            self.failed: str | None = None

        async def load(self, record_id: str) -> GenerationRecord:
            return GenerationRecord(
                id=record_id,
                kind="probe-unknown",
                model="seedance-2.5",
                prompt="p",
                status="running",
                owner_id="u_001",
                submit_attempts=1,
                external_id=None,
                created_at=started,
                timeout_started_at=started,
            )

        async def mark_failed(self, record_id: str, error: str) -> bool:
            self.failed = error
            return True

        async def mark_submitting(self, record_id: str) -> bool:  # pragma: no cover
            raise AssertionError("结果未知的记录绝不能重新提交")

    return _Store()


def _run_unknown(monkeypatch: pytest.MonkeyPatch, started: datetime) -> str | None:
    import generation.runner as runner_module
    from modules.model_driver.drivers.echo import EchoProvider

    store = _unknown_store(started)

    async def _no_submit(self: object, request: object) -> str:  # pragma: no cover
        raise AssertionError("结果未知的记录绝不能调用供应商提交")

    monkeypatch.setattr(EchoProvider, "submit", _no_submit)

    class _Provider:
        name = "fake"

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return _Provider()

    async def fake_record(session: object, name: str, **payload: object) -> str:
        return "evt"

    class _Pipeline:
        kind = "probe-unknown"
        capability = Capability.IMAGE

        def store(self, session: object) -> object:
            return store

        async def build_request(self, record: object) -> None:  # pragma: no cover
            return None

    register_pipeline(_Pipeline)
    monkeypatch.setattr(runner_module, "get_model_router", lambda: _Router())
    monkeypatch.setattr(runner_module, "record_event", fake_record)

    asyncio.run(
        runner_module.GenerationRunner(MemoryJobQueue()).handle_submit(
            Job(name=runner_module.JOB_SUBMIT, payload={"kind": "probe-unknown", "record_id": "r1"})
        )
    )
    return store.failed


def test_submit_unknown_inside_window_is_not_failed_by_redelivered_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2-3：停机 release 后重投的 submit job 落在提交窗口内，不能立刻判死。"""
    failed = _run_unknown(monkeypatch, datetime.now(tz=UTC))
    assert failed is None, f"窗口内被判死：{failed}"


def test_submit_unknown_past_window_is_still_failed_in_handle_submit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2-3 反向：超过提交窗口仍停在 submit_unknown 的记录照旧判死交人工核对。"""
    failed = _run_unknown(monkeypatch, datetime.now(tz=UTC) - timedelta(hours=2))
    assert failed is not None and "提交结果未知" in failed


# --------------------------------------------------------------------------- #
# P2-5：同步形态的提交窗口要算上落盘预算（与 submit job 硬超时同口径）
# --------------------------------------------------------------------------- #
def test_submit_window_for_sync_shape_includes_persist_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import generation.recovery as recovery

    monkeypatch.setattr(recovery.settings, "generation_persist_timeout_sec", 300)
    monkeypatch.setattr(recovery, "submit_budget_sec", lambda kind, model: 210.0)
    monkeypatch.setattr(recovery, "_supports_poll", lambda record: False)
    now = datetime.now(tz=UTC)
    base = GenerationRecord(
        id="r1",
        kind="image",
        model="m",
        prompt="",
        status="running",
        owner_id="u",
        submit_attempts=1,
        timeout_started_at=now - timedelta(seconds=300),
    )
    assert recovery._submit_window_open(base, now) is True, "300s 仍在 210+300 的窗口内"
    from dataclasses import replace

    expired = replace(base, timeout_started_at=now - timedelta(seconds=600))
    assert recovery._submit_window_open(expired, now) is False


# --------------------------------------------------------------------------- #
# P2-6：max_submit_budget_sec("model_driver") 要能聚合全部能力的模型预算
# --------------------------------------------------------------------------- #
def test_max_submit_budget_for_model_driver_uses_all_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import generation.recovery as recovery

    seen: list[object] = []

    class _Spec:
        def __init__(self, model_id: str) -> None:
            self.id = model_id

    class _Router:
        def models(self, capability: object = None):
            seen.append(capability)
            return (_Spec("libtv/x"), _Spec("agnes/y"))

    monkeypatch.setattr(recovery, "get_model_router", lambda: _Router())
    monkeypatch.setattr(
        recovery,
        "_declared_submit_budget",
        lambda model: 1650.0 if model == "libtv/x" else 180.0,
    )

    assert recovery.max_submit_budget_sec("model_driver") == 1680.0
    assert seen == [None], "model_driver 不是单一能力，必须向路由取全部模型"


# --------------------------------------------------------------------------- #
# P2-7：结算补拉必须在轮询预算之外；慢账单接口不能让已成功任务反复超时
# --------------------------------------------------------------------------- #
def test_settled_billing_fetch_does_not_eat_poll_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import generation.runner as runner_module

    succeeded: list[str] = []

    class _Store:
        async def load(self, record_id: str) -> GenerationRecord:
            return GenerationRecord(
                id=record_id,
                kind="probe-slow-settle",
                model="seedance-2.5",
                prompt="p",
                status="running",
                owner_id="u_001",
                external_id="ext-1",
                progress=40,
            )

        async def mark_succeeded(self, record_id: str, **kwargs: object) -> bool:
            succeeded.append(record_id)
            return True

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            return True

        async def mark_failed(self, record_id: str, error: str) -> bool:  # pragma: no cover
            return True

    class _Provider:
        name = "slow-billing"

        async def poll(
            self, external_id: str, model: str | None = None
        ) -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.SUCCEEDED,
                progress=100,
                output_url="https://example.com/a.png",
            )

        async def fetch_settled_billing(self, *, task_id: str, external_ref: str):
            await asyncio.sleep(0.3)
            return None

    class _Pipeline:
        kind = "probe-slow-settle"
        capability = Capability.IMAGE

        def store(self, session: object) -> _Store:
            return _Store()

        async def build_request(self, record: object) -> None:  # pragma: no cover
            return None

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return _Provider()

    async def fake_record(session: object, name: str, **payload: object) -> str:
        return "evt"

    from billing_support import restore_billing_port

    restore_billing_port()
    register_pipeline(_Pipeline)
    monkeypatch.setattr(runner_module, "get_model_router", _Router)
    monkeypatch.setattr(runner_module, "record_event", fake_record)
    monkeypatch.setattr(runner_module, "_POLL_QUERY_BUDGET_SEC", 0.08)

    asyncio.run(
        runner_module.GenerationRunner(MemoryJobQueue()).handle_poll(
            Job(
                name=runner_module.JOB_POLL,
                payload={"kind": "probe-slow-settle", "record_id": "r1", "polls": 1},
                max_attempts=1,
            )
        )
    )

    assert succeeded == ["r1"], "结算补拉慢不能阻止已成功任务落终态"


# --------------------------------------------------------------------------- #
# P2-4：model_driver 必须能接提交台账回填（DriverJobStore 实现 ExternalIdRecoverable）
# --------------------------------------------------------------------------- #
def test_model_driver_recovery_backfills_ledger_external_id(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    import generation.recovery as recovery_module
    from db.session import get_session_factory
    from modules.model_driver.models import DriverJob

    rid_holder: dict[str, str] = {}

    async def _insert() -> str:
        async with get_session_factory()() as session:
            job = DriverJob(
                name="ledger-backfill",
                prompt="p",
                model="echo-image",
                capability="image",
                owner_id="u_001",
                status="queued",
                submit_attempts=1,
                submit_mode="async",
            )
            session.add(job)
            await session.commit()
            return job.id

    async def _cleanup(rid: str) -> None:
        async with get_session_factory()() as session:
            row = await session.get(DriverJob, rid)
            if row is not None:
                await session.delete(row)
                await session.commit()

    rid = asyncio.run(_insert())
    rid_holder["id"] = rid

    async def _fake_lookup(record_id: str) -> str | None:
        return "task-from-ledger" if record_id == rid else None

    class _Runner:
        def __init__(self) -> None:
            self.resumed: list[str] = []
            self.dispatched: list[str] = []

        async def resume(self, kind: str, record_id: str, *, delay: float = 0) -> None:
            self.resumed.append(record_id)

        async def dispatch(self, kind: str, record_id: str) -> str:  # pragma: no cover
            self.dispatched.append(record_id)
            return "ok"

    runner = _Runner()
    monkeypatch.setattr(recovery_module, "lookup_recovery_external_id", _fake_lookup)
    try:
        asyncio.run(recovery_module.recover_kind("model_driver", runner=runner))

        async def _load():
            async with get_session_factory()() as session:
                return await session.get(DriverJob, rid)

        job = asyncio.run(_load())
        assert job is not None
        assert job.external_id == "task-from-ledger", "台账凭证必须能回填到 driver_jobs"
        assert job.submit_attempts == 1, "回填不复位提交计数（复位会允许重复提交）"
        assert job.submit_mode == "async"
        assert rid in runner.resumed, "回填后应续接轮询"
        assert rid not in runner.dispatched
    finally:
        asyncio.run(_cleanup(rid_holder.get("id", "")))


# --------------------------------------------------------------------------- #
# P2-8：出网校验的主机名尾部点不能被绕过
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "url",
    [
        "http://localhost.:8080/x",
        "http://127.0.0.1.:8080/x",
        "http://metadata.google.internal./computeMetadata",
        "http://foo.internal./x",
    ],
)
def test_validate_public_url_rejects_trailing_dot_bypass(url: str) -> None:
    from infra.http import validate_public_url

    with pytest.raises(ValueError):
        validate_public_url(url)


# --------------------------------------------------------------------------- #
# P2-9：Scheduler._release 必须有超时（存储挂死不能拖死全部周期任务）
# --------------------------------------------------------------------------- #
async def test_scheduler_release_has_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import time as time_module

    import core.scheduler as scheduler_mod
    from core.scheduler import PeriodicJob, Scheduler

    monkeypatch.setattr(scheduler_mod, "RELEASE_TIMEOUT_SEC", 0.1, raising=False)
    ran: list[str] = []

    class _HungReleaseLease:
        name = "hung-release"

        def acquire(self, name: str, *, ttl: float = 60.0) -> bool:
            return True

        def release(self, name: str) -> None:
            time_module.sleep(5)

    async def handler() -> None:
        ran.append("ran")

    scheduler = Scheduler(
        [PeriodicJob("asset.gc", 60, handler, immediate=True, leader_only=True)],
        elector=_HungReleaseLease(),  # type: ignore[arg-type]
    )
    scheduler.start(now=0.0)
    started = time_module.perf_counter()
    executed = await asyncio.wait_for(scheduler.run_once(0.0), timeout=3)
    elapsed = time_module.perf_counter() - started

    assert elapsed < 2.0, f"release 没有超时：run_once 被按住 {elapsed:.1f}s"
    assert executed == ["asset.gc"] and ran == ["ran"]


# --------------------------------------------------------------------------- #
# P2-10：handler 自己抛的 TimeoutError 不是「调度超时」，不能进长冷却
# --------------------------------------------------------------------------- #
async def test_handler_own_timeout_error_is_not_treated_as_scheduler_timeout() -> None:
    from core.scheduler import PeriodicJob, Scheduler

    class _Lease:
        name = "recording"

        def __init__(self) -> None:
            self.released = 0

        def acquire(self, name: str, *, ttl: float = 60.0) -> bool:
            return True

        def release(self, name: str) -> None:
            self.released += 1

    calls: list[int] = []

    async def handler() -> None:
        calls.append(1)
        raise TimeoutError("handler 内部自己的超时")

    elector = _Lease()
    scheduler = Scheduler(
        [PeriodicJob("asset.gc", 60.0, handler, immediate=True, leader_only=True, timeout=30.0)],
        elector=elector,  # type: ignore[arg-type]
    )
    scheduler.start(now=0.0)
    await scheduler.run_once(0.0)
    assert elector.released == 1, "普通异常收尾必须释放租约"
    await scheduler.run_once(60.0)
    assert calls == [1, 1], "handler 自己的 TimeoutError 被当成调度超时，任务被冷却跳过"


# --------------------------------------------------------------------------- #
# P2-11：release 与接管并发时不能删掉接管者刚写的新租约
# --------------------------------------------------------------------------- #
def test_release_cannot_delete_a_lease_taken_over_mid_release() -> None:
    import copy

    import core.coordination as coordination
    from core.coordination import BackendLeaderElector

    lease_key = "system/leases/asset.gc.json"

    class _HookStorage:
        def __init__(self) -> None:
            self.data: dict[str, object] = {}
            self.on_remove = None

        def exists(self, key: str) -> bool:
            return key in self.data

        def read(self, key: str) -> object:
            if key not in self.data:
                raise FileNotFoundError(key)
            return copy.deepcopy(self.data[key])

        def create(self, key: str, value: object) -> bool:
            if key in self.data:
                return False
            self.data[key] = copy.deepcopy(value)
            return True

        def remove(self, key: str) -> None:
            callback = self.on_remove
            if key == lease_key and callback is not None:
                self.on_remove = None
                callback()
            self.data.pop(key, None)

    storage = _HookStorage()
    first = BackendLeaderElector(storage=storage, instance_id="a")  # type: ignore[arg-type]
    second = BackendLeaderElector(storage=storage, instance_id="b")  # type: ignore[arg-type]
    assert first.acquire("asset.gc", ttl=100) is True

    b_won: list[bool] = []

    def takeover_mid_release() -> None:
        real_time = coordination.time.time
        # 时间走过租约到期点（但仍在接管票据 300s 有效期内）
        coordination.time.time = lambda: real_time() + 150
        try:
            b_won.append(second.acquire("asset.gc"))
        finally:
            coordination.time.time = real_time

    storage.on_remove = takeover_mid_release  # type: ignore[attr-defined]
    first.release("asset.gc")

    if b_won and b_won[0]:
        assert lease_key in storage.data and storage.data[lease_key]["holder"] == "b", (  # type: ignore[index]
            "A.release 删掉了 B 刚接管的新租约（B 以为自己是 leader）"
        )
    else:
        # 修复后：A 持有该代际的接管票据期间 B 抢不到，A 只删自己的租约
        assert lease_key not in storage.data


# --------------------------------------------------------------------------- #
# P2-10 边界：超时取消时 handler 的清理代码抛异常，不能拖垮同轮其它任务
# --------------------------------------------------------------------------- #
async def test_scheduler_survives_handler_raising_during_timeout_cancel() -> None:
    from core.coordination import LocalLeaderElector
    from core.scheduler import PeriodicJob, Scheduler

    ran: list[str] = []

    async def bad_cleanup() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise RuntimeError("清理失败") from None

    async def good() -> None:
        ran.append("good")

    scheduler = Scheduler(
        [
            PeriodicJob("bad.timeout", 60, bad_cleanup, immediate=True, timeout=0.05),
            PeriodicJob("good.after", 60, good, immediate=True),
        ],
        elector=LocalLeaderElector(),
    )
    scheduler.start(now=0.0)
    executed = await asyncio.wait_for(scheduler.run_once(0.0), timeout=3)
    assert "bad.timeout" not in executed
    assert "good.after" in executed and ran == ["good"]


# --------------------------------------------------------------------------- #
# P3-2 / P3-3 / P3-4：脚手架预检覆盖 apps 模块、权限码、关键字与尾随换行
# --------------------------------------------------------------------------- #
def test_scaffold_detects_error_code_clash_in_apps_modules(tmp_path) -> None:
    """错误码预检必须扫到 apps/*/api/src/modules（产品模块）。"""
    from scaffold import ModulePlan, ScaffoldError, _used_codes, create_module

    api_root = tmp_path / "api"
    (api_root / "src" / "modules").mkdir(parents=True)
    app_errors = tmp_path / "apps" / "workbench" / "api" / "src" / "modules" / "export"
    app_errors.mkdir(parents=True)
    (app_errors / "errors.py").write_text(
        'errors = ModuleErrors("export", slot=9)\n'
        "class ExportExists(AppError):\n"
        "    code = errors.code(409, 1)\n",
        encoding="utf-8",
    )
    assert 40991 in _used_codes(api_root), "apps 模块的错误码不在预检集合里"
    with pytest.raises(ScaffoldError, match="40991"):
        create_module(
            ModulePlan(name="foo", label="测试", perm="foo", slot=9), api_root
        )
    assert not (api_root / "src" / "modules" / "foo").exists()


def test_scaffold_rejects_clashing_permission_codes(tmp_path) -> None:
    from core.permissions import PermissionSpec, catalog
    from scaffold import ModulePlan, ScaffoldError, create_module

    modules = tmp_path / "src" / "modules" / "task"
    modules.mkdir(parents=True)
    (modules / "permissions.py").write_text(
        'from core.permissions import PermissionSpec\n'
        'P = PermissionSpec("clashperm:read", "看", group="g")\n',
        encoding="utf-8",
    )
    monkeypatch_spec = PermissionSpec("clashperm:create", "建", group="g")
    # 运行时目录（常量拼出来的权限码靠它）也一起验：临时塞进 catalog
    import core.permissions as permissions_module

    old = dict(permissions_module.catalog._specs)  # noqa: SLF001
    permissions_module.catalog.declare(monkeypatch_spec)
    try:
        with pytest.raises(ScaffoldError, match="clashperm:read"):
            create_module(
                ModulePlan(name="clash", label="冲突", perm="clashperm", slot=1), tmp_path
            )
        assert not (tmp_path / "src" / "modules" / "clash").exists()
    finally:
        permissions_module.catalog._specs.clear()  # noqa: SLF001
        permissions_module.catalog._specs.update(old)  # noqa: SLF001
    _ = catalog


def test_scaffold_rejects_python_keyword_and_trailing_newline_names(tmp_path) -> None:
    from scaffold import ModulePlan, ScaffoldError, validate

    with pytest.raises(ScaffoldError):
        validate(ModulePlan(name="class", label="类", perm="clazz", slot=1))
    with pytest.raises(ScaffoldError):
        validate(ModulePlan(name="voice\n", label="配音", perm="voice", slot=1))
    with pytest.raises(ScaffoldError):
        validate(ModulePlan(name="voice", label="配音", perm="voice\n", slot=1))


# --------------------------------------------------------------------------- #
# P3-6：outbox 终态行不能被并发的 park/defer 覆盖
# --------------------------------------------------------------------------- #
def test_outbox_late_failure_does_not_overwrite_delivered() -> None:
    from db.outbox import (
        OUTBOX_DELIVERED,
        OutboxEvent,
        _defer,
        _mark_delivered,
        _park,
        record,
    )
    from db.session import get_session_factory

    async def scenario() -> tuple[str, int, str]:
        async with get_session_factory()() as session:
            event_id = await record(session, "demo.race", x=1)
            await session.commit()
        await _mark_delivered(event_id, session_factory=get_session_factory())
        await _park(event_id, "late park", session_factory=get_session_factory())
        await _defer(event_id, "late defer", session_factory=get_session_factory())
        async with get_session_factory()() as session:
            row = await session.get(OutboxEvent, event_id)
            assert row is not None
            snapshot = (row.status, row.attempts, row.last_error)
            await session.delete(row)
            await session.commit()
        return snapshot

    assert asyncio.run(scenario()) == (OUTBOX_DELIVERED, 0, "")


# --------------------------------------------------------------------------- #
# P3-7：排队顺延的硬上限用数据库时钟，不用本机时钟
# --------------------------------------------------------------------------- #
def test_queued_extend_uses_database_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    import generation.runner as runner_module
    from infra.queue.base import Job
    from infra.queue.memory import MemoryJobQueue

    # 数据库时钟比本机快 1 小时：created_at 距数据库时钟 3h10m（超硬上限），
    # 但距本机时钟只有 2h10m（旧实现会误判为「还没到上限」）。
    db_now = datetime.now(tz=UTC) + timedelta(hours=1)
    created = db_now - timedelta(hours=3, minutes=10)
    timeout_started_at = db_now - timedelta(minutes=5)  # 未触发墙钟超时
    extended: list[str] = []

    class _Result:
        def __init__(self, value: datetime) -> None:
            self.value = value

        def scalar(self) -> datetime:
            return self.value

    class _FakeSession:
        async def __aenter__(self):  # noqa: ANN204
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def execute(self, statement: object) -> _Result:
            return _Result(db_now)

    class _Store:
        async def load(self, record_id: str) -> GenerationRecord:
            return GenerationRecord(
                id=record_id,
                kind="video",
                model="m",
                prompt="p",
                status="running",
                owner_id="u_001",
                external_id="ext-1",
                progress=48,
                created_at=created,
                timeout_started_at=timeout_started_at,
            )

        async def extend_deadline(self, record_id: str) -> bool:
            extended.append(record_id)
            return True

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            raise AssertionError("进度未变化不该调 mark_progress")

    class _Provider:
        poll_interval_sec = 5.0

        async def poll(self, external_id: str, *, model: str = "") -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.RUNNING,
                queued=True,
                progress=48,
            )

    runner = runner_module.GenerationRunner(MemoryJobQueue())

    async def noop_schedule(*args: object, **kwargs: object) -> None:
        return None

    runner._schedule_poll = noop_schedule  # type: ignore[method-assign]
    monkeypatch.setattr(runner_module, "get_session_factory", lambda: lambda: _FakeSession())
    monkeypatch.setattr(
        runner_module, "get_pipeline", lambda kind: SimpleNamespace(store=lambda s: _Store())
    )
    monkeypatch.setattr(runner_module, "_provider_for", lambda pipeline, model: _Provider())
    asyncio.run(
        runner.handle_poll(
            Job(
                name="generation.poll",
                payload={"kind": "video", "record_id": "a" * 32, "polls": 3},
            )
        )
    )
    assert extended == [], "本地时钟只过了 5 分钟，但数据库时钟已超硬上限，不应再顺延"


# --------------------------------------------------------------------------- #
# P3-8：备份清单的 file 字段不能拼接路径穿越；坏清单报 BackupError
# --------------------------------------------------------------------------- #
def test_backup_manifest_rejects_path_traversal_and_bad_shape(tmp_path) -> None:
    import json

    from db.backup import MANIFEST_NAME, BackupError, read_manifest

    def _write(payload: object) -> None:
        (tmp_path / MANIFEST_NAME).write_text(json.dumps(payload), encoding="utf-8")

    base = {"created_at": "x", "app_env": "test", "dialect": "sqlite", "tables": {}}

    _write({**base, "file": "../outside.sqlite3"})
    with pytest.raises(BackupError):
        read_manifest(tmp_path)

    _write({**base, "file": "C:\\Windows\\temp\\x.sqlite3"})
    with pytest.raises(BackupError):
        read_manifest(tmp_path)

    _write(["not", "a", "dict"])
    with pytest.raises(BackupError):
        read_manifest(tmp_path)

    _write({**base, "tables": {"a": "not-int"}})
    with pytest.raises(BackupError):
        read_manifest(tmp_path)


# --------------------------------------------------------------------------- #
# P3-9：FEATURE_FLAGS JSON 里的字符串 "false" 不能被 bool() 变成 True
# --------------------------------------------------------------------------- #
def test_feature_flags_string_false_is_false() -> None:
    from core.config import Settings

    flags = Settings(feature_flags='{"new_upload": "false", "zero": "0", "on": "true", "b": true}')
    assert flags.feature_flags == {
        "new_upload": False,
        "zero": False,
        "on": True,
        "b": True,
    }


# --------------------------------------------------------------------------- #
# P3-10：compile_spec 也要执行必填/可选槽位引用守卫
# --------------------------------------------------------------------------- #
def test_compile_spec_enforces_required_slot_ref_guard() -> None:
    from core.exceptions import BadRequest
    from core.template_spec import InputSlot, TemplateSpec, compile_spec

    spec = TemplateSpec(
        key="demo",
        name="演示",
        model="image/x",
        prompt="一个模特",
        slots=(
            InputSlot(
                key="hero",
                type="image",
                binding="user",
                ref_mode="mixed",
                min_count=1,
                max_count=1,
                label="正面图",
                position=0,
            ),
        ),
    )
    with pytest.raises(BadRequest) as exc:
        compile_spec(spec, {})
    assert "没有引用它" in str(exc.value)


def test_compile_spec_tolerates_legacy_optional_anchor_shape() -> None:
    """已发布但未跑迁移的老模板（恰好一处引用 + empty_text，flag=False）执行期仍可编译。"""
    from core.template_spec import InputSlot, TemplateSpec, compile_spec

    spec = TemplateSpec(
        key="legacy",
        name="旧模板",
        model="image/x",
        prompt="{{slot:hero}}",
        slots=(
            InputSlot(
                key="hero",
                type="image",
                binding="user",
                ref_mode="mixed",
                min_count=0,
                max_count=1,
                label="人物",
                position=0,
                empty_text="一个模特",
                empty_text_from_anchor=False,
            ),
        ),
    )
    out = compile_spec(spec, {}, compat_legacy=True)
    assert out.prompt == "一个模特"


def test_compile_spec_legacy_mode_tolerates_required_ref_only_in_text() -> None:
    """2026-11-27 前发布的版本：必填槽位只在文案里被引用，执行期仍可编译。"""
    from core.template_spec import (
        FilledAsset,
        FilledSlot,
        InputSlot,
        TemplateSpec,
        compile_spec,
    )

    detail = FilledAsset("i-detail", "image")
    hero = FilledAsset("i-hero", "image")
    spec = TemplateSpec(
        key="legacy-req",
        name="旧必填",
        model="image/x",
        prompt="{{slot:hero}}",
        slots=(
            InputSlot(
                key="detail",
                type="image",
                binding="user",
                ref_mode="mixed",
                min_count=1,
                max_count=1,
                label="细节",
                position=1,
            ),
            InputSlot(
                key="hero",
                type="image",
                binding="user",
                ref_mode="mixed",
                min_count=0,
                max_count=1,
                label="人物",
                position=2,
                filled_text="参考 {{slot:detail}}",
            ),
        ),
    )
    fills = {
        "detail": FilledSlot(slot_key="detail", assets=(detail,)),
        "hero": FilledSlot(slot_key="hero", assets=(hero,)),
    }
    out = compile_spec(spec, fills, compat_legacy=True)
    assert "参考" in out.prompt


# --------------------------------------------------------------------------- #
# P3-11：param_schema float 不接受 NaN / Infinity（不能绕过 min/max）
# --------------------------------------------------------------------------- #
def test_param_schema_float_rejects_nan_and_inf() -> None:
    from core.exceptions import BadRequest
    from core.param_schema import resolve_params

    schema = {"temperature": {"type": "float", "min": 0, "max": 1}}
    for bad in ("nan", float("nan"), "inf", "Infinity", float("inf")):
        with pytest.raises(BadRequest):
            resolve_params("m", schema, {"temperature": bad})
    assert resolve_params("m", schema, {"temperature": "0.5"}) == {"temperature": 0.5}


# --------------------------------------------------------------------------- #
# P3-12：畸形（非 ASCII）静态令牌返回 False，不能抛 TypeError 变 500
# --------------------------------------------------------------------------- #
def test_static_token_non_ascii_signature_returns_false() -> None:
    from infra.storage.static_token import verify_static_token

    expires = int(datetime.now(tz=UTC).timestamp()) + 60
    assert verify_static_token("previews/x.jpg", f"{expires}.中文") is False


# --------------------------------------------------------------------------- #
# P3-13：create_preview 图片分支要吞掉 Pillow 解压炸弹异常（返回 False）
# --------------------------------------------------------------------------- #
def test_create_preview_catches_decompression_bomb(tmp_path, monkeypatch) -> None:
    from PIL import Image

    from infra.media_probe import create_preview

    source = tmp_path / "src.png"
    destination = tmp_path / "dst.jpg"
    Image.new("RGB", (20, 20)).save(source)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)  # 400 像素触发 DecompressionBombError
    assert create_preview(source, destination, "image") is False


# --------------------------------------------------------------------------- #
# P3-14：归档缓存 _evict 不删正在消费的文件；缓存命中刷新 mtime
# --------------------------------------------------------------------------- #
def test_s3_archive_cache_evict_skips_active_and_hit_refreshes_mtime(
    tmp_path, monkeypatch
) -> None:
    import hashlib
    import os
    from types import SimpleNamespace

    import infra.archive.s3 as s3_mod

    storage = s3_mod.S3ArchiveStorage.__new__(s3_mod.S3ArchiveStorage)
    storage.settings = SimpleNamespace(archive_cache_dir=str(tmp_path))
    storage._prefix = ""
    storage._bucket = "bucket"
    location = "catalog/blob.bin"
    target = tmp_path / (hashlib.sha1(location.encode()).hexdigest() + ".bin")
    target.write_bytes(b"active-data")
    old = datetime.now(tz=UTC).timestamp() - 10_000
    os.utime(target, (old, old))
    other = tmp_path / "other.bin"
    other.write_bytes(b"x" * 50)
    os.utime(other, (old + 500, old + 500))
    monkeypatch.setattr(s3_mod, "CACHE_LIMIT_BYTES", 10)

    with storage.materialize(location):
        storage._evict()
        assert target.exists(), "正在被消费的缓存文件被 _evict 删掉了"
        assert target.stat().st_mtime > old + 1000, "缓存命中没有刷新 mtime"


# --------------------------------------------------------------------------- #
# P3-15：内存队列续接不丢下一跳、不覆盖已有续接
# --------------------------------------------------------------------------- #
def test_memory_queue_continuation_after_parent_acked_is_not_lost() -> None:
    from infra.queue.base import Job, job_execution
    from infra.queue.memory import MemoryJobQueue

    async def scenario() -> tuple[str, str | None]:
        queue = MemoryJobQueue()
        parent = Job(name="poll", payload={"n": 1}, idempotency_key="poll:x", max_attempts=1)
        await queue.enqueue(parent)
        taken = await queue.dequeue(timeout=1)
        assert taken is not None
        await queue.ack(taken)
        with job_execution(taken):
            next_id = await queue.enqueue(
                Job(name="poll", payload={"n": 2}, idempotency_key="poll:x", max_attempts=1)
            )
        nxt = await queue.dequeue(timeout=1)
        return next_id, (nxt.id if nxt is not None else None)

    next_id, dequeued_id = asyncio.run(scenario())
    assert dequeued_id == next_id, "父任务 ack 之后排的下一跳被静默丢掉了"


def test_memory_queue_second_continuation_does_not_overwrite_first() -> None:
    from infra.queue.base import Job, job_execution
    from infra.queue.memory import MemoryJobQueue

    async def scenario() -> dict[str, object] | None:
        queue = MemoryJobQueue()
        parent = Job(name="poll", payload={"n": 1}, idempotency_key="poll:y", max_attempts=1)
        await queue.enqueue(parent)
        taken = await queue.dequeue(timeout=1)
        assert taken is not None
        with job_execution(taken):
            await queue.enqueue(
                Job(name="poll", payload={"n": "first"}, idempotency_key="poll:y", max_attempts=1)
            )
            await queue.enqueue(
                Job(name="poll", payload={"n": "second"}, idempotency_key="poll:y", max_attempts=1)
            )
        await queue.ack(taken)
        nxt = await queue.dequeue(timeout=1)
        return nxt.payload if nxt is not None else None

    payload = asyncio.run(scenario())
    assert payload == {"n": "first"}, "第二条续接覆盖了已 staging 的第一条"


# --------------------------------------------------------------------------- #
# P3-16：OSS 表单直传的 upload_host 要过公网地址校验（不能 POST 到内网）
# --------------------------------------------------------------------------- #
def test_oss_upload_refuses_private_upload_host() -> None:
    import httpx

    from infra.oss_channel import OssUploadTarget, upload_media_bytes

    target = OssUploadTarget(
        upload_host="https://127.0.0.1:9443/upload",
        fields={"OSSAccessKeyId": "id", "Signature": "sig", "policy": "p"},
        key_prefix="tmp/test",
    )
    transport = httpx.MockTransport(lambda request: httpx.Response(200))

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=transport) as client:
            await upload_media_bytes(
                b"x",
                kind="image",
                filename="1.png",
                target=target,
                timeout_sec=5.0,
                client=client,
            )

    with pytest.raises(ValueError):
        asyncio.run(scenario())


# --------------------------------------------------------------------------- #
# P3-1：访问日志不能原样记录路径中的一次性登录验证码 token
# --------------------------------------------------------------------------- #
def test_access_log_redacts_login_code_token(client, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    token = "super-secret-login-code-123"
    caplog.set_level(logging.INFO, logger="app.access")
    client.get(f"/api/v1/model-driver/libtv/login/code/{token}")
    messages = [record.getMessage() for record in caplog.records if record.name == "app.access"]
    joined = "\n".join(messages)
    assert token not in joined, f"访问日志泄漏了一次性登录验证码：{joined}"
    assert "{token}" in joined or "unmatched" in joined


# --------------------------------------------------------------------------- #
# P2-12：{{Text N}} 超大数字必须是 400 / 容错，而不是 500
# --------------------------------------------------------------------------- #
_HUGE_TEXT_TOKEN = "{{Text " + "9" * 4301 + "}}"


def test_text_ref_validate_rejects_oversized_number_as_bad_request() -> None:
    from core.exceptions import BadRequest
    from core.library_text import validate_text_refs

    with pytest.raises(BadRequest):
        validate_text_refs(_HUGE_TEXT_TOKEN, [])


def test_text_ref_inject_reads_oversized_number_tolerantly() -> None:
    from core.library_text import inject_masked_text_refs, inject_text_refs

    assert inject_text_refs(_HUGE_TEXT_TOKEN, [{"content": "x"}]) == _HUGE_TEXT_TOKEN
    masked = "__YUFAN_TEXT_" + "9" * 4301 + "__"
    assert inject_masked_text_refs(masked, [{"content": "x"}]) == masked


# --------------------------------------------------------------------------- #
# P2-13：app doctor 任一步依赖故障都要报告而不是整份崩掉
# --------------------------------------------------------------------------- #
def test_doctor_survives_a_crashing_check_and_keeps_going(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import api.diagnostics as diagnostics

    async def boom(report: object) -> None:
        raise RuntimeError("cache binding broken")

    monkeypatch.setattr(diagnostics, "_check_cache_channel", boom)
    report = asyncio.run(diagnostics.run_doctor(sample=0))
    names = {check.name: check for check in report.checks}
    assert any(
        check.level == "FAIL" and "cache binding broken" in check.message
        for check in report.checks
    ), "崩溃的检查必须落一条 FAIL"
    assert "runtime.queue" in names, "前一项检查崩溃不能跳过后续检查"


def test_doctor_archive_cas_probe_remove_failure_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import api.diagnostics as diagnostics

    class _DeniedStorage:
        def list_keys(self, *args: object, **kwargs: object) -> list[str]:
            return []

        def remove(self, key: str) -> None:
            raise RuntimeError("access denied")

        def create(self, key: str, value: object) -> bool:
            return True

        def download_url(self, key: str) -> None:
            return None

    monkeypatch.setattr(diagnostics, "get_archive_storage", lambda: _DeniedStorage())
    report = diagnostics.DoctorReport()
    diagnostics._check_archive_storage(report)  # 不能抛异常
    levels = {check.name: check.level for check in report.checks}
    assert levels.get("archive.cas") == "FAIL"
