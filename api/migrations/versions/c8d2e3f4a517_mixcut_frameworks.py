"""混剪框架。

Revision ID: c8d2e3f4a517
Revises: b7c1d2e3f406
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8d2e3f4a517"
down_revision: str | Sequence[str] | None = "b7c1d2e3f406"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mixcut_frameworks",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mixcut_frameworks_owner", "mixcut_frameworks", ["owner_id"])
    op.create_index("ix_mixcut_frameworks_created_at", "mixcut_frameworks", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_mixcut_frameworks_created_at", table_name="mixcut_frameworks")
    op.drop_index("ix_mixcut_frameworks_owner", table_name="mixcut_frameworks")
    op.drop_table("mixcut_frameworks")