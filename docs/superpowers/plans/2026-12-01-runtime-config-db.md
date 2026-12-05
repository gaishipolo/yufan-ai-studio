# 运行时配置迁移到数据库 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把运维页与 LLM 配置页管理的配置从 `.env` 迁移到加密的 `runtime_settings` 表，保持接口形状不变，多副本 1–2 秒收敛，环境变量仍然优先。

**Architecture:** 新增框架层加密 KV（`infra/runtime_settings`）与 ORM 表（`db/runtime_settings.py`），业务模块保留字段清单与校验，只把读写换成 store/resolver。读取用进程内快照 + revision 轮询；写入单事务 upsert 并 CAS 自增 revision。密钥 AES-256-GCM，主密钥来自 `CONFIG_SECRET_KEY`。

**Tech Stack:** Python 3.11+、SQLAlchemy 2 async、Alembic、pydantic-settings、`cryptography`（新增）、FastAPI、React/Vitest。

**Spec:** `docs/superpowers/specs/2026-12-01-runtime-config-db-design.md`

## Global Constraints

- 配置优先级：进程环境变量 > 数据库 > 代码默认值；环境变量提供的项在页面只读。
- 密钥只存密文：`v1:<nonce_b64>:<ciphertext_b64>`，AES-256-GCM，AAD=`runtime_settings:<key>`；缺 `CONFIG_SECRET_KEY` 时密钥写入 400、读取报配置错误，**绝不降级明文**。
- revision 键：`app_meta` 的 `runtime.settings.revision`；写入冲突整笔重试 3 次。
- 快照轮询间隔 `CONFIG_CACHE_TTL_SECONDS`，默认 `1.0`，下限 `0.2`。
- 接口形状不变；`source` 取值改为 `environment` / `database` / `default`。
- 迁移后这两个页面管理的键不再读 `.env`；`DB_URL`、`STORAGE_*`、`LLM_ALLOWED_HOSTS` 等 bootstrap 键继续留在环境变量。
- 每次改接口/描述后跑 `cd api && .venv/Scripts/app.exe export-openapi`，四份生成物同一次提交。
- 后端验证：`pytest`、`ruff check src tests migrations`、`mypy --platform win32 src`；前端：`npm run verify`。

---

### Task 1: 加密模块与 bootstrap 配置

**Files:**
- Modify: `api/pyproject.toml`（dependencies 增加 `cryptography>=43`）
- Modify: `api/src/core/config.py`（新增两个字段）
- Modify: `api/.env.example`（新增「运行时配置」段）
- Create: `api/src/infra/runtime_settings/__init__.py`
- Create: `api/src/infra/runtime_settings/crypto.py`
- Test: `api/tests/test_runtime_settings_crypto.py`

**Interfaces:**
- Produces: `SecretKeyMissing`、`encrypt_secret(key: str, plaintext: str) -> str`、`decrypt_secret(key: str, payload: str) -> str`
- Consumes: `core.config.get_settings().config_secret_key`

- [ ] **Step 1: 写失败测试**

```python
"""密钥加密：往返、AAD 绑定、缺主密钥拒绝。"""

from __future__ import annotations

import pytest

from core.config import get_settings
from infra.runtime_settings.crypto import (
    SecretKeyMissing,
    decrypt_secret,
    encrypt_secret,
)


def _set_key(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", value)


def test_roundtrip_and_format(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch, "test-master-key")
    payload = encrypt_secret("AGNES_API_KEY", "sk-123456")
    assert payload.startswith("v1:")
    assert "sk-123456" not in payload
    assert decrypt_secret("AGNES_API_KEY", payload) == "sk-123456"


def test_ciphertext_is_bound_to_key_name(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch, "test-master-key")
    payload = encrypt_secret("AGNES_API_KEY", "sk-123456")
    with pytest.raises(Exception):
        decrypt_secret("GRSAI_API_KEY", payload)


def test_missing_master_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch, "")
    with pytest.raises(SecretKeyMissing):
        encrypt_secret("AGNES_API_KEY", "sk-123456")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_crypto.py -v`
Expected: `ModuleNotFoundError: No module named 'infra.runtime_settings'`

- [ ] **Step 3: 实现**

`api/pyproject.toml` 的 `dependencies` 增加一行：

```toml
  "cryptography>=43",
```

`api/src/core/config.py` 在鉴权段之后新增：

```python
    # ---------- 运行时配置（数据库）----------
    # 加密库中密钥的主密钥。空 = 只允许读写非密钥项。
    config_secret_key: str = ""
    # 各副本轮询配置 revision 的间隔（秒）。下限由 resolve 层兜住。
    config_cache_ttl_seconds: float = 1.0
```

`api/.env.example` 新增大段：

```env
# ============ 运行时配置（数据库）============
# 加密 runtime_settings 表中密钥的主密钥。32 字节 base64，或任意口令（HKDF 派生）。
# 生成：app config gen-key
CONFIG_SECRET_KEY=
# 各副本轮询配置 revision 的间隔（秒）；默认 1 秒，下限 0.2。
CONFIG_CACHE_TTL_SECONDS=1
```

`api/src/infra/runtime_settings/__init__.py`：

```python
"""运行时配置的加密 KV、存取与解析。"""
```

`api/src/infra/runtime_settings/crypto.py`：

```python
"""runtime_settings 的密钥信封：AES-256-GCM + 主密钥派生。

密文格式 `v1:<nonce_b64>:<ciphertext_b64>`，AAD 绑定键名，防止把 A 的密文
挪到 B 行解密。主密钥来自 `CONFIG_SECRET_KEY`：32 字节 base64 直接用；
否则按 HKDF-SHA256（info=`runtime_settings.v1`）派生。缺密钥时拒绝加解密，
绝不降级明文。
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from core.config import get_settings

_VERSION = "v1"
_INFO = b"runtime_settings.v1"


class SecretKeyMissing(RuntimeError):
    """没有可用的主密钥。"""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(raw: str) -> bytes:
    return base64.b64decode(raw.encode("ascii"), validate=True)


def _master_key() -> bytes:
    secret = get_settings().config_secret_key.strip()
    if not secret:
        raise SecretKeyMissing("未配置 CONFIG_SECRET_KEY，无法加解密密钥类配置")
    try:
        decoded = _unb64(secret)
    except ValueError:
        decoded = b""
    if len(decoded) == 32:
        return decoded
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO
    ).derive(secret.encode("utf-8"))


def _aad(key: str) -> bytes:
    return f"runtime_settings:{key}".encode("utf-8")


def encrypt_secret(key: str, plaintext: str) -> str:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_master_key()).encrypt(
        nonce, plaintext.encode("utf-8"), _aad(key)
    )
    return f"{_VERSION}:{_b64(nonce)}:{_b64(ciphertext)}"


def decrypt_secret(key: str, payload: str) -> str:
    version, nonce, ciphertext = payload.split(":", 2)
    if version != _VERSION:
        raise ValueError(f"不支持的密文版本：{version}")
    plaintext = AESGCM(_master_key()).decrypt(
        _unb64(nonce), _unb64(ciphertext), _aad(key)
    )
    return plaintext.decode("utf-8")


__all__ = ["SecretKeyMissing", "decrypt_secret", "encrypt_secret"]
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_crypto.py tests/test_config_guard.py -v`
Expected: 全部 PASS（config guard 要求新键出现在 `.env.example` 且被代码引用）。

- [ ] **Step 5: 提交**

```bash
git add api/pyproject.toml api/src/core/config.py api/.env.example api/src/infra/runtime_settings api/tests/test_runtime_settings_crypto.py
git commit -m "feat(config): 新增运行时配置的密钥信封与主密钥设置"
```

