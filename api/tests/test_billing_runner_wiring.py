"""runner 接线：提交/轮询带样本就落事件；终态调用 fetch_settled_billing。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from core.ports.billing import BillingSample, TaskCost, register_billing, reset_billing
from generation.spec import GenerationRecord
from infra.ai.base import GenerationProgress, GenerationState
from infra.queue.base import Job
from infra.queue.memory import MemoryJobQueue


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def record_sample(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)

    async def task_costs(self, *, source: str, task_ids: Any) -> dict[str, TaskCost]:
        return {}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> Any:
        return None

    async def pending_settlements(self, **_: Any) -> tuple[Any, ...]:
        return ()

    async def recent_settled(self, **_: Any) -> tuple[Any, ...]:
        return ()


@pytest.fixture()
def recorder() -> _Recorder:
    reset_billing()
    impl = _Recorder()
    register_billing(impl)
    yield impl
    reset_billing()


@pytest.fixture()
def no_billing_port() -> Iterator[None]:
    """端口清空的场景：正文里断言「没接计费就什么也不做」，结束后放回真实实现。

    `reset_billing()` 只是这些用例的前提，不是被测的东西 —— 不恢复的话，整场会话
    余下用例的 `billing()` 都是 `None`（实现是 import 期注册的，见 `billing_support`）。
    """
    from billing_support import restore_billing_port

    reset_billing()
    try:
        yield
    finally:
        restore_billing_port()


def _record() -> GenerationRecord:
    return GenerationRecord(
        id="t1",
        kind="video",
        model="libtv-x",
        prompt="",
        status="running",
        owner_id="u1",
        template_key="6036",
        template_version="2",
        template_name="6036 黑",
        params={"billingMode": "credits"},
        external_id="ext-1",
    )


def test_poll_sample_is_recorded(recorder: _Recorder) -> None:
    from generation.runner import GenerationRunner

    runner = GenerationRunner.__new__(GenerationRunner)
    sample = BillingSample("credits", Decimal("8"), "credit", "settled", "ext-1")
    asyncio.run(
        runner._record_billing(
            kind="video",
            record=_record(),
            provider_name="libtv",
            sample=sample,
            task_state="succeeded",
        )
    )
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["source"] == "video"
    assert call["task_id"] == "t1"
    assert call["template_key"] == "6036"
    assert call["billing_mode"] == "credits"
    assert call["task_state"] == "succeeded"


def test_settle_billing_calls_driver(recorder: _Recorder) -> None:
    from generation.runner import GenerationRunner

    class _Driver:
        name = "libtv"

        async def fetch_settled_billing(self, *, task_id: str, external_ref: str) -> BillingSample:
            return BillingSample("credits", Decimal("9"), "credit", "settled", external_ref)

    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._settle_billing(
            kind="video", record=_record(), provider=_Driver(), task_state="succeeded"
        )
    )
    assert recorder.calls[0]["sample"].value == Decimal("9")


def test_port_failure_never_raises(recorder: _Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    from generation import runner as runner_module

    async def _boom(**_: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(recorder, "record_sample", _boom)
    runner = runner_module.GenerationRunner.__new__(runner_module.GenerationRunner)
    asyncio.run(
        runner._record_billing(
            kind="video",
            record=_record(),
            provider_name="libtv",
            sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
            task_state="succeeded",
        )
    )

    # 端口写失败不能反噬任务，也不能留下一条半截的记录
    assert recorder.calls == [], "写失败时不能有半条记录落库"


# --------------------------------------------------------------------------- #
# 控制器裁定：端口未注册、来源口径、快照截断、终态补拉的门槛
# --------------------------------------------------------------------------- #
def test_unregistered_port_skips_silently(no_billing_port: None) -> None:
    """没接计费端口 = 「没有计费数据」，不是错误。"""
    from core.ports.billing import billing
    from generation.runner import GenerationRunner

    # 先断言前提：端口确实是空的，否则下面「什么也没发生」的结论毫无意义。
    assert billing() is None
    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._record_billing(
            kind="video",
            record=_record(),
            provider_name="libtv",
            sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
            task_state="succeeded",
        )
    )


def test_settle_billing_without_port_skips_upstream_call(no_billing_port: None) -> None:
    """没接计费端口时连上游都不问：拉回来也没人收，纯粹白花一次调用配额。"""
    from core.ports.billing import billing
    from generation.runner import GenerationRunner

    class _Driver:
        name = "libtv"

        def __init__(self) -> None:
            self.calls: list[str] = []

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample:
            self.calls.append(external_ref)
            return BillingSample("credits", Decimal("9"), "credit", "settled", external_ref)

    assert billing() is None
    driver = _Driver()
    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._settle_billing(
            kind="video", record=_record(), provider=driver, task_state="succeeded"
        )
    )
    assert driver.calls == []


def test_source_is_driver_for_non_media_kinds(recorder: _Recorder) -> None:
    """`source` 只认 video/image，其它链路落到 `driver`。"""
    from generation.runner import GenerationRunner

    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._record_billing(
            kind="replacement",
            record=_record(),
            provider_name="libtv",
            sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
            task_state="succeeded",
        )
    )
    assert recorder.calls[0]["source"] == "driver"


def test_long_template_snapshot_is_truncated_not_dropped(
    recorder: _Recorder,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """事件表快照列比业务表窄（key 64 / version 32 / name 200）。

    原样透传会让整条事件在 PostgreSQL 上被拒收 —— 一笔已发生的花费静默消失。
    必须按事件列宽截断并留痕。
    """
    import generation.runner as runner_module
    from generation.runner import GenerationRunner

    # 警告是「每 (字段, 任务) 一次」的：清空去重表，断言不依赖用例执行顺序。
    monkeypatch.setattr(runner_module, "_CLIP_WARNED", set())
    record = _record()
    record.template_key = "k" * 80
    record.template_version = "v" * 40
    record.template_name = "n" * 260
    runner = GenerationRunner.__new__(GenerationRunner)
    with caplog.at_level(logging.WARNING, logger="generation.runner"):
        asyncio.run(
            runner._record_billing(
                kind="video",
                record=record,
                provider_name="libtv",
                sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
                task_state="succeeded",
            )
        )
    assert len(recorder.calls) == 1, "超长快照不能把整条事件丢掉"
    call = recorder.calls[0]
    assert call["template_key"] == "k" * 64
    assert call["template_version"] == "v" * 32
    assert call["template_name"] == "n" * 200
    assert any("截断" in item.getMessage() for item in caplog.records)


def test_long_labels_are_truncated_not_dropped(
    recorder: _Recorder,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`model` / `provider` / `billing_mode` 三列同样会被撑破，必须裁而不是丢事件。

    事件表宽度是 64 / 32 / 16（`db.billing_events.GenerationChargeEvent`）：
    原样透传一个超长标签，PostgreSQL 会拒收**整条**事件 —— 症状只是「计费写入
    失败」一行日志，那笔花费静默消失。`task_id` 不在裁剪名单里（身份字段）。
    """
    import generation.runner as runner_module
    from generation.runner import GenerationRunner

    monkeypatch.setattr(runner_module, "_CLIP_WARNED", set())
    record = _record()
    record.model = "m" * 100
    record.params = {"billingMode": "b" * 20}
    runner = GenerationRunner.__new__(GenerationRunner)
    with caplog.at_level(logging.WARNING, logger="generation.runner"):
        asyncio.run(
            runner._record_billing(
                kind="video",
                record=record,
                provider_name="p" * 40,
                sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
                task_state="succeeded",
            )
        )
    assert len(recorder.calls) == 1, "超长标签不能把整条事件丢掉"
    call = recorder.calls[0]
    assert call["model"] == "m" * 64
    assert call["provider"] == "p" * 32
    assert call["billing_mode"] == "b" * 16
    assert call["task_id"] == "t1", "身份字段不裁剪"
    messages = [item.getMessage() for item in caplog.records]
    for column in ("model", "provider", "billing_mode"):
        assert any(f"column={column}" in message for message in messages), column


