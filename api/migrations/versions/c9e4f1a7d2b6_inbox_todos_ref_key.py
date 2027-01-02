"""inbox_todos 增加 ref_key：跨端业务待办的幂等/关闭键。

Revision ID: c9e4f1a7d2b6
Revises: b8d4f2a6c1e9
Create Date: 2027-01-02

- 只给工作台产品组合（加载 inbox 模块）加列与索引；创意服跳过（no-op）。
- `ref_key` 可空：现有任务单待办为 null，不改变 `task_order_id / step_id` 语义。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from core.product_modules import module_available

revision: str = "c9e4f1a7d2b6"
down_revision: str | Sequence[str] | None = "b8d4f2a6c1e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "ix_inbox_todos_source_ref_key"


def _has_column() -> bool:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("inbox_todos")}
    return "ref_key" in columns


def _has_index() -> bool:
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("inbox_todos")}
    return _INDEX in indexes


def upgrade() -> None:
    if not module_available("inbox"):
        return
    if not _has_column():
        with op.batch_alter_table("inbox_todos", schema=None) as batch_op:
            batch_op.add_column(sa.Column("ref_key", sa.String(length=80), nullable=True))
    if not _has_index():
        op.create_index(_INDEX, "inbox_todos", ["source", "ref_key"], unique=False)


def downgrade() -> None:
    if not module_available("inbox"):
        return
    if _has_index():
        op.drop_index(_INDEX, table_name="inbox_todos")
    if _has_column():
        with op.batch_alter_table("inbox_todos", schema=None) as batch_op:
            batch_op.drop_column("ref_key")