---

### Task 2: `runtime_settings` 表与迁移

**Files:**
- Create: `api/src/db/runtime_settings.py`
- Modify: `api/src/db/registry.py`（`FRAMEWORK_MODELS` 加入本模块）
- Create: `api/migrations/versions/i6c9d8e52f13_runtime_settings.py`
- Test: `api/tests/test_runtime_settings_model.py`

**Interfaces:**
- Produces: ORM `RuntimeSetting(key, value, is_secret, updated_by, updated_at)`

- [ ] **Step 1: 写失败测试**

```python
"""runtime_settings 必须被模型注册表与 Alembic 看到。"""

from __future__ import annotations

from db.registry import metadata_tables


def test_runtime_settings_is_registered() -> None:
    assert "runtime_settings" in metadata_tables()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_model.py -v`
Expected: FAIL（表不存在）

- [ ] **Step 3: 实现**

`api/src/db/runtime_settings.py`：

```python
"""运行时配置的加密键值表（框架层表，不属于任何业务模块）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, utcnow


class RuntimeSetting(Base):
    __tablename__ = "runtime_settings"

    #: 与现有环境变量键完全同名，例如 AGNES_API_KEY、LLM_primary_BASE_URL
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    #: 非密钥为明文；密钥为 v1:<nonce>:<ciphertext>
    value: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<RuntimeSetting {self.key}{' secret' if self.is_secret else ''}>"
```

`api/src/db/registry.py`：

```python
FRAMEWORK_MODELS = (
    "db.app_meta",
    "db.audit",
    "db.jobs",
    "db.outbox",
    "db.runtime_settings",
)
```

迁移文件：

```python
"""运行时配置加密 KV 表。

Revision ID: i6c9d8e52f13
Revises: h3f6d4a35c97
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "i6c9d8e52f13"
down_revision: str | Sequence[str] | None = "h3f6d4a35c97"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runtime_settings",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("is_secret", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("runtime_settings")
```

- [ ] **Step 4: 跑测试与迁移检查**

Run:
```bash
cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_model.py -v
cd api && DB_URL="sqlite+aiosqlite:///./var/_migration_check.db" .venv/Scripts/alembic.exe upgrade head
cd api && DB_URL="sqlite+aiosqlite:///./var/_migration_check.db" .venv/Scripts/alembic.exe check
rm -f api/var/_migration_check.db
```
Expected: 测试 PASS；`alembic check` 输出 “No new upgrade operations detected.”

- [ ] **Step 5: 提交**

```bash
git add api/src/db/runtime_settings.py api/src/db/registry.py api/migrations/versions/i6c9d8e52f13_runtime_settings.py api/tests/test_runtime_settings_model.py
git commit -m "feat(config): 新增 runtime_settings 表与迁移"
```

---

### Task 3: Store（读取 / 写入 / revision CAS / 删除）

**Files:**
- Create: `api/src/infra/runtime_settings/store.py`
- Test: `api/tests/test_runtime_settings_store.py`

**Interfaces:**
- Produces:
  - `StoredSetting(key: str, value: str, is_secret: bool, updated_by: str, updated_at: datetime)`
  - `RuntimeConflict(RuntimeError)`
  - `async read_rows(session) -> dict[str, StoredSetting]`
  - `async read_revision(session) -> int`
  - `async write(session, values: Mapping[str, str], *, secret_keys: set[str], actor: str, removals: Iterable[str] = ()) -> tuple[str, ...]`
  - `async load_snapshot(session) -> tuple[int, dict[str, str]]`

- [ ] **Step 1: 写失败测试**

```python
"""store：加密落库、revision、删除与重复写入。"""

from __future__ import annotations

import pytest
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.store import (
    read_rows,
    read_revision,
    write,
)


async def _clean() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()


@pytest.fixture(autouse=True)
async def clean_rows() -> None:
    await _clean()
    yield
    await _clean()


def test_secret_is_encrypted_at_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import select as sa_select

    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")

    async def run() -> None:
        async with get_session_factory()() as session:
            await write(
                session,
                {"GRSAI_API_KEY": "sk-123456", "GRSAI_BASE_URL": "https://x"},
                secret_keys={"GRSAI_API_KEY"},
                actor="tester",
            )
            rows = await read_rows(session)
            assert rows["GRSAI_API_KEY"].value == "sk-123456"
            assert rows["GRSAI_API_KEY"].is_secret is True

        async with get_session_factory()() as session:
            raw = (
                await session.scalars(
                    sa_select(RuntimeSetting).where(
                        RuntimeSetting.key == "GRSAI_API_KEY"
                    )
                )
            ).one()
            assert raw.value.startswith("v1:")
            assert "sk-123456" not in raw.value

    import asyncio

    asyncio.run(run())


def test_revision_bumps_and_delete_removes() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            base = await read_revision(session)
            await write(session, {"AGNES_BASE_URL": "https://a"}, secret_keys=set(), actor="t")
            after = await read_revision(session)
            assert after == base + 1
            await write(session, {}, secret_keys=set(), actor="t", removals=["AGNES_BASE_URL"])
            rows = await read_rows(session)
        assert "AGNES_BASE_URL" not in rows

    import asyncio

    asyncio.run(run())
```