def test_clipping_warns_once_per_field_and_task(
    recorder: _Recorder,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """截断警告按 (字段, 任务) 去重：轮询每一跳都落事件，否则同一件事刷满日志。

    「永久超长」的标签不会自愈，每跳每字段吼一次会把真正的新问题埋掉。
    但去重不能跨任务：换一条记录还是该留一条可寻的警告。
    """
    import generation.runner as runner_module
    from generation.runner import GenerationRunner

    monkeypatch.setattr(runner_module, "_CLIP_WARNED", set())
    runner = GenerationRunner.__new__(GenerationRunner)

    def _charge(task_id: str) -> None:
        record = _record()
        record.id = task_id
        record.template_key = "k" * 80
        asyncio.run(
            runner._record_billing(
                kind="video",
                record=record,
                provider_name="libtv",
                sample=BillingSample("credits", Decimal("1"), "credit", "settled", "ext-1"),
                task_state="succeeded",
            )
        )

    with caplog.at_level(logging.WARNING, logger="generation.runner"):
        for _ in range(3):
            _charge("t-once")
        _charge("t-other")

    # 截断照旧，四次都落了事件，值也都是裁过的
    assert len(recorder.calls) == 4
    assert {call["template_key"] for call in recorder.calls} == {"k" * 64}
    clipped = [
        message
        for message in (item.getMessage() for item in caplog.records)
        if "column=template_key" in message
    ]
    assert len(clipped) == 2, f"同一任务只警告一次、换任务再警告一次，实际 {len(clipped)} 次"


def test_settle_billing_skips_driver_without_capability(recorder: _Recorder) -> None:
    from generation.runner import GenerationRunner

    class _Driver:
        name = "echo"

    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._settle_billing(
            kind="video", record=_record(), provider=_Driver(), task_state="succeeded"
        )
    )
    assert recorder.calls == []


