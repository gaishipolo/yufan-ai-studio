"""teardown：同款脚本异步生成状态字段。

Revision ID: 3a7c9d1e5b82
Revises: 7e0b5c3a9d21
Create Date: 2026-12-16 11:40:00

纯新增：teardown_scripts 增加 status / error_message / finished_at；存量草稿默认 succeeded。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "3a7c9d1e5b82"
down_revision: str | Sequence[str] | None = "7e0b5c3a9d21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("teardown_scripts", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="succeeded",
            )
        )
        batch_op.add_column(
            sa.Column(
                "error_message",
                sa.String(length=300),
                nullable=False,
                server_default="",
            )
        )
        batch_op.add_column(sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("teardown_scripts", schema=None) as batch_op:
        batch_op.drop_column("finished_at")
        batch_op.drop_column("error_message")
        batch_op.drop_column("status")
