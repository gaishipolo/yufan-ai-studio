"""拆解报告同条件复用摘要（reuse_digest）。

Revision ID: c8e4a2f6d1b9
Revises: b6e2f4a8c1d3
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8e4a2f6d1b9"
down_revision: str | Sequence[str] | None = "b6e2f4a8c1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teardown_reports",
        sa.Column("reuse_digest", sa.String(length=64), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("teardown_reports", "reuse_digest")
