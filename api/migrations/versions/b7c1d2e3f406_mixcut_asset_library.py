"""混剪剪辑素材库：类别、标签与素材引用。

Revision ID: b7c1d2e3f406
Revises: h3f6d4a35c97
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1d2e3f406"
down_revision: str | Sequence[str] | None = "h3f6d4a35c97"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mixcut_categories",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_mixcut_categories_created_at", "mixcut_categories", ["created_at"])
    op.create_table(
        "mixcut_tags",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_mixcut_tags_created_at", "mixcut_tags", ["created_at"])
    op.create_table(
        "mixcut_assets",
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("library_asset_id"),
    )
    op.create_index("ix_mixcut_assets_category", "mixcut_assets", ["category_id"])
    op.create_index("ix_mixcut_assets_created_at", "mixcut_assets", ["created_at"])

    op.create_table(
        "mixcut_asset_tags",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("tag_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "library_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"
        ),
    )
    op.create_index("ix_mixcut_asset_tags_tag", "mixcut_asset_tags", ["tag_id"])

    categories = sa.table(
        "mixcut_categories",
        sa.column("id", sa.String),
        sa.column("name", sa.String),
        sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(UTC)
    op.bulk_insert(
        categories,
        [
            {"id": "cat_front", "name": "前段", "sort_order": 1, "created_at": now, "updated_at": now},
            {"id": "cat_mid", "name": "中段", "sort_order": 2, "created_at": now, "updated_at": now},
            {"id": "cat_back", "name": "后段", "sort_order": 3, "created_at": now, "updated_at": now},
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_mixcut_assets_created_at", table_name="mixcut_assets")
    op.drop_index("ix_mixcut_tags_created_at", table_name="mixcut_tags")
    op.drop_index("ix_mixcut_categories_created_at", table_name="mixcut_categories")
    op.drop_index("ix_mixcut_asset_tags_tag", table_name="mixcut_asset_tags")
    op.drop_table("mixcut_asset_tags")
    op.drop_index("ix_mixcut_assets_category", table_name="mixcut_assets")
    op.drop_table("mixcut_assets")
    op.drop_table("mixcut_tags")
    op.drop_table("mixcut_categories")