"""删除任务后的幂等键墓碑。

Revision ID: h3f6d4a35c97
Revises: g2e5c3f24b86
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "h3f6d4a35c97"
down_revision: str | Sequence[str] | None = "g2e5c3f24b86"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "task_idempotency_tombstones",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_id", "key", name="uq_task_idem_tombstones_owner_key"
        ),
    )


def downgrade() -> None:
    op.drop_table("task_idempotency_tombstones")