> 注：这两条用例保持同步函数 + `asyncio.run`，避免 autouse 的 async fixture 与 sync 测试混用；其余 store 用例可写成 `async def`。若实现时选择全异步，请把 fixture 一并改成 `async def` 并用 `await`。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_store.py -v`
Expected: `ModuleNotFoundError: No module named 'infra.runtime_settings.store'`

- [ ] **Step 3: 实现**

```python
"""runtime_settings 的持久化：加密、单事务写入、revision CAS。

写入与 revision 在**同一个事务**：`app_meta.set_json` 冲突时会回滚整个会话，
所以整笔写入按「回滚 → 重读 revision → 重新 upsert」重试，最多 3 次。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from db.app_meta import read_entry, set_json
from db.base import utcnow
from db.runtime_settings import RuntimeSetting
from infra.runtime_settings.crypto import decrypt_secret, encrypt_secret

REVISION_KEY = "runtime.settings.revision"
WRITE_RETRIES = 3


class RuntimeConflict(RuntimeError):
    """连续 CAS 冲突。"""


@dataclass(frozen=True, slots=True)
class StoredSetting:
    key: str
    value: str
    is_secret: bool
    updated_by: str
    updated_at: datetime


async def read_revision(session: AsyncSession) -> int:
    entry = await read_entry(session, REVISION_KEY)
    if entry is None:
        return 0
    return int(entry.value or 0)


async def read_rows(session: AsyncSession) -> dict[str, StoredSetting]:
    rows = (await session.scalars(select(RuntimeSetting))).all()
    result: dict[str, StoredSetting] = {}
    for row in rows:
        value = (
            decrypt_secret(row.key, row.value) if row.is_secret else row.value
        )
        result[row.key] = StoredSetting(
            key=row.key,
            value=value,
            is_secret=row.is_secret,
            updated_by=row.updated_by,
            updated_at=row.updated_at,
        )
    return result


async def load_snapshot(session: AsyncSession) -> tuple[int, dict[str, str]]:
    revision = await read_revision(session)
    rows = await read_rows(session)
    return revision, {key: item.value for key, item in rows.items()}


async def _bump_revision(session: AsyncSession, actor: str) -> bool:
    entry = await read_entry(session, REVISION_KEY)
    current = 0 if entry is None else int(entry.value or 0)
    expected = 0 if entry is None else entry.version
    return await set_json(
        session,
        REVISION_KEY,
        current + 1,
        expected_version=expected,
        actor=actor,
        detail="runtime settings",
    )


def _upsert(session: AsyncSession, values: Mapping[str, str], secret_keys: set[str], actor: str):
    insert = sqlite_insert if get_settings().is_sqlite else pg_insert
    now = utcnow()
    for key, value in values.items():
        statement = insert(RuntimeSetting).values(
            key=key,
            value=value,
            is_secret=key in secret_keys,
            updated_by=actor,
            updated_at=now,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[RuntimeSetting.key],
            set_={
                "value": value,
                "is_secret": key in secret_keys,
                "updated_by": actor,
                "updated_at": now,
            },
        )
        yield statement


async def write(
    session: AsyncSession,
    values: Mapping[str, str],
    *,
    secret_keys: set[str],
    actor: str,
    removals: Iterable[str] = (),
) -> tuple[str, ...]:
    stored = {
        key: (encrypt_secret(key, value) if key in secret_keys else value)
        for key, value in values.items()
    }
    removed = tuple(dict.fromkeys(removals))
    for _ in range(WRITE_RETRIES):
        for statement in _upsert(session, stored, secret_keys, actor):
            await session.execute(statement)
        if removed:
            await session.execute(
                delete(RuntimeSetting).where(RuntimeSetting.key.in_(removed))
            )
        if await _bump_revision(session, actor):
            await session.commit()
            return tuple(dict.fromkeys([*stored, *removed]))
        # set_json 冲突时已回滚，整笔重来
    raise RuntimeConflict("配置写入冲突，请稍后重试")


__all__ = [
    "REVISION_KEY",
    "RuntimeConflict",
    "StoredSetting",
    "load_snapshot",
    "read_revision",
    "read_rows",
    "write",
]
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_store.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add api/src/infra/runtime_settings/store.py api/tests/test_runtime_settings_store.py
git commit -m "feat(config): 运行时配置加密存储与 revision CAS"
```

---

### Task 4: Resolver、驱动 Settings 与启动刷新

**Files:**
- Create: `api/src/infra/runtime_settings/resolve.py`
- Modify: `api/src/infra/env_settings.py`
- Modify: `api/src/app.py`（lifespan：启动加载 + 轮询任务）
- Test: `api/tests/test_runtime_settings_resolve.py`

**Interfaces:**
- Produces:
  - `get_resolver() -> RuntimeSettingsResolver`
  - `reset_resolver() -> None`
  - 方法：`async refresh(*, force: bool = False)`、`async run_forever(stop: asyncio.Event)`、`values() -> Mapping[str, str]`、`revision() -> int`、`effective(key, default="") -> tuple[str, str]`、`overrides_for_prefix(prefix, fields) -> dict[str, str]`、`clear()`

- [ ] **Step 1: 写失败测试**

```python
"""resolver：优先级、revision 刷新、驱动 Settings 覆盖。"""

from __future__ import annotations

import pytest

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from infra.runtime_settings.store import write


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import delete

    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()
    reset_resolver()
    yield
    reset_resolver()


async def test_env_beats_database_and_default(monkeypatch: pytest.MonkeyPatch) -> None:
    async with get_session_factory()() as session:
        await write(
            session,
            {"AGNES_BASE_URL": "https://db"},
            secret_keys=set(),
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    monkeypatch.setenv("AGNES_BASE_URL", "https://env")
    assert resolver.effective("AGNES_BASE_URL") == ("https://env", "environment")
    monkeypatch.delenv("AGNES_BASE_URL")
    assert resolver.effective("AGNES_BASE_URL") == ("https://db", "database")
    assert resolver.effective("MISSING_KEY", "x") == ("x", "default")


async def test_refresh_picks_up_new_revision() -> None:
    resolver = get_resolver()
    await resolver.refresh(force=True)
    assert resolver.effective("AGNES_BASE_URL", "")[0] == ""

    async with get_session_factory()() as session:
        await write(
            session, {"AGNES_BASE_URL": "https://new"}, secret_keys=set(), actor="t"
        )
    await resolver.refresh()
    assert resolver.values()["AGNES_BASE_URL"] == "https://new"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_resolve.py -v`
Expected: `ModuleNotFoundError`

- [ ] **Step 3: 实现 resolver**

```python
"""运行时配置快照：进程内缓存 + revision 轮询。

同步 getter（驱动 Settings）只读内存快照；异步刷新由启动任务、写入后的显式
refresh 和每 TTL 一次的轮询负责。环境变量在 effective() 时实时读取，不进缓存。
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping, Sequence

from core.config import get_settings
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
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                pass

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
            field = key[len(head):].lower()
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
```

- [ ] **Step 4: 改 `env_settings.vendor_settings`**

把缓存键与实例构造改为：

```python
    def getter() -> T:
        from infra.runtime_settings.resolve import get_resolver

        resolver = get_resolver()
        env_snapshot = _env_snapshot(prefixes)
        key = (cls, resolver.revision(), env_snapshot)
        cached = _cache.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        if len(_cache) >= _MAX_CACHE_ENTRIES:
            _cache.clear()
        primary = prefixes[0]
        overrides = resolver.overrides_for_prefix(primary, tuple(cls.model_fields))
        instance = cls(**overrides)
        _cache[key] = instance
        return instance
```

删除 `_file_fingerprint` 与 `ENV_FILE` 的使用（文件可以保留常量但不再参与缓存键）。更新模块 docstring：缓存键改为「配置 revision + 环境变量前缀快照」。

- [ ] **Step 5: 启动加载与轮询**

在 `api/src/app.py` 的 `lifespan` 中，`_bootstrap_dev_schema()` 之后、`run_startup_recovery` 之前加入：

```python
    from infra.runtime_settings.resolve import get_resolver

    resolver = get_resolver()
    try:
        await resolver.refresh(force=True)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"运行时配置加载失败：{exc}") from exc
    config_stop = asyncio.Event()
    config_task: asyncio.Task[None] | None = None
    if settings.app_env != "test":
        config_task = asyncio.create_task(resolver.run_forever(config_stop))
```

在 `finally` 清理段（与 `stop_scheduler` 同处）加入：

```python
    config_stop.set()
    if config_task is not None:
        config_task.cancel()
        with suppress(asyncio.CancelledError):
            await config_task
```

顶部 import 增加 `from contextlib import suppress`。

> 测试环境不启动轮询任务：用例通过显式 `await resolver.refresh(...)` 控制快照，避免后台任务与断言竞争。

- [ ] **Step 6: 跑测试**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_settings_resolve.py tests/test_config_guard.py -v`
Expected: PASS

- [ ] **Step 7: 提交**

```bash
git add api/src/infra/runtime_settings/resolve.py api/src/infra/env_settings.py api/src/app.py api/tests/test_runtime_settings_resolve.py
git commit -m "feat(config): 运行时配置快照解析与启动轮询"
```

---

### Task 5: 运维页后端切到数据库

**Files:**
- Modify: `api/src/modules/model_driver/runtime_config.py`
- Modify: `api/src/modules/model_driver/router.py`
- Rewrite: `api/tests/test_runtime_config.py`

**Interfaces:**
- Consumes: `store.write`、`get_resolver().effective`
- Produces: `list_items() -> tuple[ConfigItem, ...]`（同步，读 resolver）、`async apply_updates(session, values, actor) -> ConfigUpdate`、`validate_value(key, value) -> str`（供导入命令复用）

- [ ] **Step 1: 重写失败测试**

`api/tests/test_runtime_config.py` 关键用例：

