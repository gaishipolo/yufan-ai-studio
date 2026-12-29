"""柚柚兔成片素材缓存：视频/封面对象存储 key 与大小。

Revision ID: f2b7d4a9c1e3
Revises: e9a3c5d7f2b1
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2b7d4a9c1e3"
down_revision: str | Sequence[str] | None = "e9a3c5d7f2b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "yyt_video_assets",
        sa.Column("video_id", sa.String(length=64), nullable=False),
        sa.Column("video_source_path", sa.String(length=400), server_default="", nullable=False),
        sa.Column("video_key", sa.String(length=400), server_default="", nullable=False),
        sa.Column("video_size", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cover_source_path", sa.String(length=400), server_default="", nullable=False),
        sa.Column("cover_key", sa.String(length=400), server_default="", nullable=False),
        sa.Column("cover_size", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cached_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("video_id", name=op.f("pk_yyt_video_assets")),
    )
    op.create_index(
        op.f("ix_yyt_video_assets_created_at"),
        "yyt_video_assets",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_yyt_video_assets_created_at"), table_name="yyt_video_assets")
    op.drop_table("yyt_video_assets")
