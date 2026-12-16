"""模板 `first_published_at`：首次**公开发布**时间（只写一次，永不覆盖）。

`published_at` 记的是「当前版本首次公开」—— 每次发新版本都会刷新；
模板库要按「首次发布」排序/筛选，需要一根不会被新版本改写的列。

回填只针对真正公开发布过的行（`published_at IS NOT NULL AND current_version > 0`）：
取所有版本里最早的 `published_at`；没有版本行的历史行退回 head 的 `published_at`。
仅测试中（`published_at IS NULL`）与草稿保持 NULL = 从未公开发布。

downgrade 用标准 SQL `ALTER TABLE ... DROP COLUMN`：SQLite 3.35+ 与 PG 都支持；
`op.drop_column` 在 SQLite 上会直接 NotImplementedError（与 b8f3 同一口径）。

Revision ID: c7e2a9f4d1b8
Revises: b8f3c1d2e4a5
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7e2a9f4d1b8"
down_revision: str | Sequence[str] | None = "b8f3c1d2e4a5"
branch_labels = None
depends_on = None

#: 公开发布过的行才回填；否则 NULL。
_BACKFILL = sa.text(
    """
    UPDATE template_specs
    SET first_published_at = COALESCE(
        (SELECT MIN(v.published_at) FROM template_spec_versions AS v
         WHERE v.spec_id = template_specs.id),
        published_at
    )
    WHERE published_at IS NOT NULL AND current_version > 0
    """
)


def upgrade() -> None:
    op.add_column(
        "template_specs",
        sa.Column("first_published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(_BACKFILL)


def downgrade() -> None:
    op.execute("ALTER TABLE template_specs DROP COLUMN first_published_at")
