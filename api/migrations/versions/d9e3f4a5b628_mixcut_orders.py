"""混剪工单、批次与选材结果。

Revision ID: d9e3f4a5b628
Revises: c8d2e3f4a517
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9e3f4a5b628"
down_revision: str | Sequence[str] | None = "c8d2e3f4a517"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mixcut_orders",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("reviewer_id", sa.String(length=32), nullable=False),
        sa.Column("framework_id", sa.String(length=32), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("cut_count", sa.Integer(), nullable=False),
        sa.Column("seed", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mixcut_orders_owner", "mixcut_orders", ["owner_id"])
    op.create_index("ix_mixcut_orders_status", "mixcut_orders", ["status"])
    op.create_index("ix_mixcut_orders_created_at", "mixcut_orders", ["created_at"])

    op.create_table(
        "mixcut_cuts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("order_id", sa.String(length=32), nullable=False),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("seed", sa.String(length=40), nullable=False),
        sa.Column("picks", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", "index", name="uq_mixcut_cuts_order_index"),
    )
    op.create_index("ix_mixcut_cuts_order", "mixcut_cuts", ["order_id"])
    op.create_index("ix_mixcut_cuts_created_at", "mixcut_cuts", ["created_at"])

    op.create_table(
        "mixcut_cut_assets",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("cut_id", sa.String(length=32), nullable=False),
        sa.Column("segment_key", sa.String(length=40), nullable=False),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cut_id", "asset_id", name="uq_mixcut_cut_assets_cut_asset"),
    )
    op.create_index("ix_mixcut_cut_assets_asset", "mixcut_cut_assets", ["asset_id"])


def downgrade() -> None:
    op.drop_index("ix_mixcut_cuts_created_at", table_name="mixcut_cuts")
    op.drop_index("ix_mixcut_orders_created_at", table_name="mixcut_orders")
    op.drop_index("ix_mixcut_cut_assets_asset", table_name="mixcut_cut_assets")
    op.drop_table("mixcut_cut_assets")
    op.drop_index("ix_mixcut_cuts_order", table_name="mixcut_cuts")
    op.drop_table("mixcut_cuts")
    op.drop_index("ix_mixcut_orders_status", table_name="mixcut_orders")
    op.drop_index("ix_mixcut_orders_owner", table_name="mixcut_orders")
    op.drop_table("mixcut_orders")