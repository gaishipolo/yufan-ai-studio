"""运行时配置快照：进程内缓存 + revision 轮询。

同步 getter（驱动 Settings）只读内存快照；异步刷新由启动任务、写入后的显式
refresh 和每 TTL 一次的轮询负责。环境变量在 effective() 时实时读取，不进缓存。
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping, Sequence
from contextlib import suppress

from core.logging import get_logger
from db.session import get_session_factory
from infra.runtime_settings import store

logger = get_logger(__name__)


class ConfigUnavailable(RuntimeError):
    """数据库不可用且从未成功加载过快照。"""


class RuntimeSettingsResolver:
    def __init__(self) -> None:
        self._values: dict[str, str] = {}
        self._revision = 0
        self._loaded = False
        self._lock = asyncio.Lock()

    async def refresh(self, *, force: bool = False) -> None:
        async with self._lock:
            try:
                factory = get_session_factory()
                async with factory() as session:
                    revision = await store.read_revision(session)
                    if not force and self._loaded and revision == self._revision:
                        return
                    loaded_revision, values = await store.load_snapshot(session)
            except Exception as exc:  # noqa: BLE001
                if self._loaded:
                    logger.warning(
                        "运行时配置刷新失败：%s（继续使用最后一次成功快照）",
                        type(exc).__name__,
                    )
                    return
                raise ConfigUnavailable("运行时配置暂不可用") from exc
            self._values = values
            self._revision = loaded_revision
            self._loaded = True

    async def run_forever(self, stop: asyncio.Event) -> None:
        from infra.runtime_settings import poll_interval_seconds

        interval = poll_interval_seconds()
        while not stop.is_set():
            try:
                await self.refresh()
            except Exception as exc:  # noqa: BLE001 - 轮询失败保留最后快照
                logger.warning(
                    "运行时配置刷新失败：%s（继续使用最后一次成功快照）",
                    type(exc).__name__,
                )
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=interval)

    def values(self) -> Mapping[str, str]:
        return self._values

    def revision(self) -> int:
        return self._revision

    def effective(self, key: str, default: str = "") -> tuple[str, str]:
        if key in os.environ:
            return os.environ[key], "environment"
        if key in self._values:
            return self._values[key], "database"
        return default, "default"

    def overrides_for_prefix(self, prefix: str, fields: Sequence[str]) -> dict[str, str]:
        wanted = set(fields)
        result: dict[str, str] = {}
        head = f"{prefix.upper()}_"
        for key, value in self._values.items():
            if not key.startswith(head) or key in os.environ:
                continue
            field = key[len(head) :].lower()
            if field in wanted:
                result[field] = value
        return result

    def clear(self) -> None:
        self._values = {}
        self._revision = 0
        self._loaded = False


_resolver = RuntimeSettingsResolver()


def get_resolver() -> RuntimeSettingsResolver:
    return _resolver


def reset_resolver() -> None:
    _resolver.clear()


__all__ = ["ConfigUnavailable", "RuntimeSettingsResolver", "get_resolver", "reset_resolver"]