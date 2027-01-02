"""业务编号序列：事务内取号（K-0001 / Q0001 …）。

同一序列的并发请求靠行锁串行取号（PostgreSQL 生效；SQLite 测试环境忽略 FOR UPDATE）。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from modules.teardown.models import TeardownObjectSequence


async def next_object_code(session: AsyncSession, kind: str) -> str:
    """按序列类型取下一个编号：K → K-0001，其余 → Q0001（不提交事务，由调用方提交）。"""
    row = await session.get(TeardownObjectSequence, kind, with_for_update=True)
    if row is None:
        row = TeardownObjectSequence(kind=kind, next_value=1)
        session.add(row)
        await session.flush()
    value = int(row.next_value or 1)
    row.next_value = value + 1
    await session.flush()
    if kind == "K":
        return f"K-{value:04d}"
    return f"{kind}{value:04d}"
