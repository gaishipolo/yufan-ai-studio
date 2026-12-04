"""生成花费事件表。

Revision ID: c7b4e2f10a63
Revises: i6c9d8e52f13
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7b4e2f10a63"
down_revision: str | Sequence[str] | None = "i6c9d8e52f13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "generation_charge_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("task_id", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("template_key", sa.String(length=64), nullable=True),
        sa.Column("template_version", sa.String(length=32), nullable=True),
        sa.Column("template_name", sa.String(length=200), nullable=True),
        sa.Column("billing_mode", sa.String(length=16), nullable=True),
        sa.Column("task_state", sa.String(length=24), nullable=True),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("raw_value", sa.Numeric(20, 6), nullable=False),
        sa.Column("raw_unit", sa.String(length=16), nullable=False),
        sa.Column("rate_snapshot", sa.Numeric(20, 8), nullable=True),
        sa.Column("amount_fen", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("external_ref", sa.String(length=128), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_generation_charge_events"),
        sa.UniqueConstraint("idempotency_key", name="uq_generation_charge_events_idempotency"),
    )
    op.create_index(
        "ix_generation_charge_events_task",
        "generation_charge_events",
        ["task_id", "source"],
    )
    op.create_index(
        "ix_generation_charge_events_owner_time",
        "generation_charge_events",
        ["owner_id", "occurred_at"],
    )
    op.create_index(
        "ix_generation_charge_events_template_time",
        "generation_charge_events",
        ["template_key", "template_version", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_generation_charge_events_template_time", "generation_charge_events")
    op.drop_index("ix_generation_charge_events_owner_time", "generation_charge_events")
    op.drop_index("ix_generation_charge_events_task", "generation_charge_events")
    op.drop_table("generation_charge_events")
