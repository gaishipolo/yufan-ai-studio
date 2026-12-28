"""批次条目领取必须是原子的（2026-12-27 审查 P2-7）。

旧 `claim` 是「SELECT pending 候选 → 改 ORM 对象 → commit」：两个并发请求会读到
同一条目，后写者覆盖前者的 lease，两边都以为自己领到了同一条视频。
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from db.session import get_session_factory


async def _seed_batch() -> tuple[str, str]:
    from modules.teardown.models import TeardownBatch, TeardownBatchItem

    batch_id = f"cb_{uuid.uuid4().hex[:24]}"
    item_id = f"ci_{uuid.uuid4().hex[:24]}"
    async with get_session_factory()() as session:
        session.add(TeardownBatch(id=batch_id, name="并发领取", status="running"))
        session.add(
            TeardownBatchItem(
                id=item_id,
                batch_id=batch_id,
                video_id="video-1",
                title="视频一",
                state="pending",
                item_id="",
                after=0.0,
                record={},
            )
        )
        await session.commit()
    return batch_id, item_id


async def _cleanup(batch_id: str) -> None:
    from sqlalchemy import delete

    from modules.teardown.models import TeardownBatch, TeardownBatchEvent, TeardownBatchItem

    async with get_session_factory()() as session:
        await session.execute(
            delete(TeardownBatchEvent).where(TeardownBatchEvent.batch_id == batch_id)
        )
        await session.execute(
            delete(TeardownBatchItem).where(TeardownBatchItem.batch_id == batch_id)
        )
        await session.execute(delete(TeardownBatch).where(TeardownBatch.id == batch_id))
        await session.commit()


class _RaceSession:
    """A 的会话代理：候选 SELECT 刚返回时，让 B 用另一个会话抢先 claim 同一条。"""

    def __init__(self, inner: Any, on_candidate: Any) -> None:
        self._inner = inner
        self._on_candidate = on_candidate
        self._fired = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        result = await self._inner.scalar(statement, *args, **kwargs)
        if not self._fired and result is not None and hasattr(result, "video_id"):
            self._fired = True
            await self._on_candidate()
        return result


def test_concurrent_claim_does_not_double_assign_or_overwrite_lease() -> None:
    from modules.teardown.batches import TeardownBatchesService
    from modules.teardown.models import TeardownBatchItem

    async def scenario() -> None:
        batch_id, item_id = await _seed_batch()
        try:
            factory = get_session_factory()
            raced: dict[str, Any] = {}

            async def competitor_claims() -> None:
                async with factory() as other:
                    raced["claim"] = await TeardownBatchesService(other).claim(batch_id)

            async with factory() as session_a:
                proxy = _RaceSession(session_a, competitor_claims)
                claim_a = await TeardownBatchesService(proxy).claim(batch_id)  # type: ignore[arg-type]

            claim_b = raced["claim"]
            assert claim_b is not None and claim_b.video_id == "video-1"
            assert claim_a is None, (
                f"A 的候选已经被 B 领走，A 不能再返回同一视频的领取：{claim_a}"
            )
            async with factory() as check:
                row = await check.get(TeardownBatchItem, item_id)
                assert row is not None
                assert row.state == "claimed"
                assert row.lease == claim_b.lease, "A 的 commit 覆盖了 B 的 lease"
                assert row.attempts == 1, "并发领取把尝试次数双计"
        finally:
            await _cleanup(batch_id)

    asyncio.run(scenario())
