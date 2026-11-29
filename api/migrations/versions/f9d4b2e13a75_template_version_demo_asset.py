"""模板版本快照冻结展示案例。

Revision ID: f9d4b2e13a75
Revises: f8c3a1d92e64
Create Date: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f9d4b2e13a75"
down_revision: str | Sequence[str] | None = "f8c3a1d92e64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "template_spec_versions",
        sa.Column("demo_asset_id", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("template_spec_versions", "demo_asset_id")
