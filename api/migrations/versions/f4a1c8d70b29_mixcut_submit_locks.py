"""混剪提交容量锁（串行化同一 owner 的在途容量校验）。

`mixcut_submit_locks` 每 owner 一行，无业务字段、无时间戳：
`_assert_render_capacity` 先 `INSERT ... ON CONFLICT DO NOTHING` 确保行存在，
再 `SELECT ... FOR UPDATE` 把它锁住，之后才做「在途渲染单数」的 count。
并发提交因此排队，第二个事务拿到锁时能看到第一个已提交的 rendering 单，
不会再超卖单人在途上限。

PG 才执行真正的行锁；SQLite 忽略 `FOR UPDATE`（与 `mixcut/service.py`
投影行锁同口径），测试里只做顺序回归。迁移只加表、可逆；锁行按 owner
首次提交时创建，不需要回填。

Revision ID: f4a1c8d70b29
Revises: e7b3c9d41a52
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4a1c8d70b29"
down_revision: str | Sequence[str] | None = "e7b3c9d41a52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mixcut_submit_locks",
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", name="pk_mixcut_submit_locks"),
    )


def downgrade() -> None:
    op.drop_table("mixcut_submit_locks")
