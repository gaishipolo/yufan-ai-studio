"""脚本库参考索引：teardown_script_segments + teardown_script_sentences。

Revision ID: f4a8d2c6e1b3
Revises: c9d1e5f7a2b4
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4a8d2c6e1b3"
down_revision: str | Sequence[str] | None = "c9d1e5f7a2b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_script_segments",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("shot_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_segments")),
    )
    op.create_index(
        op.f("ix_teardown_script_segments_created_at"),
        "teardown_script_segments",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_segments_item"),
        "teardown_script_segments",
        ["item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_segments_report"),
        "teardown_script_segments",
        ["report_id"],
        unique=False,
    )
    op.create_table(
        "teardown_script_sentences",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("segment_label", sa.String(length=80), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("shot_index", sa.Integer(), nullable=False),
        sa.Column("shot_id", sa.String(length=40), nullable=False),
        sa.Column("sentence_index", sa.Integer(), nullable=False),
        sa.Column("shot_sentence_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("chars", sa.Integer(), nullable=False),
        sa.Column("sentence_type", sa.String(length=16), nullable=False),
        sa.Column("is_question", sa.Boolean(), nullable=False),
        sa.Column("has_price", sa.Boolean(), nullable=False),
        sa.Column("emotion_words", sa.JSON(), nullable=False),
        sa.Column("techniques", sa.JSON(), nullable=False),
        sa.Column("function_tags", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_sentences")),
    )
    op.create_index(
        op.f("ix_teardown_script_sentences_created_at"),
        "teardown_script_sentences",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_sentences_item"),
        "teardown_script_sentences",
        ["item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_sentences_label"),
        "teardown_script_sentences",
        ["segment_label"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_sentences_report"),
        "teardown_script_sentences",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_sentences_type"),
        "teardown_script_sentences",
        ["sentence_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_script_sentences_type"), table_name="teardown_script_sentences"
    )
    op.drop_index(
        op.f("ix_teardown_script_sentences_report"), table_name="teardown_script_sentences"
    )
    op.drop_index(
        op.f("ix_teardown_script_sentences_label"), table_name="teardown_script_sentences"
    )
    op.drop_index(
        op.f("ix_teardown_script_sentences_item"), table_name="teardown_script_sentences"
    )
    op.drop_index(
        op.f("ix_teardown_script_sentences_created_at"), table_name="teardown_script_sentences"
    )
    op.drop_table("teardown_script_sentences")
    op.drop_index(
        op.f("ix_teardown_script_segments_report"), table_name="teardown_script_segments"
    )
    op.drop_index(
        op.f("ix_teardown_script_segments_item"), table_name="teardown_script_segments"
    )
    op.drop_index(
        op.f("ix_teardown_script_segments_created_at"), table_name="teardown_script_segments"
    )
    op.drop_table("teardown_script_segments")
