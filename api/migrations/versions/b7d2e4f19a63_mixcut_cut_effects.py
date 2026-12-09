"""混剪 cut 画面扰动参数（B / ADR-0008）。

`effects` 是 nullable JSON：旧数据保持 NULL = 不扰动；新 cut 在 visual 开启时
写入版本化参数（zoom/rotation/调色/speed）。不 backfill —— 历史成片不应因为
升级而被重新扰动。

Revision ID: b7d2e4f19a63
Revises: d5a9b3c7e104
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2e4f19a63"
down_revision: str | Sequence[str] | None = "d5a9b3c7e104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mixcut_cuts", sa.Column("effects", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("mixcut_cuts", "effects")