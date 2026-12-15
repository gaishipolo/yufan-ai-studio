"""审片字幕文本与两阶段渲染字段（ADR-0017 T1）。

- `mixcut_cuts` 增 `subtitle_cues`(JSON NULL) / `subtitle_version`(INT NOT NULL
  DEFAULT 0) / `subtitle_edited_by`(VARCHAR(32) NOT NULL DEFAULT '') /
  `subtitle_edited_at`(TIMESTAMPTZ NULL)；
- `mixcut_renders` 增 `kind`(VARCHAR(16) NOT NULL DEFAULT 'review')。
无数据回填：存量 cut 的 cues 为 NULL（旧单走原同步入库），存量 render 的 kind 为 review。
downgrade 用标准 SQL `ALTER TABLE ... DROP COLUMN`：SQLite 3.35+ 与 PG 都支持；
经 `op.drop_column` 在 SQLite 上会直接 NotImplementedError（与 a7d2 同一口径）。

Revision ID: b8f3c1d2e4a5
Revises: a7d2e5f9c1b3
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8f3c1d2e4a5"
down_revision: str | Sequence[str] | None = "a7d2e5f9c1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mixcut_cuts", sa.Column("subtitle_cues", sa.JSON(), nullable=True))
    op.add_column(
        "mixcut_cuts",
        sa.Column("subtitle_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "mixcut_cuts",
        sa.Column(
            "subtitle_edited_by",
            sa.String(length=32),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "mixcut_cuts",
        sa.Column("subtitle_edited_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "mixcut_renders",
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="review"),
    )


def downgrade() -> None:
    op.execute("ALTER TABLE mixcut_renders DROP COLUMN kind")
    op.execute("ALTER TABLE mixcut_cuts DROP COLUMN subtitle_edited_at")
    op.execute("ALTER TABLE mixcut_cuts DROP COLUMN subtitle_edited_by")
    op.execute("ALTER TABLE mixcut_cuts DROP COLUMN subtitle_version")
    op.execute("ALTER TABLE mixcut_cuts DROP COLUMN subtitle_cues")
