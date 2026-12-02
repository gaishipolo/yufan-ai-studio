"""同一产品同一父级下文件夹名唯一。

产品名已经由 `mixcut_products.name` 的唯一约束守护；文件夹在 ticket 01 只建了表，
没有约束。这里补 `(product_id, parent_id, name)` 唯一约束：同一父目录下不能出现
两个同名目录，不同父级/不同产品允许同名。

SQLite 不支持直接 `ALTER TABLE ... ADD CONSTRAINT`，用 batch 模式重建表；PostgreSQL
走原生 ALTER。两种库的语义一致，`test_models_match_migrations` 会对账。

Revision ID: a7c9e1b3d5f2
Revises: f3a1b2c4d506
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "a7c9e1b3d5f2"
down_revision: str | Sequence[str] | None = "f3a1b2c4d506"
branch_labels = None
depends_on = None

_TABLE = "mixcut_folders"
_CONSTRAINT = "uq_mixcut_folders_product_parent_name"


def upgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch:
        batch.create_unique_constraint(_CONSTRAINT, ["product_id", "parent_id", "name"])


def downgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="unique")