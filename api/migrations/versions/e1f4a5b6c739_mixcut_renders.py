"""混剪渲染记录。

Revision ID: e1f4a5b6c739
Revises: d9e3f4a5b628
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1f4a5b6c739"
down_revision: str | Sequence[str] | None = "d9e3f4a5b628"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mixcut_renders",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("cut_id", sa.String(length=32), nullable=False),
        sa.Column("order_id", sa.String(length=32), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("temp_key", sa.String(length=300), nullable=False),
        sa.Column("duration", sa.Float(), nullable=True),
        sa.Column("error_code", sa.String(length=40), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cut_id", "attempt", name="uq_mixcut_renders_cut_attempt"),
    )
    op.create_index("ix_mixcut_renders_order", "mixcut_renders", ["order_id"])
    op.create_index("ix_mixcut_renders_status", "mixcut_renders", ["status"])
    op.create_index("ix_mixcut_renders_created_at", "mixcut_renders", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_mixcut_renders_created_at", table_name="mixcut_renders")
    op.drop_index("ix_mixcut_renders_status", table_name="mixcut_renders")
    op.drop_index("ix_mixcut_renders_order", table_name="mixcut_renders")
    op.drop_table("mixcut_renders")