def test_settle_billing_swallows_driver_failure(recorder: _Recorder) -> None:
    """补拉失败只留日志：任务结果已经落了，计费失败不能反噬。"""
    from generation.runner import GenerationRunner

    class _Driver:
        name = "libtv"

        async def fetch_settled_billing(self, *, task_id: str, external_ref: str) -> BillingSample:
            raise RuntimeError("upstream 500")

    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._settle_billing(
            kind="video", record=_record(), provider=_Driver(), task_state="succeeded"
        )
    )
    assert recorder.calls == []


def test_settle_billing_without_sample_records_nothing(recorder: _Recorder) -> None:
    """驱动明确回 `None`（没有结算值）时不写事件。"""
    from generation.runner import GenerationRunner

    class _Driver:
        name = "libtv"

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample | None:
            return None

    runner = GenerationRunner.__new__(GenerationRunner)
    asyncio.run(
        runner._settle_billing(
            kind="video", record=_record(), provider=_Driver(), task_state="succeeded"
        )
    )
    assert recorder.calls == []


def test_task_state_matches_succeeded_enum() -> None:
    """模板预估只认 `succeeded`；口径与 `infra.billing.read` 的常量必须一致。"""
    from infra.billing.read import _SUCCEEDED

    assert GenerationState.SUCCEEDED.value == _SUCCEEDED


# --------------------------------------------------------------------------- #
# 接线本身：只测两个 helper 的话，调用点被删掉也不会红
# --------------------------------------------------------------------------- #
def test_handle_poll_wires_poll_sample_and_terminal_settle(
    recorder: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """轮询这一跳真的会落事件，并在终态补拉一次、共两条事件。"""
    import generation.runner as runner_module
    from generation.runner import GenerationRunner

    class _Provider:
        name = "libtv"

        async def poll(self, external_id: str, model: str | None = None) -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.SUCCEEDED,
                progress=100,
                output_url="https://example.com/a.png",
                billing=BillingSample(
                    "credits", Decimal("8"), "credit", "estimate", external_id
                ),
            )

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample:
            return BillingSample("credits", Decimal("9"), "credit", "settled", external_ref)

    class _Store:
        async def load(self, record_id: str) -> GenerationRecord:
            record = _record()
            record.id = record_id
            return record

        async def mark_succeeded(self, record_id: str, **_: Any) -> bool:
            return True

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            return True

        async def mark_failed(self, record_id: str, error: str) -> bool:  # pragma: no cover
            return True

    class _Pipeline:
        def store(self, session: object) -> _Store:
            return _Store()

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return _Provider()

    async def _no_event(session: object, name: str, **_: object) -> str:
        return "evt"

    # 用 monkeypatch 替换取流水线 / 取路由 / 写 outbox：不起一个真供应商，
    # 也避免把一条假流水线注册进全局表污染后续用例。
    monkeypatch.setattr(runner_module, "get_pipeline", lambda kind: _Pipeline())
    monkeypatch.setattr(runner_module, "get_model_router", _Router)
    monkeypatch.setattr(runner_module, "record_event", _no_event)

    job = Job(
        name=runner_module.JOB_POLL,
        payload={"kind": "video", "record_id": "r1", "polls": 1},
        max_attempts=1,
    )
    asyncio.run(GenerationRunner(MemoryJobQueue()).handle_poll(job))

    assert len(recorder.calls) == 2, "轮询样本一条 + 终态补拉一条"
    polled, settled = recorder.calls
    assert polled["source"] == "video"
    assert polled["task_id"] == "r1"
    assert polled["task_state"] == "succeeded"
    assert polled["sample"] == BillingSample(
        "credits", Decimal("8"), "credit", "estimate", "ext-1"
    )
    assert settled["sample"].stage == "settled"
    assert settled["sample"].value == Decimal("9")


