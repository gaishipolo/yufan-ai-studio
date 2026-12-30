"""脚本库参考索引：句子功能分类列。

Revision ID: ad0c7b3e9f21
Revises: f4a8d2c6e1b3
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ad0c7b3e9f21"
down_revision: str | Sequence[str] | None = "f4a8d2c6e1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teardown_script_sentences",
        sa.Column("function", sa.String(length=16), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("teardown_script_sentences", "function")
