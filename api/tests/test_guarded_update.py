"""带终态谓词的 UPDATE 原语（`db/guarded_update.py`）。

**为什么值得单独测**：终态保护是这个仓库里最容易写错的形状 ——
「读出来 → 在 Python 里判 → 再写回去」读起来一样，实际会在判与写之间的那段空隙里
被另一个会话提交的终态盖掉。这条原语把谓词塞进同一条 SQL，正确性交给数据库。

但这条原语**没有任何业务用例直接断言**「终态没被覆盖」：
业务用例只关心自己那条任务的状态流转，没有一条会因为「谓词写错了」而红。
原语本身一旦被改坏（例如把 `not_in` 写成 `in`），整场测试照样全绿。
"""

from __future__ import annotations

import pytest
from sqlalchemy import delete, select

from db.guarded_update import update_unless_terminal, update_with_predicate
from db.session import get_session_factory
from modules.task.models import VideoTask

TERMINAL = ("completed", "failed", "canceled")


@pytest.fixture
async def task_row():
    """造一条「在途」的任务行，退出时删掉。

    为什么自己造而不是用演示数据：演示数据的状态是 seed 定死的，改不动；
    这个原语要测的恰恰是「状态对不对决定写不写」。
    """
    async with get_session_factory()() as session:
        row = VideoTask(
            title="终态守卫",
            prompt="测试画面",
            model="测试",
            model_id="seedance-2.5",
            status="running",
            progress=30,
            output_url="videos/guard.mp4",
            author_id="guard-owner",
            author_name="测试用户",
            downloadable=True,
        )
        session.add(row)
        await session.commit()
        row_id = row.id
        try:
            yield session, row_id
        finally:
            await session.rollback()
            await session.execute(delete(VideoTask).where(VideoTask.id == row_id))
            await session.commit()


async def _read(session, row_id) -> tuple[str, int]:
    """直接查列，绕开 ORM 的身份映射：这里要拿的是**数据库里**的值，
    不是这次会话里那个可能已经过期的对象。"""
    result = await session.execute(
        select(VideoTask.status, VideoTask.submit_attempts).where(VideoTask.id == row_id)
    )
    return result.one()


async def test_unless_terminal_writes_a_running_row(task_row):
    session, row_id = task_row

    written = await update_unless_terminal(
        session, VideoTask, row_id, TERMINAL, {"status": "completed"}
    )

    assert written is True
    status, _ = await _read(session, row_id)
    assert status == "completed"


@pytest.mark.parametrize("terminal", ["completed", "failed", "canceled"])
async def test_unless_terminal_refuses_to_overwrite_a_terminal_row(task_row, terminal):
    """核心守卫：已经是终态的行，**不许**被改回在途。"""
    session, row_id = task_row
    await update_unless_terminal(session, VideoTask, row_id, TERMINAL, {"status": terminal})

    written = await update_unless_terminal(
        session, VideoTask, row_id, TERMINAL, {"status": "running"}
    )

    assert written is False
    status, _ = await _read(session, row_id)
    assert status == terminal


async def test_unless_terminal_writes_nothing_for_a_missing_row(task_row):
    session, _ = task_row

    written = await update_unless_terminal(
        session, VideoTask, "no-such-id", TERMINAL, {"status": "completed"}
    )

    assert written is False


async def test_with_predicate_applies_the_extra_condition(task_row):
    """终态保护只是它的特例：提交抢占要的是另一个谓词（submit_attempts = 0）。"""
    session, row_id = task_row

    # 谓词不满足（新建行的 submit_attempts 是 0，不是 1）→ 不写
    assert (
        await update_with_predicate(
            session,
            VideoTask,
            row_id,
            {"status": "running"},
            VideoTask.submit_attempts == 1,
        )
        is False
    )

    # 谓词满足 → 写
    assert (
        await update_with_predicate(
            session,
            VideoTask,
            row_id,
            {"status": "completed"},
            VideoTask.submit_attempts == 0,
        )
        is True
    )
    status, _ = await _read(session, row_id)
    assert status == "completed"


async def test_with_predicate_supports_sql_expressions(task_row):
    """自增要留在同一条 SQL 里。

    「读出来 → 加一 → 写回去」在并发下会丢更新：两个会话读到同一个值，
    各写各的，最后只加了一次。这条用例锁住「表达式由数据库算」这件事。
    """
    session, row_id = task_row

    assert (
        await update_with_predicate(
            session,
            VideoTask,
            row_id,
            {"submit_attempts": VideoTask.submit_attempts + 1},
        )
        is True
    )

    _, attempts = await _read(session, row_id)
    assert attempts == 1
