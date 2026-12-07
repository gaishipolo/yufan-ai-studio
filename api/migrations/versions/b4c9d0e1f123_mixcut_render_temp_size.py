"""混剪渲染临时成片大小，用于账号级临时存储配额。

Revision ID: b4c9d0e1f123
Revises: a3b8c9d0e012
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4c9d0e1f123"
down_revision: str | Sequence[str] | None = "a3b8c9d0e012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mixcut_renders",
        sa.Column("temp_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("mixcut_renders", "temp_size_bytes")