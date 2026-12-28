"""归档存储工厂：与 `get_storage` / `get_queue` 同形态，按配置选实现。

以前这里是 `return LocalArchiveStorage()` —— 一个恒返回同类型的函数，
`.env.example` 里「换实现只改这里」这句注释对归档盘并不成立，
而且 provider 里还有 5 处直接 `LocalArchiveStorage()`，要上 S3 得逐个改。

现在：`ARCHIVE_DRIVER=<name>` → `infra/archive/<name>.py` 的 `Driver`。
业务层只认 `ArchiveStorage` 协议，测试要注入假实现也不必再碰真实目录。
"""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from typing import Any

from core.config import settings
from core.exceptions import UpstreamError
from infra.archive.base import ArchiveStorage, checksum, lease, read_json, within, write_json
from infra.archive.blobs import BlobStore, blob_key, clip_key, is_blob_key, preview_key
from infra.archive.local import local_storage
from infra.archive.runs import (
    existing_runs,
    index_key,
    lock_path,
    read_pointer,
    run_dir,
    runs_root,
    save_pointer,
)
from infra.loader import load_driver


@lru_cache
def get_archive_storage() -> ArchiveStorage:
    return load_driver("archive", settings.archive_driver)


class _ArchiveLeaseStore:
    """把归档存储适配成 core 认的窄协议（选主租约用）。

    core 不能反向 import infra → 协议在 core，实现在这里，由 infra 注入
    （见 `bind_core_lease_store`）。
    """

    def exists(self, location: Any) -> bool:
        return get_archive_storage().exists(location)

    def read(self, location: Any) -> Any:
        try:
            return get_archive_storage().read(location)
        except UpstreamError as exc:
            # 坏 JSON 是「对象内容读不动」，不是上游不可达：对选主器按
            # ValueError（与本地驱动 read_json 的 JSONDecodeError 同族）上报，
            # 才能走损坏租约接管；其他归档调用方仍保持 UpstreamError 语义。
            cause = exc.__cause__
            if isinstance(cause, (UnicodeDecodeError, json.JSONDecodeError)):
                raise ValueError(str(exc)) from exc
            raise

    def create(self, location: Any, value: Any) -> bool:
        return get_archive_storage().create(location, value)

    def remove(self, location: Any) -> None:
        get_archive_storage().remove(location)

    def modified_at(self, location: Any) -> datetime | None:
        return get_archive_storage().modified_at(location)


def bind_core_lease_store() -> None:
    """把归档存储接到 core 的选主租约端口上。

    **由装配层显式调用**（`api/app.py` 的 `create_app()`），不在 import 期自动
    接线：import 期接线会与 `core` 形成环（core → infra → core）—— 而 core 侧
    一旦有模块级 import infra，这条环就成立（守卫见 `tests/test_architecture.py`）。
    """
    from core.coordination import bind_leader_lease_store

    bind_leader_lease_store(_ArchiveLeaseStore())


def reset_archive_storage() -> None:
    """测试用：清空工厂缓存以便切换驱动。"""
    get_archive_storage.cache_clear()


__all__ = [
    "ArchiveStorage",
    "BlobStore",
    "blob_key",
    "checksum",
    "clip_key",
    "existing_runs",
    "get_archive_storage",
    "index_key",
    "is_blob_key",
    "lease",
    "local_storage",
    "lock_path",
    "preview_key",
    "read_json",
    "read_pointer",
    "reset_archive_storage",
    "run_dir",
    "runs_root",
    "save_pointer",
    "within",
    "write_json",
]
