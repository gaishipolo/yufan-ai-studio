"""teardown：翻拍片单表。

Revision ID: 5c8f3d1a2e04
Revises: 4b7e2c9d1f03
Create Date: 2026-12-15 16:55:00

纯新增表：creative_item_id 主键 + 时间戳；创意被删除时 service 一并清理收藏行。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "5c8f3d1a2e04"
down_revision: str | Sequence[str] | None = "4b7e2c9d1f03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teardown_remake_items",
        sa.Column("creative_item_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "creative_item_id", name=op.f("pk_teardown_remake_items")
        ),
    )
    with op.batch_alter_table("teardown_remake_items", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_teardown_remake_items_created_at"), ["created_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("teardown_remake_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_teardown_remake_items_created_at"))

    op.drop_table("teardown_remake_items")
