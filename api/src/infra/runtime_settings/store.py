"""runtime_settings 的持久化：加密、单事务写入、revision CAS。

写入与 revision 在**同一个事务**。`app_meta.set_json` 的冲突只有一条路径：
版本号对不上（`expected_version` 不符）时**不抛异常**，直接返回 `False`，
会话仍然脏，本轮 upsert 还挂在事务里。

（早先的 `set_json` 靠捕获 ORM 乐观锁的 `StaleDataError` 发现冲突，代价是要把
整个会话回滚掉；它现在改成一条带谓词的 UPDATE，冲突只是「命中 0 行」。）

所以 `write` 的重试单位是「整笔写入」而不是「只重试 revision」：冲突时上一轮的
upsert / delete 还挂在事务里，下一轮会重做一遍（幂等：同样的值 upsert、同样的键
delete）；重试用尽时先 `rollback()` 再抛 `RuntimeConflict`，绝不把半截写入留给
调用方 commit。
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
from infra.runtime_settings.crypto import SecretKeyMissing, decrypt_secret, encrypt_secret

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


def _decrypt_row(row: RuntimeSetting) -> str:
    """解密一行；失败时点名是哪个键。

    键名不是秘密，而「整份快照加载失败」的日志里只有一句畸形密文的报错时，运维
    得靠猜是哪一行被手改过。密文与明文都不进这条消息。

    缺主密钥是**整表**的条件（每一行都解不开），照原样抛 `SecretKeyMissing`：
    调用方按它分流到「去配 `CONFIG_SECRET_KEY`」，套上键名只会误导。
    """
    try:
        return decrypt_secret(row.key, row.value)
    except SecretKeyMissing:
        raise
    except Exception as exc:
        raise ValueError(f"{row.key} 解密失败：{exc}") from exc


async def read_rows(session: AsyncSession) -> dict[str, StoredSetting]:
    rows = (await session.scalars(select(RuntimeSetting))).all()
    result: dict[str, StoredSetting] = {}
    for row in rows:
        value = _decrypt_row(row) if row.is_secret else row.value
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


def _upsert(
    values: Mapping[str, str],
    secret_keys: set[str],
    actor: str,
    *,
    overwrite: bool = True,
):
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
        if overwrite:
            statement = statement.on_conflict_do_update(
                index_elements=[RuntimeSetting.key],
                set_={
                    "value": value,
                    "is_secret": key in secret_keys,
                    "updated_by": actor,
                    "updated_at": now,
                },
            )
        else:
            # **「已存在则跳过」要下推到 SQL 才谈得上原子**。
            # 「先读库里有没有这个键 → 再决定写不写」中间有窗口：窗口里页面
            # 改了同一个键，`.env` 的值就会把它盖回去 —— 用户刚在页面上改的
            # 配置被一次发布悄悄改回去。
            statement = statement.on_conflict_do_nothing(
                index_elements=[RuntimeSetting.key]
            )
        # RETURNING 告诉我们**真的写进去**了哪些键（`DO NOTHING` 命中时没有返回）。
        yield key, statement.returning(RuntimeSetting.key)


async def _reject_secret_downgrade(
    session: AsyncSession, values: Mapping[str, str], secret_keys: set[str]
) -> None:
    """拒绝把已按密钥落库的键改写成明文。

    `is_secret` 由调用方声明，store 无从推断；一把**忘了传 `secret_keys`** 的调用
    会把 `v1:` 密文覆盖成明文——没有报错、没有日志，凭据就这么静默泄漏了。
    所以这里宁可直接拒绝（`ValueError`，一个字都不落库），也不替调用方猜本意。

    「密文 → 密文」和「明文 → 密文」都是允许的，只有「密文 → 明文」是错的。
    """
    if not values:
        return
    rows = await session.scalars(
        select(RuntimeSetting.key).where(
            RuntimeSetting.key.in_(list(values)),
            RuntimeSetting.is_secret.is_(True),
        )
    )
    offenders = sorted(set(rows) - secret_keys)
    if offenders:
        raise ValueError("这些键是密钥，写入时必须标记为密钥：" + "、".join(offenders))


async def write(
    session: AsyncSession,
    values: Mapping[str, str],
    *,
    secret_keys: set[str],
    actor: str,
    removals: Iterable[str] = (),
    overwrite_existing: bool = True,
) -> tuple[str, ...]:
    """写入 / 删除若干键并推进 revision，返回「真的写了的键 + 删了的键」。

    三条不变量：

    - **removals 优先**：同一个键既在 `values` 又在 `removals` 时按删除处理——
      不 upsert，也不出现在返回值里（它确实没被写）；
    - **密钥不可降级**：库里已是 `is_secret` 的键这次必须仍在 `secret_keys` 里，
      否则 `ValueError` 且什么都不写（见 `_reject_secret_downgrade`）；
    - **全成或全不写**：upsert / 删除 / revision 在同一事务，重试用尽时先回滚
      再抛 `RuntimeConflict`。

    `overwrite_existing=False` 时**已存在的键不覆盖**（`ON CONFLICT DO NOTHING`）：
    判定在 SQL 里，不在「先读后写」里 —— 后者有窗口，窗口里页面改过的值会被
    这次写入盖回去。返回值只含**真的写进去**的键。
    """
    removed = tuple(dict.fromkeys(removals))
    written = {key: value for key, value in values.items() if key not in removed}
    await _reject_secret_downgrade(session, written, secret_keys)
    stored = {
        key: (encrypt_secret(key, value) if key in secret_keys else value)
        for key, value in written.items()
    }
    # 重试时 upsert 会重放：DO NOTHING 写入在第一轮已命中，第二轮同一事务里
    # 会变成冲突命中 0 行。已写过的键必须跨轮累计，否则会被误判成「没有变化」
    # 提交后不推进 revision，调用方也看不到真正写入的键（2026-12-27 审查 P2-4）。
    written_once: list[str] = []
    for _ in range(WRITE_RETRIES):
        for _key, statement in _upsert(
            stored, secret_keys, actor, overwrite=overwrite_existing
        ):
            result = await session.execute(statement)
            for row in result.scalars().all():
                key = str(row)
                if key not in written_once:
                    written_once.append(key)
        if removed:
            await session.execute(delete(RuntimeSetting).where(RuntimeSetting.key.in_(removed)))
        if not written_once and not removed:
            # 一个键都没写进去：没有变化就不推进 revision —— 别让各副本白轮询一轮。
            await session.commit()
            return ()
        if await _bump_revision(session, actor):
            await session.commit()
            return tuple(dict.fromkeys([*written_once, *removed]))
        # 本轮没 bump 成功：revision 的 CAS 命中 0 行（别人抢先改了）。会话仍然脏，
        # 上一轮的 upsert / delete 还挂在事务里 —— 直接进入下一轮（下一轮会重新
        # 执行这些 upsert / delete，都是幂等的），失败到底由下面的 rollback 兜底。
    await session.rollback()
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
