"""混剪审核历史与工单生命周期字段。

Revision ID: f2a6b7c8d901
Revises: e1f4a5b6c739
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2a6b7c8d901"
down_revision: str | Sequence[str] | None = "e1f4a5b6c739"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mixcut_orders",
        sa.Column("state_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "mixcut_orders",
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "mixcut_orders",
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "mixcut_reviews",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("order_id", sa.String(length=32), nullable=False),
        sa.Column("cut_id", sa.String(length=32), nullable=False),
        sa.Column("render_id", sa.String(length=32), nullable=False),
        sa.Column("reviewer_id", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mixcut_reviews_cut", "mixcut_reviews", ["cut_id"])
    op.create_index("ix_mixcut_reviews_order", "mixcut_reviews", ["order_id"])
    op.create_index("ix_mixcut_reviews_created_at", "mixcut_reviews", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_mixcut_reviews_created_at", table_name="mixcut_reviews")
    op.drop_index("ix_mixcut_reviews_order", table_name="mixcut_reviews")
    op.drop_index("ix_mixcut_reviews_cut", table_name="mixcut_reviews")
    op.drop_table("mixcut_reviews")
    op.drop_column("mixcut_orders", "finished_at")
    op.drop_column("mixcut_orders", "submitted_at")
    op.drop_column("mixcut_orders", "state_version")