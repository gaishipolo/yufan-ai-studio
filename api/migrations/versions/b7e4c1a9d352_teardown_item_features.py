"""拆解成片级内容特征表。

Revision ID: b7e4c1a9d352
Revises: f2b7d4a9c1e3
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7e4c1a9d352"
down_revision: str | Sequence[str] | None = "f2b7d4a9c1e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_item_features",
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("yyt_video_id", sa.String(length=100), nullable=False),
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("template_revision", sa.Integer(), nullable=False),
        sa.Column("form_tags", sa.JSON(), nullable=False),
        sa.Column("open_tags", sa.JSON(), nullable=False),
        sa.Column("mid_tags", sa.JSON(), nullable=False),
        sa.Column("end_tags", sa.JSON(), nullable=False),
        sa.Column("content_direction", sa.Text(), nullable=False),
        sa.Column("hook_5s", sa.Text(), nullable=False),
        sa.Column("pain_points", sa.Text(), nullable=False),
        sa.Column("trust_evidence", sa.Text(), nullable=False),
        sa.Column("price_mechanism", sa.Text(), nullable=False),
        sa.Column("ending_guide", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column("viral_attribution", sa.Text(), nullable=False),
        sa.Column("core_selling_points", sa.JSON(), nullable=False),
        sa.Column("mid_selling_points", sa.JSON(), nullable=False),
        sa.Column("segment_seq", sa.JSON(), nullable=False),
        sa.Column("segment_labels", sa.JSON(), nullable=False),
        sa.Column("shot_count", sa.Integer(), nullable=False),
        sa.Column("duration_sec", sa.Float(), nullable=False),
        sa.Column("first3_shot_count", sa.Integer(), nullable=False),
        sa.Column("avg_shot_sec", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("item_id", name=op.f("pk_teardown_item_features")),
    )
    op.create_index(
        op.f("ix_teardown_item_features_yyt_video_id"),
        "teardown_item_features",
        ["yyt_video_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_item_features_created_at"),
        "teardown_item_features",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_item_features_created_at"), table_name="teardown_item_features"
    )
    op.drop_index(
        op.f("ix_teardown_item_features_yyt_video_id"), table_name="teardown_item_features"
    )
    op.drop_table("teardown_item_features")
