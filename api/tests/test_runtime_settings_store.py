"""store：加密落库、revision、删除与重复写入。"""

from __future__ import annotations

import pytest
from sqlalchemy import delete
from sqlalchemy import select as sa_select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.crypto import SecretKeyMissing, decrypt_secret
from infra.runtime_settings.store import (
    RuntimeConflict,
    read_revision,
    read_rows,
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


async def _raw_row(key: str) -> tuple[str, bool] | None:
    """绕过 `read_rows` 直接取落库原文（要看 `v1:` 前缀与 `is_secret`）。"""
    async with get_session_factory()() as session:
        row = (
            await session.scalars(sa_select(RuntimeSetting).where(RuntimeSetting.key == key))
        ).first()
        return None if row is None else (row.value, row.is_secret)


def test_secret_is_encrypted_at_rest(monkeypatch: pytest.MonkeyPatch) -> None:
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
                    sa_select(RuntimeSetting).where(RuntimeSetting.key == "GRSAI_API_KEY")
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


async def test_secret_downgrade_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """忘了传 `secret_keys` 的写入必须被拒，不能把密文改写成明文。

    这是「静默凭据泄漏」那道闸门：`is_secret` 由调用方声明，写错一次就意味着
    磁盘上凭空多了一份明文 API key，而现场没有任何报错。
    """
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")

    async with get_session_factory()() as session:
        await write(session, {"GRSAI_API_KEY": "sk-1"}, secret_keys={"GRSAI_API_KEY"}, actor="t")

    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="密钥"):
            await write(session, {"GRSAI_API_KEY": "sk-1"}, secret_keys=set(), actor="t")

    stored = await _raw_row("GRSAI_API_KEY")
    assert stored is not None
    ciphertext, is_secret = stored
    assert is_secret is True
    assert ciphertext.startswith("v1:")
    assert decrypt_secret("GRSAI_API_KEY", ciphertext) == "sk-1"


async def test_exhausted_retries_roll_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """CAS 连续失败：抛 `RuntimeConflict` 之前先回滚，不留半截写入。

    不留回滚的话，本次的 upsert 会挂在会话里等调用方 commit——
    接口报 409，数据却落了库，这比报错本身更难收拾。
    """
    from infra.runtime_settings import store

    attempts: list[int] = []

    async def _always_conflict(session: AsyncSession, actor: str) -> bool:
        attempts.append(1)
        return False

    monkeypatch.setattr(store, "_bump_revision", _always_conflict)

    async with get_session_factory()() as session:
        with pytest.raises(RuntimeConflict):
            await write(session, {"AGNES_BASE_URL": "https://a"}, secret_keys=set(), actor="t")
        # 已经回滚过：会话可继续使用，不处于「必须回滚」状态
        rows_after = await read_rows(session)

    assert len(attempts) == store.WRITE_RETRIES
    assert "AGNES_BASE_URL" not in rows_after

    async with get_session_factory()() as session:
        assert "AGNES_BASE_URL" not in await read_rows(session)


async def test_conflict_then_replay_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """首次 CAS 失败、第二次成功：写入与 revision 都要落库，且 revision 只 +1。"""
    from infra.runtime_settings import store

    real_bump = store._bump_revision
    attempts: list[int] = []

    async def _fail_once(session: AsyncSession, actor: str) -> bool:
        attempts.append(1)
        if len(attempts) == 1:
            return False
        return await real_bump(session, actor)

    monkeypatch.setattr(store, "_bump_revision", _fail_once)

    async with get_session_factory()() as session:
        base = await read_revision(session)
        await write(session, {"AGNES_BASE_URL": "https://a"}, secret_keys=set(), actor="t")
        assert await read_revision(session) == base + 1

    assert len(attempts) == 2

    async with get_session_factory()() as session:
        rows = await read_rows(session)
    assert rows["AGNES_BASE_URL"].value == "https://a"


async def test_no_overwrite_conflict_replay_bumps_revision_and_returns_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """不覆盖写入遇 CAS 冲突重放：已插入的行不能变成「空写入」而不推进 revision。"""
    from infra.runtime_settings import store

    real_bump = store._bump_revision
    attempts: list[int] = []

    async def _fail_once(session: AsyncSession, actor: str) -> bool:
        attempts.append(1)
        if len(attempts) == 1:
            return False
        return await real_bump(session, actor)

    monkeypatch.setattr(store, "_bump_revision", _fail_once)

    async with get_session_factory()() as session:
        base = await read_revision(session)
        written = await write(
            session,
            {"AGNES_BASE_URL": "https://a"},
            secret_keys=set(),
            actor="t",
            overwrite_existing=False,
        )
        assert written == ("AGNES_BASE_URL",)
        assert await read_revision(session) == base + 1

    assert len(attempts) == 2
    async with get_session_factory()() as session:
        rows = await read_rows(session)
    assert rows["AGNES_BASE_URL"].value == "https://a"


async def test_missing_master_key_aborts_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """没有主密钥时密钥写入必须失败（而不是降级成明文），且什么都不落库。"""
    monkeypatch.setattr(get_settings(), "config_secret_key", "")

    async with get_session_factory()() as session:
        with pytest.raises(SecretKeyMissing):
            await write(
                session, {"AGNES_API_KEY": "sk-1"}, secret_keys={"AGNES_API_KEY"}, actor="t"
            )

    async with get_session_factory()() as session:
        assert await read_rows(session) == {}


async def test_removal_only_write_bumps_revision() -> None:
    """只删不写的提交同样是一次变更：revision 必须 +1，否则其它副本不会重载。"""
    async with get_session_factory()() as session:
        await write(session, {"AGNES_BASE_URL": "https://a"}, secret_keys=set(), actor="t")
        base = await read_revision(session)
        written = await write(
            session, {}, secret_keys=set(), actor="t", removals=["AGNES_BASE_URL"]
        )
        assert written == ("AGNES_BASE_URL",)
        assert await read_revision(session) == base + 1
        assert "AGNES_BASE_URL" not in await read_rows(session)


async def test_removal_wins_over_value() -> None:
    """同一个键既写又删：按删除处理，不 upsert、也不重复出现在返回值里。"""
    async with get_session_factory()() as session:
        await write(session, {"AGNES_BASE_URL": "https://a"}, secret_keys=set(), actor="t")
        written = await write(
            session,
            {"AGNES_BASE_URL": "https://b"},
            secret_keys=set(),
            actor="t",
            removals=["AGNES_BASE_URL"],
        )
        assert written == ("AGNES_BASE_URL",)
        assert "AGNES_BASE_URL" not in await read_rows(session)