```python
"""运维页运行时配置：脱敏、密钥落库、环境变量只读、必填拒空。"""

from __future__ import annotations

import pytest
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from modules.model_driver import runtime_config as rc


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()
    reset_resolver()
    yield
    reset_resolver()


async def test_secret_is_masked_and_encrypted() -> None:
    async with get_session_factory()() as session:
        await rc.apply_updates(session, {"GRSAI_API_KEY": "super-secret-value"}, actor="t")
    await get_resolver().refresh(force=True)

    items = {item.key: item for item in rc.list_items()}
    key = items["GRSAI_API_KEY"]
    assert key.secret is True
    assert key.value == ""
    assert key.masked == "su***ue"
    assert "super-secret-value" not in str(items)

    async with get_session_factory()() as session:
        raw = await session.get(RuntimeSetting, "GRSAI_API_KEY")
        assert raw is not None and raw.value.startswith("v1:")


async def test_env_provided_key_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRSAI_API_KEY", "from-env")
    async with get_session_factory()() as session:
        result = await rc.apply_updates(session, {"GRSAI_API_KEY": "page"}, actor="t")
    assert result.skipped == ("GRSAI_API_KEY",)
    assert result.updated == ()


async def test_required_allowlist_rejects_empty() -> None:
    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="必填"):
            await rc.apply_updates(session, {"IMAGE_ASSET_ALLOWED_HOSTS": ""}, actor="t")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_config.py -v`
Expected: FAIL（`apply_updates` 仍是同步且读写 `.env`）

- [ ] **Step 3: 改写 `runtime_config.py` 的读写口**

删除 `_read_env_lines`、`_env_file_values`、`_effective`、`_replace_lines`、`_atomic_write` 与 `env_write_lock`/`atomic_write_text` 的 import；保留字段清单、校验、`_mask`、`_fingerprint`。

```python
async def apply_updates(session, values: dict[str, str], actor: str) -> ConfigUpdate:
    unknown = set(values) - set(_FIELDS_BY_KEY)
    if unknown:
        raise ValueError("不支持编辑的配置项：" + "、".join(sorted(unknown)))

    skipped: list[str] = []
    changes: dict[str, str] = {}
    removals: set[str] = set()
    secret_keys: set[str] = set()
    for key, raw in values.items():
        field = _FIELDS_BY_KEY[key]
        if key in os.environ:
            skipped.append(key)
            continue
        if field.secret and not raw.strip():
            continue
        value = _validate_value(field, raw)
        if not value and not field.required and not field.secret:
            removals.add(key)
            continue
        if field.secret:
            secret_keys.add(key)
        changes[key] = value

    current = {field.key: get_resolver().effective(field.key)[0] for field in FIELDS}
    real = {key: value for key, value in changes.items() if current.get(key, "") != value}
    real_removals = {key for key in removals if current.get(key, "")}
    unchanged = tuple(
        key for key in changes if key not in real and key not in real_removals
    )
    if not real and not real_removals:
        return ConfigUpdate(updated=(), unchanged=unchanged, skipped=tuple(skipped))

    await store.write(
        session,
        real,
        secret_keys=secret_keys,
        actor=actor,
        removals=real_removals,
    )
    await get_resolver().refresh(force=True)
    return ConfigUpdate(
        updated=tuple([*real, *sorted(real_removals)]),
        unchanged=unchanged,
        skipped=tuple(skipped),
    )
```

`list_items()` 改为读 resolver：

```python
def validate_value(key: str, value: str) -> str:
    """导入命令复用页面同一套校验；未知键直接拒绝。"""
    field = _FIELDS_BY_KEY.get(key)
    if field is None:
        raise ValueError(f"不支持编辑的配置项：{key}")
    return _validate_value(field, value)


def list_items() -> tuple[ConfigItem, ...]:
    resolver = get_resolver()
    items: list[ConfigItem] = []
    for field in FIELDS:
        value, source = resolver.effective(field.key)
        if field.input_type == "boolean" and not value:
            value = "false"
        items.append(
            ConfigItem(
                key=field.key,
                label=field.label,
                group=field.group,
                secret=field.secret,
                value="" if field.secret else value,
                configured=bool(value),
                fingerprint=_fingerprint(value) if field.secret and value else "",
                masked=_mask(value) if field.secret else "",
                source=source,
                editable=source != "environment",
                hint=field.hint,
                required=field.required,
                input_type=field.input_type,
            )
        )
    return tuple(items)
```

- [ ] **Step 4: 改 router**

`get_runtime_config` 与 `put_runtime_config` 增加 `session: SessionDep`；GET 先 `await get_resolver().refresh()`；PUT 改为：

```python
    result = await apply_updates(session, dict(payload.values), actor.id)
    await audit(
        "model_driver.config.update",
        actor_id=actor.id,
        target_type="runtime_config",
        target_id="database",
        detail={"keys": list(result.updated), "skipped": list(result.skipped)},
    )
```

去掉 `run_in_threadpool`。`env_file=ENV_FILE` 保持返回不变。

错误映射（与设计文档一致）：

```python
    from core.exceptions import AppError, BadRequest, InvalidState
    from cryptography.exceptions import InvalidTag
    from infra.runtime_settings.crypto import SecretKeyMissing
    from infra.runtime_settings.resolve import ConfigUnavailable
    from infra.runtime_settings.store import RuntimeConflict

    # GET：从未加载成功 → 503；加载过则 resolver 用最后快照继续服务
    try:
        await get_resolver().refresh()
    except ConfigUnavailable as exc:
        raise AppError(str(exc), http_status=503) from exc
    except (SecretKeyMissing, InvalidTag) as exc:
        raise AppError("运行时配置无法解密，请检查 CONFIG_SECRET_KEY", http_status=503) from exc

    # PUT：
    try:
        result = await apply_updates(session, dict(payload.values), actor.id)
    except SecretKeyMissing as exc:
        raise BadRequest(str(exc)) from exc
    except InvalidTag as exc:
        raise BadRequest("密钥解密失败：CONFIG_SECRET_KEY 可能已变更") from exc
    except RuntimeConflict as exc:
        raise InvalidState(str(exc)) from exc
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
```

- [ ] **Step 5: 跑测试**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_config.py -v`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add api/src/modules/model_driver/runtime_config.py api/src/modules/model_driver/router.py api/tests/test_runtime_config.py
git commit -m "feat(config): 运维页运行时配置改读写数据库"
```

---

### Task 6: LLM 读取路径（source / provider settings）

**Files:**
- Modify: `api/src/infra/llm/providers/source.py`
- Modify: `api/src/infra/llm/providers/openai_compatible.py`
- Modify: `api/src/modules/llm_config/store.py`（只读取函数）
- Test: `api/tests/test_llm_config_read.py`

**Interfaces:**
- Produces:
  - `effective(key, values: Mapping[str, str] | None = None) -> tuple[str, str]`
  - `discover_provider_names(values) -> tuple[str, ...]`
  - `provider_config(name, values) -> ProviderConfig`
  - `credentials_of(name, values) -> tuple[str, str]`
  - `read_model_chain(values) -> tuple[str, ...]`
  - `list_providers(values) -> ProviderListOut`
  - `provider_settings(name, values) -> LLMSettings`

- [ ] **Step 1: 写失败测试**

