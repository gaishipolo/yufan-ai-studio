"""为图片巡检的两条扫描加复合索引。

Revision ID: f8c3a1d92e64
Revises: e5b7d1a30c62
Create Date: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f8c3a1d92e64"
down_revision: str | Sequence[str] | None = "e5b7d1a30c62"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_image_jobs_status_created",
        "image_jobs",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_image_jobs_status_updated",
        "image_jobs",
        ["status", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_image_jobs_status_updated", table_name="image_jobs")
    op.drop_index("ix_image_jobs_status_created", table_name="image_jobs")