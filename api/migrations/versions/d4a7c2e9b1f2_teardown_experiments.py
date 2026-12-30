"""内容实验台账：teardown_experiments + teardown_experiment_items。

Revision ID: d4a7c2e9b1f2
Revises: b7e4c1a9d352
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4a7c2e9b1f2"
down_revision: str | Sequence[str] | None = "b7e4c1a9d352"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_experiments",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("source_dimension", sa.String(length=32), nullable=False),
        sa.Column("source_term", sa.String(length=120), nullable=False),
        sa.Column("source_metric", sa.String(length=32), nullable=False),
        sa.Column("source_lift", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("owner", sa.String(length=60), nullable=False),
        sa.Column("adopted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_note", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_experiments")),
    )
    op.create_index(
        op.f("ix_teardown_experiments_created_at"),
        "teardown_experiments",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_experiments_status"),
        "teardown_experiments",
        ["status"],
        unique=False,
    )
    op.create_table(
        "teardown_experiment_items",
        sa.Column("experiment_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("experiment_id", "item_id", name=op.f("pk_teardown_experiment_items")),
    )
    op.create_index(
        op.f("ix_teardown_experiment_items_created_at"),
        "teardown_experiment_items",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_experiment_items_item_id"),
        "teardown_experiment_items",
        ["item_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_experiment_items_item_id"), table_name="teardown_experiment_items"
    )
    op.drop_index(
        op.f("ix_teardown_experiment_items_created_at"), table_name="teardown_experiment_items"
    )
    op.drop_table("teardown_experiment_items")
    op.drop_index(op.f("ix_teardown_experiments_status"), table_name="teardown_experiments")
    op.drop_index(op.f("ix_teardown_experiments_created_at"), table_name="teardown_experiments")
    op.drop_table("teardown_experiments")
