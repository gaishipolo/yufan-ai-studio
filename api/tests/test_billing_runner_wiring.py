"""runner 接线：提交/轮询带样本就落事件；终态调用 fetch_settled_billing。"""

from __future__ import annotations

import asyncio
import logging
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


# --------------------------------------------------------------------------- #
# 控制器裁定：端口未注册、来源口径、快照截断、终态补拉的门槛
# --------------------------------------------------------------------------- #
def test_unregistered_port_skips_silently() -> None:
    """没接计费端口 = 「没有计费数据」，不是错误。"""
    from generation.runner import GenerationRunner

    reset_billing()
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
    recorder: _Recorder, caplog: pytest.LogCaptureFixture
) -> None:
    """事件表快照列比业务表窄（key 64 / version 32 / name 200）。

    原样透传会让整条事件在 PostgreSQL 上被拒收 —— 一笔已发生的花费静默消失。
    必须按事件列宽截断并留痕。
    """
    from generation.runner import GenerationRunner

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