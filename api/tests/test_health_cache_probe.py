"""就绪探针的缓存往返：并发探针各用独立 key，不能互相删掉结果。"""

from __future__ import annotations

import asyncio

import pytest

from modules.health import checks


class _InterleavingCache:
    """让两个探针都 set 后再读；第一个读到的探针删除自己的 key 后第二个再读。"""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.sets = 0
        self.both_set = asyncio.Event()
        self.gets = 0
        self.first_deleted = asyncio.Event()

    async def set(self, key: str, value: bytes, *, ttl: float | None = None) -> None:
        self.data[key] = value
        self.sets += 1
        if self.sets >= 2:
            self.both_set.set()
        await self.both_set.wait()

    async def get(self, key: str) -> bytes | None:
        self.gets += 1
        if self.gets == 1:
            return self.data.get(key)
        await self.first_deleted.wait()
        return self.data.get(key)

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)
        self.first_deleted.set()


def test_concurrent_cache_probes_do_not_steal_each_others_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = _InterleavingCache()
    monkeypatch.setattr("infra.get_cache", lambda: cache)

    async def race() -> list[checks.RuntimeCheck]:
        return await asyncio.gather(checks._check_cache(), checks._check_cache())

    results = asyncio.run(race())
    assert [item.ok for item in results] == [True, True], [item.detail for item in results]
    assert cache.data == {}
