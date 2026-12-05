"""取消终态：轮询看到上游 CANCELED 时落 cancelled，而不是 failed。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from generation.runner import JOB_POLL, GenerationRunner
from generation.store import CancelSettleable
from infra.ai.base import Capability, GenerationProgress, GenerationState
from infra.queue.base import Job
from infra.queue.memory import MemoryJobQueue


@pytest.fixture(autouse=True)
def _needs_db(client: TestClient) -> None:
    """触发建表；轮询收尾会写 outbox。"""


def test_generation_state_cancelled_is_terminal() -> None:
    assert GenerationState.CANCELLED.terminal is True


def test_poll_cancelled_settles_via_mark_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    import generation.runner as runner_module
    from generation.pipeline import register_pipeline
    from generation.spec import GenerationRecord

    marked: list[tuple[str, str]] = []

    class _Store:
        async def load(self, record_id: str) -> GenerationRecord:
            return GenerationRecord(
                id=record_id,
                kind="test-cancel-settle",
                model="seedance-2.5",
                prompt="p",
                status="running",
                owner_id="u_001",
                external_id="ext-1",
            )

        async def mark_progress(self, record_id: str, progress: int) -> bool:
            return False

        async def mark_succeeded(self, record_id: str, **kwargs: Any) -> bool:
            return False

        async def mark_failed(self, record_id: str, error: str) -> bool:
            return False

        async def mark_cancelled(self, record_id: str, reason: str = "") -> bool:
            marked.append((record_id, reason))
            return True

    class _Provider:
        async def poll(
            self, external_id: str, model: str | None = None
        ) -> GenerationProgress:
            return GenerationProgress(
                external_id=external_id,
                state=GenerationState.CANCELLED,
                error="上游已取消",
            )

    class _Pipeline:
        kind = "test-cancel-settle"
        capability = Capability.VIDEO
        fail_on_model_gone = True

        def store(self, session: Any) -> _Store:
            return _Store()

        async def build_request(self, record: Any) -> Any:  # pragma: no cover
            return None

    class _Router:
        def provider_for(self, model: str, *, allow_fallback: bool = True) -> _Provider:
            return _Provider()

    register_pipeline(_Pipeline)
    monkeypatch.setattr(runner_module, "get_model_router", _Router)

    async def scenario() -> None:
        await GenerationRunner(MemoryJobQueue()).handle_poll(
            Job(
                name=JOB_POLL,
                payload={"kind": "test-cancel-settle", "record_id": "r1", "polls": 1},
                max_attempts=1,
            )
        )

    asyncio.run(scenario())

    assert isinstance(_Store(), CancelSettleable)
    assert marked and marked[0][0] == "r1"
    assert "取消" in marked[0][1]
