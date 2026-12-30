"""脚本库段落模块：teardown_segment_modules。

Revision ID: b3e7f1a9c2d4
Revises: ad0c7b3e9f21
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3e7f1a9c2d4"
down_revision: str | Sequence[str] | None = "ad0c7b3e9f21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_segment_modules",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("shot_count", sa.Integer(), nullable=False),
        sa.Column("shots", sa.JSON(), nullable=False),
        sa.Column("sentences", sa.JSON(), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("techniques", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_segment_modules")),
    )
    op.create_index(
        op.f("ix_teardown_segment_modules_created_at"),
        "teardown_segment_modules",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_segment_modules_item"),
        "teardown_segment_modules",
        ["item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_segment_modules_label"),
        "teardown_segment_modules",
        ["label"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_segment_modules_report"),
        "teardown_segment_modules",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_segment_modules_stage"),
        "teardown_segment_modules",
        ["stage"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_segment_modules_stage"), table_name="teardown_segment_modules"
    )
    op.drop_index(
        op.f("ix_teardown_segment_modules_report"), table_name="teardown_segment_modules"
    )
    op.drop_index(
        op.f("ix_teardown_segment_modules_label"), table_name="teardown_segment_modules"
    )
    op.drop_index(
        op.f("ix_teardown_segment_modules_item"), table_name="teardown_segment_modules"
    )
    op.drop_index(
        op.f("ix_teardown_segment_modules_created_at"), table_name="teardown_segment_modules"
    )
    op.drop_table("teardown_segment_modules")