def test_handle_poll_failed_branch_settles_billing(
    recorder: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FAILED 终态同样补拉一次结算值（失败也可能已经扣了钱）。

    这条分支与 SUCCEEDED 各自独立：只测成功路径的话，把 FAILED 分支那次调用
    删掉整个套件仍然全绿。
    """
    import generation.runner as runner_module
    from generation.runner import GenerationRunner

    class _Provider:
        name = "libtv"

        def __init__(self) -> None:
            self.settled_refs: list[str] = []

        async def poll(self, external_id: str, model: str | None = None) -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.FAILED,
                progress=40,
                error="upstream rejected",
                billing=BillingSample(
                    "credits", Decimal("4"), "credit", "estimate", external_id
                ),
            )

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample:
            self.settled_refs.append(external_ref)
            return BillingSample("credits", Decimal("5"), "credit", "settled", external_ref)

    class _Store:
        def __init__(self) -> None:
            self.failed: dict[str, Any] = {}

        async def load(self, record_id: str) -> GenerationRecord:
            record = _record()
            record.id = record_id
            return record

        async def mark_failed(self, record_id: str, error: str) -> bool:
            self.failed = {"id": record_id, "error": error}
            return True

    store = _Store()
    provider = _Provider()

    class _Pipeline:
        def store(self, session: object) -> _Store:
            return store

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return provider

    async def _no_event(session: object, name: str, **_: object) -> str:
        return "evt"

    monkeypatch.setattr(runner_module, "get_pipeline", lambda kind: _Pipeline())
    monkeypatch.setattr(runner_module, "get_model_router", _Router)
    monkeypatch.setattr(runner_module, "record_event", _no_event)

    job = Job(
        name=runner_module.JOB_POLL,
        payload={"kind": "video", "record_id": "r9", "polls": 1},
        max_attempts=1,
    )
    asyncio.run(GenerationRunner(MemoryJobQueue()).handle_poll(job))

    assert provider.settled_refs == ["ext-1"], "FAILED 终态必须补拉一次结算值"
    assert len(recorder.calls) == 2, "轮询样本一条 + 终态补拉一条"
    polled, settled = recorder.calls
    assert polled["task_id"] == "r9"
    assert polled["task_state"] == "failed"
    assert polled["sample"].stage == "estimate"
    assert settled["sample"].stage == "settled"
    assert settled["sample"].value == Decimal("5")
    assert store.failed == {"id": "r9", "error": "upstream rejected"}, (
        "终态仍然正常落库（补拉没有改变任务结局）"
    )


def test_handle_submit_sync_terminal_settles_billing(
    recorder: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同步供应商在 submit 里就拿到终态：这条路径也必须补拉一次结算值。

    它之后一次轮询都不会走，所以「终态补拉」只挂在 `handle_poll` 上时，
    声明了 `SettledBillingCapable` 的同步驱动永远只有预估、没有实扣。
    """
    import generation.runner as runner_module
    from generation.runner import GenerationRunner

    class _Provider:
        name = "libtv"

        def __init__(self) -> None:
            self.settled_refs: list[str] = []

        async def submit(self, request: object) -> GenerationProgress:
            return GenerationProgress(
                external_id="ext-1",
                state=GenerationState.SUCCEEDED,
                progress=100,
                output_url="https://example.com/a.png",
                billing=BillingSample(
                    "credits", Decimal("8"), "credit", "estimate", "ext-1"
                ),
            )

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample:
            self.settled_refs.append(external_ref)
            return BillingSample("credits", Decimal("9"), "credit", "settled", external_ref)

    class _Store:
        """内存版 store：只实现提交 + 成功结算这一条路径用到的方法。"""

        def __init__(self) -> None:
            self.record = _record()
            # 没有 external_id 才会真的走提交（有则 `handle_submit` 直接跳过）
            self.record.external_id = None
            self.submitted: tuple[str, str] | None = None
            self.succeeded: dict[str, Any] = {}

        async def load(self, record_id: str) -> GenerationRecord:
            self.record.id = record_id
            return self.record

        async def mark_submitting(self, record_id: str) -> bool:
            return True

        async def mark_submitted(self, record_id: str, external_id: str) -> bool:
            # 真实 store 只发一条 UPDATE，**不会**回写内存里的记录
            # （`generation.store.GenerationStore.mark_submitted`）。假 store 若顺手
            # 改了 `self.record.external_id`，就会把「runner 有没有自己刷新记录」
            # 这件事掩盖过去：补拉拿到空串当 external_ref 也照样绿。
            self.submitted = (record_id, external_id)
            return True

        async def mark_succeeded(self, record_id: str, **kwargs: Any) -> bool:
            self.succeeded = kwargs
            return True

        async def mark_failed(self, record_id: str, error: str) -> bool:  # pragma: no cover
            return True

    store = _Store()
    provider = _Provider()

    class _Pipeline:
        def store(self, session: object) -> _Store:
            return store

        async def build_request(self, record: GenerationRecord) -> object:
            return object()

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return provider

    class _Session:
        async def commit(self) -> None:
            return None

        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *exc: object) -> bool:
            return False

    class _Bus:
        async def publish(self, name: str, **_: object) -> None:
            return None

    async def _no_event(session: object, name: str, **_: object) -> str:
        return "evt"

    async def _active(owner_id: str) -> bool:
        return True

    async def _urls(urls: object) -> tuple[str, str]:
        return "https://cdn.example.com/a.png", ""

    # 只替换边界：流水线 / 路由 / 会话 / outbox / 事件总线 / 账号状态，
    # 不起真实 DB，也不把假流水线注册进全局表污染后续用例。
    monkeypatch.setattr(runner_module, "get_pipeline", lambda kind: _Pipeline())
    monkeypatch.setattr(runner_module, "get_session_factory", lambda: _Session)
    monkeypatch.setattr(runner_module, "get_model_router", _Router)
    monkeypatch.setattr(runner_module, "record_event", _no_event)
    monkeypatch.setattr(runner_module, "account_is_active", _active)
    monkeypatch.setattr(runner_module, "artifact_urls", _urls)
    monkeypatch.setattr(runner_module, "get_event_bus", lambda: _Bus())

    job = Job(
        name=runner_module.JOB_SUBMIT,
        payload={"kind": "video", "record_id": "r1"},
        max_attempts=1,
    )
    asyncio.run(GenerationRunner(MemoryJobQueue()).handle_submit(job))

    assert len(recorder.calls) == 2, "提交响应一条 + 终态补拉一条"
    submitted, settled = recorder.calls
    assert submitted["task_id"] == "r1"
    assert submitted["task_state"] == "succeeded"
    assert submitted["sample"] == BillingSample(
        "credits", Decimal("8"), "credit", "estimate", "ext-1"
    )
    assert settled["sample"].stage == "settled"
    assert settled["sample"].value == Decimal("9")
    assert store.submitted == ("r1", "ext-1")
    # 补拉用的是提交后落库的供应商任务号，不是空串。假 store 不回写记录：
    # 这个断言只能靠 runner 自己把 `resolved_id` 刷进 `record.external_id` 才成立。
    assert provider.settled_refs == ["ext-1"]
    assert store.succeeded, "终态仍然正常落库（补拉没有改变任务结局）"
