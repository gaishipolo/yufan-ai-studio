"""混剪渲染错误详情（批次2 / C1）。

`error_detail` 是 nullable JSON：旧行保持 NULL，读取接口用 render 自身的
error/error_code 兜底。stderr 只存最后 4KB 且已脱敏；30 天后由现有
`mixcut.tmp.gc` 周期任务清空。不 backfill。

Revision ID: e7b3c9d41a52
Revises: c1a7d4e92b60
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7b3c9d41a52"
down_revision: str | Sequence[str] | None = "c1a7d4e92b60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mixcut_renders", sa.Column("error_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("mixcut_renders", "error_detail")
