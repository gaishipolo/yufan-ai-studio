"""teardown：AI 洞察缓存表。

Revision ID: 7e0b5c3a9d21
Revises: 6d9a4e2b3f15
Create Date: 2026-12-15 18:35:00

纯新增：teardown_insights 保存按数据指纹生成的文本模型洞察（报告集合变化后自动失效）。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "7e0b5c3a9d21"
down_revision: str | Sequence[str] | None = "6d9a4e2b3f15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teardown_insights",
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_insights")),
    )
    with op.batch_alter_table("teardown_insights", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_teardown_insights_created_at"), ["created_at"], unique=False
        )
        batch_op.create_index("ix_teardown_insights_fingerprint", ["fingerprint"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("teardown_insights", schema=None) as batch_op:
        batch_op.drop_index("ix_teardown_insights_fingerprint")
        batch_op.drop_index(batch_op.f("ix_teardown_insights_created_at"))

    op.drop_table("teardown_insights")
