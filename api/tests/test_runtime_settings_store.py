"""store：加密落库、revision、删除与重复写入。"""

from __future__ import annotations

import pytest
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings.store import (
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
