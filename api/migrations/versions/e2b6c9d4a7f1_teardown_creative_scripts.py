"""脚本库（编导成稿）：teardown_creative_scripts + teardown_script_videos。

Revision ID: e2b6c9d4a7f1
Revises: d4a7c2e9b1f2
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2b6c9d4a7f1"
down_revision: str | Sequence[str] | None = "d4a7c2e9b1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_creative_scripts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("body", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("references", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_creative_scripts")),
    )
    op.create_index(
        op.f("ix_teardown_creative_scripts_created_at"),
        "teardown_creative_scripts",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_creative_scripts_owner"),
        "teardown_creative_scripts",
        ["owner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_creative_scripts_status"),
        "teardown_creative_scripts",
        ["status"],
        unique=False,
    )
    op.create_table(
        "teardown_script_videos",
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("video_id", sa.String(length=100), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("script_id", "video_id", name=op.f("pk_teardown_script_videos")),
    )
    op.create_index(
        op.f("ix_teardown_script_videos_created_at"),
        "teardown_script_videos",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_script_videos_created_at"), table_name="teardown_script_videos"
    )
    op.drop_table("teardown_script_videos")
    op.drop_index(
        op.f("ix_teardown_creative_scripts_status"), table_name="teardown_creative_scripts"
    )
    op.drop_index(
        op.f("ix_teardown_creative_scripts_owner"), table_name="teardown_creative_scripts"
    )
    op.drop_index(
        op.f("ix_teardown_creative_scripts_created_at"), table_name="teardown_creative_scripts"
    )
    op.drop_table("teardown_creative_scripts")
