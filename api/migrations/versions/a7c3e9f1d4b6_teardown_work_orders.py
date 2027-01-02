"""制作单（V9.2 05）：制作单 W 与段位派发表。

Revision ID: a7c3e9f1d4b6
Revises: f4d2b8c6a1e3
Create Date: 2027-01-02

- 新建 teardown_work_orders（W 主表：绑定脚本版本、Q/P 单、下单编导、交期、备注、状态）；
- 新建 teardown_work_order_segments（段位派发：做法/执行人/交期/状态/引用资产库素材/备注）；
- 不修改既有表，不删数据；W 编号复用 teardown_object_sequences（kind=W → W0001）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9f1d4b6"
down_revision: str | Sequence[str] | None = "f4d2b8c6a1e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(name))


def upgrade() -> None:
    op.create_table(
        "teardown_work_orders",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("q_id", sa.String(length=32), nullable=False),
        sa.Column("p_id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("due_at", sa.String(length=10), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_work_orders")),
        sa.UniqueConstraint("code", name="uq_teardown_work_orders_code"),
    )
    op.create_index(
        op.f("ix_teardown_work_orders_created_at"),
        "teardown_work_orders",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_work_orders_script"),
        "teardown_work_orders",
        ["script_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_work_orders_status"),
        "teardown_work_orders",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_work_orders_version"),
        "teardown_work_orders",
        ["version_id"],
        unique=False,
    )
    op.create_index(
        "uq_teardown_work_orders_active_version",
        "teardown_work_orders",
        ["version_id"],
        unique=True,
        sqlite_where=sa.text("status != 'cancelled'"),
        postgresql_where=sa.text("status != 'cancelled'"),
    )
    op.create_table(
        "teardown_work_order_segments",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=False),
        sa.Column("segment_key", sa.String(length=8), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("assignee_id", sa.String(length=80), nullable=False),
        sa.Column("due_at", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("material_id", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_work_order_segments")),
    )
    op.create_index(
        op.f("ix_teardown_work_order_segments_created_at"),
        "teardown_work_order_segments",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_work_order_segments_order"),
        "teardown_work_order_segments",
        ["work_order_id"],
        unique=False,
    )


def downgrade() -> None:
    for table_name in ("teardown_work_order_segments", "teardown_work_orders"):
        if _has_table(table_name):
            op.drop_table(table_name)
