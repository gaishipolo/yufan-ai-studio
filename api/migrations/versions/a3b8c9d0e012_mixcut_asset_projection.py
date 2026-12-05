"""混剪素材元数据投影表。

Revision ID: a3b8c9d0e012
Revises: f2a6b7c8d901
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3b8c9d0e012"
down_revision: str | Sequence[str] | None = "f2a6b7c8d901"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mixcut_asset_projections",
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("duration_sec", sa.Float(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("has_audio", sa.Boolean(), nullable=False),
        sa.Column("has_cover", sa.Boolean(), nullable=False),
        sa.Column("valid", sa.Boolean(), nullable=False),
        sa.Column("library_state", sa.String(length=16), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("library_asset_id"),
    )
    op.create_index(
        "ix_mixcut_asset_projections_valid", "mixcut_asset_projections", ["valid"]
    )
    op.create_index(
        "ix_mixcut_asset_projections_synced", "mixcut_asset_projections", ["synced_at"]
    )
    op.create_index(
        "ix_mixcut_asset_projections_created_at",
        "mixcut_asset_projections",
        ["created_at"],
    )
    # 回填现有剪辑库条目，避免上线后列表短暂为空。
    op.execute(
        sa.text(
            """
            INSERT INTO mixcut_asset_projections (
                library_asset_id, name, kind, duration_sec, width, height,
                has_audio, has_cover, valid, library_state, synced_at,
                created_at, updated_at
            )
            SELECT
                ma.library_asset_id,
                COALESCE(la.name, '素材已失效'),
                COALESCE(la.kind, 'video'),
                la.duration,
                la.width,
                la.height,
                COALESCE(la.has_audio, false),
                CASE WHEN COALESCE(la.cover_key, '') = '' THEN false ELSE true END,
                CASE
                    WHEN la.id IS NULL
                      OR la.deleted_at IS NOT NULL
                      OR la.state = 'trash'
                    THEN false
                    ELSE true
                END,
                COALESCE(la.state, 'missing'),
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP
            FROM mixcut_assets AS ma
            LEFT JOIN library_assets AS la ON la.id = ma.library_asset_id
            """
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_mixcut_asset_projections_created_at", table_name="mixcut_asset_projections"
    )
    op.drop_index(
        "ix_mixcut_asset_projections_synced", table_name="mixcut_asset_projections"
    )
    op.drop_index(
        "ix_mixcut_asset_projections_valid", table_name="mixcut_asset_projections"
    )
    op.drop_table("mixcut_asset_projections")