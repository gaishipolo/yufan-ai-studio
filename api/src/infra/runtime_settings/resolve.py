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
            # 生成编排的六个值写回同进程的 Settings 单例（环境变量优先由 overlay 处理）。
            from infra.runtime_settings.generation_overlay import apply_generation_overrides

            apply_generation_overrides(self._values)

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
        # 每层只用一次 `.get`：`in` + `[]` 之间隔着一次查找，期间别的线程删掉这个
        # 键就是一个 KeyError，而这是每个请求都会走的读路径。值都是字符串，
        # `None` 只可能是「没有这个键」。
        env_value = os.environ.get(key)
        if env_value is not None:
            return env_value, "environment"
        db_value = self._values.get(key)
        if db_value is not None:
            return db_value, "database"
        return default, "default"

    def overrides_for_prefix(self, prefix: str, fields: Sequence[str]) -> dict[str, str]:
        wanted = set(fields)
        result: dict[str, str] = {}
        head = f"{prefix.upper()}_"
        # 环境变量名按**大写**比对：pydantic 匹配环境变量不分大小写，所以库里
        # `agnes_base_url` 与环境里 `AGNES_BASE_URL` 是同一个配置项，不能两边都
        # 塞进构造参数（优先级是 env > DB，环境里有了就不该再用库里的值）。
        env_names = {name.upper() for name in os.environ}
        for key, value in self._values.items():
            if not key.startswith(head) or key.upper() in env_names:
                continue
            field = key[len(head) :].lower()
            if field in wanted:
                result[field] = value
        return result

    def clear(self) -> None:
        self._values = {}
        self._revision = 0
        self._loaded = False
        from infra.runtime_settings.generation_overlay import reset_generation_overrides

        reset_generation_overrides()


_resolver = RuntimeSettingsResolver()


def get_resolver() -> RuntimeSettingsResolver:
    return _resolver


def reset_resolver() -> None:
    _resolver.clear()


__all__ = ["ConfigUnavailable", "RuntimeSettingsResolver", "get_resolver", "reset_resolver"]
