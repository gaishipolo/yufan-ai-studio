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
        value = decrypt_secret(row.key, row.value) if row.is_secret else row.value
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
            await session.execute(delete(RuntimeSetting).where(RuntimeSetting.key.in_(removed)))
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