```python
"""LLM 读取：环境变量 > 数据库快照 > 默认；供应商从键发现。"""

from __future__ import annotations

from infra.llm.providers.source import (
    discover_provider_names,
    effective,
    provider_config,
)


def test_effective_priority(monkeypatch) -> None:
    monkeypatch.setenv("LLM_X_BASE_URL", "https://env")
    assert effective("LLM_X_BASE_URL", {"LLM_X_BASE_URL": "https://db"}) == (
        "https://env",
        "environment",
    )
    monkeypatch.delenv("LLM_X_BASE_URL")
    assert effective("LLM_X_BASE_URL", {"LLM_X_BASE_URL": "https://db"}) == (
        "https://db",
        "database",
    )
    assert effective("LLM_X_BASE_URL", {}) == ("", "default")


def test_discover_from_values_and_env(monkeypatch) -> None:
    monkeypatch.setenv("LLM_ENVONLY_BASE_URL", "https://env")
    names = discover_provider_names(
        {
            "LLM_PRIMARY_BASE_URL": "https://db",
            "LLM_PRIMARY_API_KEY": "x",
        }
    )
    assert names == ("envonly", "primary")


def test_provider_config_reads_values() -> None:
    config = provider_config(
        "primary",
        {
            "LLM_PRIMARY_BASE_URL": "https://db/v1",
            "LLM_PRIMARY_API_KEY": "sk",
            "LLM_PRIMARY_MODELS": '[{"id":"primary/a","upstream":"a"}]',
        },
    )
    assert config.base_url == "https://db/v1"
    assert config.api_key == "sk"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_llm_config_read.py -v`
Expected: `TypeError`（函数不接受 values）

- [ ] **Step 3: 改造 source.py**

- `effective` 增加可选 `values` 参数；返回值来源改为 `database`，无值返回 `("", "default")`（原 `none` 统一改名，前端同步）。
- `discover_provider_names(values)`：键集合 = `values` 的键 ∪ 环境变量里的 `LLM_*`。
- `provider_config(name, values)`、`credentials_of(name, values)` 用它。
- 保留 `read_lines/read_file_values`，docstring 标注「仅供 `llm-migrate-default` 一次性命令使用」，运行时不再调用（导入命令用 `runtime_config_cli` 自己的文件解析）。
- 新增：

```python
def provider_settings(name: str, values: dict[str, str]) -> "LLMSettings":
    from infra.llm.providers.openai_compatible import LLMSettings

    config = provider_config(name, values)
    return LLMSettings(
        base_url=config.base_url,
        api_key=config.api_key,
        timeout_sec=config.timeout_sec,
        models=config.models,
    )
```

- [ ] **Step 4: 改 `load_provider` / `get_llm_settings` 调用点**

`openai_compatible.load_provider(name)`：

```python
    resolver = get_resolver()
    values = resolver.values()
    config = provider_config(name, values)
    ...
    settings = provider_settings(name, values)
```

`get_llm_settings` 保持 `vendor_settings(LLMSettings, env_prefix="LLM")`，全局字段 `LLM_MODEL_CHAIN` / `LLM_ALLOWED_HOSTS` 现在会从数据库快照（若存在）覆盖。

- [ ] **Step 5: 跑测试与全量 LLM 相关用例**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_llm_config_read.py tests/test_llm_client.py tests/test_llm_config_router.py -v`
Expected: PASS（如有个别用例仍在写 `.env`，在本任务中把它们改为 monkeypatch 环境变量或快照）

- [ ] **Step 6: 提交**

```bash
git add api/src/infra/llm/providers/source.py api/src/infra/llm/providers/openai_compatible.py api/tests/test_llm_config_read.py
git commit -m "feat(config): LLM 运行时配置改读数据库快照"
```

---

### Task 7: LLM 写入路径（store / router / rename）

**Files:**
- Modify: `api/src/modules/llm_config/store.py`
- Modify: `api/src/modules/llm_config/router.py`
- Modify: `api/src/modules/llm_config/migration.py`
- Rewrite: `api/tests/test_llm_config_store.py`、`api/tests/test_llm_config_chain_owner.py`

**Interfaces:**
- Produces:
  - `list_providers(values) -> ProviderListOut`（纯函数）
  - `async save_provider(session, name, *, base_url, api_key, models, actor) -> ProviderOut`
  - `async delete_provider(session, name, actor) -> None`
  - `async save_model_chain(session, models, actor) -> tuple[str, ...]`
  - `async rename_provider(session, old, new, actor) -> RenameResult`

- [ ] **Step 1: 重写失败测试（关键用例）**

```python
"""LLM 写路径：密钥加密、环境变量只读、链剪枝、删除。"""

from __future__ import annotations

import pytest
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from modules.llm_config.store import (
    ModelMapping,
    delete_provider,
    list_providers,
    save_provider,
)


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()
    reset_resolver()
    yield
    reset_resolver()


async def test_save_provider_encrypts_key() -> None:
    async with get_session_factory()() as session:
        await save_provider(
            session,
            "primary",
            base_url="https://llm.example/v1",
            api_key="sk-123456",
            models=(ModelMapping("primary/a", "a"),),
            actor="t",
        )
    await get_resolver().refresh(force=True)
    provider = list_providers(get_resolver().values()).providers[0]
    assert provider.api_key_configured is True
    assert provider.api_key_masked == "sk***56"

    async with get_session_factory()() as session:
        raw = await session.get(RuntimeSetting, "LLM_PRIMARY_API_KEY")
        assert raw is not None and raw.value.startswith("v1:")


async def test_env_provided_base_url_cannot_be_saved(monkeypatch) -> None:
    monkeypatch.setenv("LLM_PRIMARY_BASE_URL", "https://env")
    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="环境变量"):
            await save_provider(
                session,
                "primary",
                base_url="https://db",
                api_key="",
                models=(ModelMapping("primary/a", "a"),),
                actor="t",
            )


async def test_delete_provider_removes_all_keys() -> None:
    async with get_session_factory()() as session:
        await save_provider(
            session, "primary", base_url="https://llm.example/v1",
            api_key="sk", models=(ModelMapping("primary/a", "a"),), actor="t",
        )
        await delete_provider(session, "primary", actor="t")
    await get_resolver().refresh(force=True)
    assert list_providers(get_resolver().values()).providers == ()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_llm_config_store.py -v`
Expected: FAIL（函数仍是同步、读写 `.env`）

- [ ] **Step 3: 改写 store.py**

- 所有读取函数加 `values: Mapping[str, str]` 参数；`list_providers(values)` 用 `effective(key, values)`。
- `save_provider` 改为 async：校验 → 组装 `changes`（`{url_key, models_key}` + 可选 `key_key`）→ `_prune_chain` 基于 `get_resolver().values()` → 拒绝 `os.environ` 提供的键 → `await store.write(session, changes, secret_keys={key_key}, actor=actor)` → `await get_resolver().refresh(force=True)` → 返回 `ProviderOut`（用 `effective` 计算最终值/来源）。
- `delete_provider`：`all_keys_of(name)` 中环境变量提供的键报错；`removals=keys ∪ 剪枝链`；单事务 `store.write`。
- `save_model_chain`：校验链 ID 存在于 `list_providers(values)`；拒绝环境变量提供的 `LLM_MODEL_CHAIN`；`store.write`。
- `read_model_chain(values)`：`effective(MODEL_CHAIN_KEY, values)`。

核心实现：

```python
def _provider_out(name: str, values: Mapping[str, str]) -> ProviderOut:
    url_key, key_key, models_key = keys_of(name)
    base_url, source = effective(url_key, values)
    api_key, _ = effective(key_key, values)
    models_raw, _ = effective(models_key, values)
    try:
        models = parse_models(models_raw, name)
        config_error = ""
    except ValueError as exc:
        models = ()
        config_error = f"{models_key}：{exc}"
    return ProviderOut(
        name=name,
        base_url=base_url,
        api_key_configured=bool(api_key),
        api_key_masked=mask_secret(api_key),
        api_key_fingerprint=secret_fingerprint(api_key) if api_key else "",
        models=models,
        source=source,
        config_error=config_error,
    )


