"""Phase 12：AI 洞察对话删除（连带消息与已存洞察）。"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownAgentInsight,
    TeardownAgentMessage,
    TeardownAgentThread,
)

PREFIX = "p12-test-"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            thread_ids = list(
                await session.scalars(
                    select(TeardownAgentThread.id).where(
                        TeardownAgentThread.title.like(PREFIX + "%")
                    )
                )
            )
            if thread_ids:
                await session.execute(
                    delete(TeardownAgentMessage).where(
                        TeardownAgentMessage.thread_id.in_(thread_ids)
                    )
                )
                await session.execute(
                    delete(TeardownAgentInsight).where(
                        TeardownAgentInsight.thread_id.in_(thread_ids)
                    )
                )
                await session.execute(
                    delete(TeardownAgentThread).where(TeardownAgentThread.id.in_(thread_ids))
                )
            await session.commit()

    _run(run())


@pytest.fixture(autouse=True)
def _clean_phase12():
    _wipe()
    yield
    _wipe()


def _seed_thread() -> str:
    thread_id = uuid.uuid4().hex
    message_id = uuid.uuid4().hex

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownAgentThread(
                    id=thread_id,
                    title=PREFIX + "待删除对话",
                    scope_product_id="",
                    scope_competitor_id="",
                    scope_ownership_kind="",
                    scope_item_ids=[],
                )
            )
            session.add(
                TeardownAgentMessage(
                    id=message_id,
                    thread_id=thread_id,
                    turn_index=1,
                    question="问题",
                    answer="回答",
                    status="succeeded",
                    cards=[],
                    bad_cites=[],
                    warnings=[],
                    steps=[],
                )
            )
            session.add(
                TeardownAgentInsight(
                    id=uuid.uuid4().hex,
                    thread_id=thread_id,
                    message_id=message_id,
                    title=PREFIX + "已存洞察",
                    content="回答",
                    cards=[],
                    scope_product_id="",
                    scope_competitor_id="",
                    scope_ownership_kind="",
                    scope_item_ids=[],
                )
            )
            await session.commit()

    _run(run())
    return thread_id


def _counts(thread_id: str) -> tuple[int, int, int]:
    async def run() -> tuple[int, int, int]:
        async with get_session_factory()() as session:
            threads = len(
                list(
                    await session.scalars(
                        select(TeardownAgentThread.id).where(TeardownAgentThread.id == thread_id)
                    )
                )
            )
            messages = len(
                list(
                    await session.scalars(
                        select(TeardownAgentMessage.id).where(
                            TeardownAgentMessage.thread_id == thread_id
                        )
                    )
                )
            )
            saved = len(
                list(
                    await session.scalars(
                        select(TeardownAgentInsight.id).where(
                            TeardownAgentInsight.thread_id == thread_id
                        )
                    )
                )
            )
            return threads, messages, saved

    return _run(run())


def _admin_headers(client: TestClient) -> dict[str, str]:
    login = client.post(
        "/api/v1/identity/login", json={"username": "admin", "password": "admin@12345"}
    )
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["data"]["accessToken"]}


def test_delete_agent_thread_cascades_and_404(client: TestClient, api: str) -> None:
    thread_id = _seed_thread()
    assert _counts(thread_id) == (1, 1, 1)

    url = api + f"/teardown/insights/threads/{thread_id}"
    # 无分析权限的只读账号不能删
    from library_support import make_user

    _user, read_headers = make_user(client, _admin_headers(client), ["teardown:read"])
    denied = client.delete(url, headers=read_headers)
    assert denied.status_code == 403
    assert _counts(thread_id) == (1, 1, 1)

    deleted = client.delete(url)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"ok": True}
    assert _counts(thread_id) == (0, 0, 0)

    # 再删同一条 404
    again = client.delete(url)
    assert again.status_code == 404