def list_providers(values: Mapping[str, str]) -> ProviderListOut:
    return ProviderListOut(
        tuple(_provider_out(name, values) for name in discover_provider_names(dict(values)))
    )


async def save_provider(
    session: AsyncSession,
    name: str,
    *,
    base_url: str,
    api_key: str,
    models: tuple[ModelMapping, ...],
    actor: str,
) -> ProviderOut:
    name = normalize_name(name)
    if len(models) > MAX_MODELS:
        raise ValueError(f"模型最多 {MAX_MODELS} 个")
    models = _normalize_models(name, models)
    clean_url = validate_base_url(validate_env_value("网关地址", base_url))
    url_key, key_key, models_key = keys_of(name)
    changes: dict[str, str] = {url_key: clean_url, models_key: encode_models(models)}
    secret_keys: set[str] = set()
    if api_key.strip():
        changes[key_key] = validate_env_value("密钥", api_key)
        secret_keys.add(key_key)
    overridden = [key for key in changes if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能在页面改：" + "、".join(sorted(overridden)))

    values = get_resolver().values()
    _prune_chain(changes, name, models, values)
    await store.write(session, changes, secret_keys=secret_keys, actor=actor)
    await get_resolver().refresh(force=True)
    return _provider_out(name, get_resolver().values())


async def delete_provider(session: AsyncSession, name: str, actor: str) -> None:
    name = normalize_name(name)
    keys = set(all_keys_of(name))
    overridden = [key for key in keys if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能删除：" + "、".join(sorted(overridden)))
    values = get_resolver().values()
    if not any(key in values for key in keys):
        raise ValueError(f"供应商 {name} 不存在")
    changes: dict[str, str] = {}
    _prune_chain(changes, name, (), values)
    await store.write(session, changes, secret_keys=set(), actor=actor, removals=keys)
    await get_resolver().refresh(force=True)


async def save_model_chain(session: AsyncSession, models: Sequence[str], actor: str) -> tuple[str, ...]:
    chain = _normalize_chain(models)
    if MODEL_CHAIN_KEY in os.environ:
        raise ValueError(f"这些项由进程环境变量提供，不能在页面改：{MODEL_CHAIN_KEY}")
    values = get_resolver().values()
    current = {model.id for provider in list_providers(values).providers for model in provider.models}
    unknown = [model_id for model_id in chain if model_id not in current]
    if unknown:
        raise ValueError("这些模型不在任何供应商的模型映射里：" + "、".join(unknown))
    await store.write(
        session, {MODEL_CHAIN_KEY: encode_model_chain(chain)}, secret_keys=set(), actor=actor
    )
    await get_resolver().refresh(force=True)
    return chain
```

`_prune_chain` 增加 `values` 参数，链读取改为 `read_model_chain(values)`；环境变量提供的链仍然跳过。

- [ ] **Step 4: 改 router**

所有调用点：加 `session: SessionDep`，把 `run_in_threadpool(save_provider, ...)` 改为 `await save_provider(session, ...)`；`list_providers` 用 `get_resolver().values()`，GET 前 `await get_resolver().refresh()`。删除 `run_in_threadpool` import（若不再使用）。

错误映射：`SecretKeyMissing` → `BadRequest`（密钥写入 400）；`InvalidTag` → `BadRequest`（主密钥变更/错误）；`RuntimeConflict` → `InvalidState`（409）；`ConfigUnavailable` → `AppError(http_status=503)`。GET 列表在 `ConfigUnavailable` / `InvalidTag` 时返回 503。

- [ ] **Step 5: 改 rename / 迁移**

`migration.py` 的 `rename_provider` 与 `migrate_legacy_default` 改为 async、在同一事务里完成：读旧键 → 新键写入 → 旧键删除 → 模型 id 改名 → 链改名 → `store.write`；`migrate_legacy_default` 允许从 `.env` 文件读取旧键（CLI 一次性命令），写入数据库。

```python
async def rename_provider(
    session: AsyncSession, old_name: str, new_name: str, actor: str
) -> RenameResult:
    old_name = normalize_name(old_name)
    new_name = normalize_name(new_name)
    values = get_resolver().values()
    old_keys = set(all_keys_of(old_name))
    if not any(key in values for key in old_keys):
        raise ValueError(f"供应商 {old_name} 不存在")
    overridden = [key for key in old_keys if key in os.environ]
    if overridden:
        raise ValueError("这些项由进程环境变量提供，不能改名：" + "、".join(sorted(overridden)))

    old_url, old_key, old_models = keys_of(old_name)
    if old_url not in values:
        raise ValueError(f"供应商 {old_name} 缺少网关配置")
    models = parse_models(values.get(old_models, ""), old_name)
    renamed_models, mapping = _renamed_models(old_name, new_name, models)
    new_url, new_key, new_models = keys_of(new_name)
    changes = {
        new_url: values[old_url],
        new_models: encode_models(renamed_models),
    }
    secret_keys: set[str] = set()
    if old_key in values:
        changes[new_key] = values[old_key]
        secret_keys.add(new_key)

    chain = read_model_chain(values)
    renamed_chain = tuple(mapping.get(model_id, model_id) for model_id in chain)
    changes[MODEL_CHAIN_KEY] = encode_model_chain(renamed_chain)

    await store.write(
        session, changes, secret_keys=secret_keys, actor=actor, removals=old_keys
    )
    await get_resolver().refresh(force=True)
    return RenameResult(
        provider=_provider_out(new_name, get_resolver().values()),
        model_ids=mapping,
        chain=renamed_chain,
    )
```

`migrate_legacy_default`：用现有的 `.env` 文件解析（`read_file_values`）读出 `LLM_*` / `llm/*` 旧键，换算成具名供应商的键后调用同一套 `store.write`；不再写回 `.env`。

- [ ] **Step 6: 跑测试**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_llm_config_store.py tests/test_llm_config_chain_owner.py tests/test_llm_config_router.py tests/test_llm_client.py -v`
Expected: PASS

- [ ] **Step 7: 提交**

```bash
git add api/src/modules/llm_config api/tests/test_llm_config_store.py api/tests/test_llm_config_chain_owner.py
git commit -m "feat(config): LLM 配置改读写数据库并保持事务边界"
```

---

### Task 8: 导入 / 导出 / 生成主密钥命令

**Files:**
- Create: `api/src/runtime_config_cli.py`
- Modify: `api/src/cli.py`（注册 `config` 子命令）
- Test: `api/tests/test_runtime_config_cli.py`

**Interfaces:**
- Produces:
  - `collect_import_keys(env_values) -> dict[str, str]`
  - `async import_env(*, dry_run, overwrite) -> ImportReport`
  - `async export_env(path: str, *, include_secrets: bool) -> int`
  - `gen_key() -> str`

- [ ] **Step 1: 写失败测试**

```python
"""导入命令：范围、跳过 env、dry-run、幂等、密钥加密。"""

from __future__ import annotations

import pytest
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings import store
from runtime_config_cli import import_env


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()


async def test_dry_run_writes_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    env_file = tmp_path / "prod.env"
    env_file.write_text(
        "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\nGRSAI_API_KEY=sk-old\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("runtime_config_cli.ENV_FILE", env_file)

    report = await import_env(dry_run=True, overwrite=False)
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in report.keys
    async with get_session_factory()() as session:
        assert await store.read_rows(session) == {}


async def test_import_encrypts_and_is_idempotent(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    env_file = tmp_path / "prod.env"
    env_file.write_text(
        "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\nGRSAI_API_KEY=sk-old\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("runtime_config_cli.ENV_FILE", env_file)
    monkeypatch.delenv("GRSAI_API_KEY", raising=False)

    await import_env(dry_run=False, overwrite=False)
    await import_env(dry_run=False, overwrite=False)

    async with get_session_factory()() as session:
        rows = await store.read_rows(session)
        raw = await session.get(RuntimeSetting, "GRSAI_API_KEY")
    assert rows["GRSAI_API_KEY"].value == "sk-old"
    assert raw is not None and raw.value.startswith("v1:")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_config_cli.py -v`
Expected: `ModuleNotFoundError: runtime_config_cli`

- [ ] **Step 3: 实现 `runtime_config_cli.py`**

```python
"""运行时配置的一次性迁移命令（导入 / 导出 / 生成主密钥）。"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from core.config import ENV_FILE, get_settings
from db.session import get_session_factory
from infra.llm.providers.source import (
    LINE_RE,
    discover_provider_names,
    parse_model_chain,
    parse_model_entries,
)
from infra.runtime_settings import store
from infra.runtime_settings.resolve import get_resolver
from modules.llm_config.store import MODEL_CHAIN_KEY, keys_of, validate_base_url
from modules.model_driver.runtime_config import FIELDS, validate_value

_ACTOR = "cli:config-import"
_LLM_TIMEOUT_SUFFIX = "TIMEOUT_SEC"


@dataclass(frozen=True, slots=True)
class ImportReport:
    keys: tuple[str, ...]
    skipped_env: tuple[str, ...]
    skipped_existing: tuple[str, ...]


def _read_env_file(path: Path) -> dict[str, str]:
    """只认 KEY=value / export KEY=value；导入是冷路径，不追求复用运行时解析。"""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = LINE_RE.match(line)
        if match is None:
            continue
        raw = match.group(2).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
            raw = raw[1:-1]
        values[match.group(1)] = raw
    return values


def _llm_keys(values: dict[str, str]) -> set[str]:
    keys: set[str] = {MODEL_CHAIN_KEY}
    for name in discover_provider_names(values):
        url, api_key, models = keys_of(name)
        keys.update({url, api_key, models})
        keys.add(f"LLM_{name.upper()}_{_LLM_TIMEOUT_SUFFIX}")
    return keys


def _validate_import(values: dict[str, str]) -> None:
    fields = {field.key for field in FIELDS}
    for key, value in values.items():
        if key in fields:
            validate_value(key, value)
        elif key == MODEL_CHAIN_KEY:
            parse_model_chain(value)
        elif key.endswith("_BASE_URL"):
            validate_base_url(value)
        elif key.endswith("_MODELS"):
            parse_model_entries(value)


def collect_import_keys(values: dict[str, str]) -> dict[str, str]:
    wanted = {field.key for field in FIELDS} | _llm_keys(values)
    return {key: value for key, value in values.items() if key in wanted}


async def import_env(*, dry_run: bool, overwrite: bool) -> ImportReport:
    values = _read_env_file(Path(ENV_FILE))
    wanted = collect_import_keys(values)
    _validate_import(wanted)
    secret_keys = {field.key for field in FIELDS if field.secret}
    secret_keys |= {
        key for key in wanted if key.startswith("LLM_") and key.endswith("_API_KEY")
    }
    skipped_env = tuple(sorted(key for key in wanted if key in os.environ))
    to_write = {key: value for key, value in wanted.items() if key not in os.environ}

    async with get_session_factory()() as session:
        existing = await store.read_rows(session)
    if not overwrite:
        to_write = {key: value for key, value in to_write.items() if key not in existing}

    if not dry_run and to_write:
        async with get_session_factory()() as session:
            await store.write(session, to_write, secret_keys=secret_keys, actor=_ACTOR)
        await get_resolver().refresh(force=True)

    return ImportReport(
        keys=tuple(sorted(wanted)),
        skipped_env=skipped_env,
        skipped_existing=tuple(sorted(set(wanted) & set(existing) - set(to_write))),
    )


async def export_env(path: str, *, include_secrets: bool) -> int:
    async with get_session_factory()() as session:
        rows = await store.read_rows(session)
    lines: list[str] = []
    for key, item in sorted(rows.items()):
        if item.is_secret and not include_secrets:
            lines.append(f"# {key}=<masked>")
        else:
            lines.append(f"{key}={item.value}")
    target = Path(path)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if include_secrets:
        target.chmod(0o600)
    return len(lines)


def gen_key() -> str:
    return __import__("base64").b64encode(secrets.token_bytes(32)).decode("ascii")
```

注意：`store.write` 内部完成加密，CLI 不直接调用 `encrypt_secret`。

- [ ] **Step 4: 注册 CLI**

在 `api/src/cli.py` 的 `main` 里：

```python
    p_config = sub.add_parser("config", help="运行时配置：导入 .env / 导出 / 生成主密钥")
    config_sub = p_config.add_subparsers(dest="config_action", required=True)

    p_import = config_sub.add_parser("import-env", help="把 .env 中的运行时配置导入数据库")
    p_import.add_argument("--dry-run", action="store_true")
    p_import.add_argument("--overwrite", action="store_true")
    p_import.set_defaults(func=_cmd_config_import_env)

    p_export = config_sub.add_parser("export-env", help="导出数据库配置到文件（默认脱敏）")
    p_export.add_argument("--out", required=True)
    p_export.add_argument("--include-secrets", action="store_true")
    p_export.set_defaults(func=_cmd_config_export_env)

    p_gen = config_sub.add_parser("gen-key", help="生成 32 字节 base64 主密钥")
    p_gen.set_defaults(func=_cmd_config_gen_key)
```

实现三个 `_cmd_*`（async 用 `asyncio.run`），导入成功后调用 `get_resolver().refresh(force=True)`。

- [ ] **Step 5: 跑测试**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_runtime_config_cli.py -v`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add api/src/runtime_config_cli.py api/src/cli.py api/tests/test_runtime_config_cli.py
git commit -m "feat(config): 新增运行时配置导入导出命令"
```

---

### Task 9: Doctor、前端文案与全量验证

**Files:**
- Modify: `api/src/api/diagnostics.py`（新增 `_check_runtime_settings` 并挂进 `run_doctor`）
- Modify: `api/src/modules/model_driver/schema.py`（`source` 描述）
- Modify: `api/src/modules/llm_config/schema.py`（`source` 默认值与描述）
- Modify: `studio/src/pages/ops/RuntimeConfigSection.tsx`
- Modify: `studio/src/pages/llm/LlmConfigPage.tsx:416-424`
- Modify: `studio/src/pages/ops/RuntimeConfigSection.test.tsx`、`studio/src/pages/ops/OpsPage.test.tsx`、`studio/src/pages/llm/LlmConfigPage.test.tsx`
- Generated: `api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`、`studio/src/shared/api/permissions.ts`

**Interfaces:**
- Consumes: `store.read_rows`、`store.read_revision`、`get_settings().config_secret_key`、`source.read_file_values`

- [ ] **Step 1: 写 doctor 检查**

```python
async def _check_runtime_settings(report: DoctorReport) -> None:
    from core.config import get_settings
    from db.session import get_session_factory
    from infra.runtime_settings import store
    from infra.runtime_settings.crypto import SecretKeyMissing

    try:
        async with get_session_factory()() as session:
            revision = await store.read_revision(session)
            rows = await store.read_rows(session)
    except SecretKeyMissing as exc:
        report.add("runtime.config", "FAIL", f"密钥配置无法解密：{exc}")
        return
    except Exception as exc:  # noqa: BLE001
        report.add("runtime.config", "FAIL", f"读取失败：{type(exc).__name__}: {exc}")
        return

    report.add("runtime.config", "PASS", f"revision {revision}，共 {len(rows)} 项")
```

挂进 `run_doctor`：`await _check_runtime_settings(report)`。

> `.env` 残留键的提示放在**模块自检**里（`api/` 不许 import 业务模块）：
> `model_driver.health` 检查运维页清单里的键，`llm_config` 新增 `health.py`
> 检查 `LLM_<NAME>_*`。两处都用 `WARN`，过渡期不硬失败。
>
> 落地时这两条都分成了两档（终审修复）：`.env` 里有、库里**没有**行 → 「尚未导入，
> 清理前先跑 `app config import-env`」；库里**已有**行才报「可清理」。下面的片段是
> 初版思路，**以代码为准**。

`modules/model_driver/health.py` 追加：

```python
def _report_migrated_env_keys(report: DoctorReportLike) -> None:
    from core.config import ENV_FILE
    from infra.llm.providers.source import LINE_RE
    from modules.model_driver.runtime_config import FIELDS

    path = __import__("pathlib").Path(ENV_FILE)
    if not path.exists():
        return
    present = {
        match.group(1)
        for match in (LINE_RE.match(line) for line in path.read_text(encoding="utf-8").splitlines())
        if match is not None
    }
    leftover = sorted({field.key for field in FIELDS} & present)
    if leftover:
        report.add(
            "model_driver.env_leftover",
            "WARN",
            "这些配置已迁移到数据库，但 .env 里还留着（可清理）："
            + "、".join(leftover),
        )
```

并在 `check()` 末尾调用 `_report_migrated_env_keys(report)`。

新增 `modules/llm_config/health.py`：

```python
"""LLM 配置模块自检：.env 是否残留已迁移的 LLM_<NAME>_* 键。"""

from __future__ import annotations

from pathlib import Path

from api.module import DoctorReportLike
from core.config import ENV_FILE
from infra.llm.providers.source import LINE_RE


async def check(report: DoctorReportLike) -> None:
    path = Path(ENV_FILE)
    if not path.exists():
        return
    keys = {
        match.group(1)
        for match in (LINE_RE.match(line) for line in path.read_text(encoding="utf-8").splitlines())
        if match is not None and match.group(1).startswith("LLM_")
    }
    if keys:
        report.add(
            "llm_config.env_leftover",
            "WARN",
            "这些 LLM 配置已迁移到数据库，但 .env 里还留着（可清理）："
            + "、".join(sorted(keys)),
        )
```

`modules/llm_config/__init__.py` 的 `ModuleSpec` 增加 `doctor=check`（import 自 `modules.llm_config.health`）。

- [ ] **Step 2: 前端文案**

`RuntimeConfigSection.tsx`：

```tsx
          <p className="mt-0.5 text-micro text-ink-mute">
            数据库 · 保存后约 1–2 秒全副本生效
          </p>
```

组件顶部注释把「改 .env」改为「改数据库中的加密配置」。

`LlmConfigPage.tsx:416` 的来源映射改为：

```tsx
          <dd className="text-ink">{provider.source === 'environment'
              ? '环境变量'
              : provider.source === 'database'
                ? '数据库'
                : '未配置'}</dd>
```

`LlmConfigPage.tsx:424` 文案：

```tsx
          模型映射配置有误：{provider.configError}。点「编辑」重新填写即可覆盖这份无效配置。
```

后端描述同步：

- `model_driver/schema.py` 的 `ConfigItemOut.source` 注释改为
  `environment = 进程环境变量；database = 配置库；default = 默认值`；
- `llm_config/schema.py` 的 `LlmProviderOut.source` 默认值改为 `"default"`，注释同上。

- [ ] **Step 3: 更新前端测试 fixture 与断言**

`RuntimeConfigSection.test.tsx`、`LlmConfigPage.test.tsx` 中的 `source: 'env_file'` 改为 `source: 'database'`；若有「保存即生效，不用重启」的断言，改为「保存后约 1–2 秒全副本生效」。`OpsPage.test.tsx` 的 `envFile` mock 可保留（字段仍返回）。

- [ ] **Step 4: 重新生成契约并跑全量验证**

```bash
cd api && .venv/Scripts/app.exe export-openapi
cd api && .venv/Scripts/python.exe -m pytest -q
cd api && .venv/Scripts/ruff.exe check src tests migrations scripts
cd api && .venv/Scripts/python.exe -m mypy --platform win32 src
cd api && .venv/Scripts/app.exe export-openapi --check
cd studio && npm run verify
```

Expected: 全部通过；`export-openapi --check` 四份生成物无变化。

- [ ] **Step 5: 提交**

```bash
git add api/src/api/diagnostics.py studio/src/pages/ops studio/src/pages/llm api/docs studio/src/shared/api
git commit -m "feat(config): 运行时配置自检与页面文案，契约同步"
```

---

## 发布执行清单（实现完成后执行，不写入提交）

1. `app config gen-key` 生成主密钥，注入所有副本的 `CONFIG_SECRET_KEY`；旧 `.env` 不动。
2. `alembic upgrade head`；`app config import-env --dry-run` 复核后正式导入。
3. 滚动上线；发布窗口内冻结配置修改。
4. 验收：掩码/指纹与导入前一致、供应商连通测试通过、`app doctor` 通过。
5. 验收后清理 `.env` 中已迁移的键（**发布必做步骤，不是可选项**）。
   - 清理方式：**删掉整行**，不要把值清空——`KEY=` 在自检里仍算「`.env` 里还留着」，
     下一个人照着补值时还会以为它生效。
   - 保留（不迁移，运行时仍从这里 / 环境变量读）：`DB_URL`、`STORAGE_*`、`ARCHIVE_*`、
     `CONFIG_SECRET_KEY`、`LLM_ALLOWED_HOSTS`、`NODE_BINARY`，以及驱动调优参数
     `AGNES` / `GRSAI` / `BAILIAN` / `IMAGE_ASSET` / `LIBRARY_INGEST` 的
     `*_TIMEOUT_SEC` / `*_MODEL` / `*_MAX_BYTES`。
   - 优先级与兜底：**进程环境变量 > 数据库 > `.env` > 代码默认值**。已迁移的键在库里
     有行时数据库胜出（resolver 覆盖值作为构造参数，高于 dotenv）；库里**没有**行时会
     回落到 `.env` 里那份，所以 `.env` 只是清理完成前的**最低优先级兜底**。留着它的
     代价是误导（改它「看起来」生效）与「库里删了行、旧值悄悄回来」，这也是清理必须做
     的原因。自检会把两种残留分开报：库里没有行的报「尚未导入，清理前先跑
     `app config import-env`」，库里已有行的才报「可清理」。
6. 回滚：清理前直接回滚镜像；清理后用 `app config export-env --include-secrets` 还原。

## Self-Review 记录

- Spec 覆盖：加密（Task 1）、表与迁移（Task 2）、store/revision（Task 3）、resolver 与多副本轮询（Task 4）、运维页（Task 5）、LLM 读写（Task 6–7）、导入/导出/回滚（Task 8）、自检/前端/契约（Task 9）。
- 类型一致性：`store.write` 的参数与调用点在 Task 5/7/8 一致；`effective` 返回值统一为 `(value, source)`；`source` 取值统一为 `environment/database/default`。
- 已知取舍：`LLM_<NAME>_TIMEOUT_SEC` 也随导入进入数据库（页面不可编辑），避免迁移后超时静默回落到默认 120 秒；`LLM_ALLOWED_HOSTS` 保持环境变量。