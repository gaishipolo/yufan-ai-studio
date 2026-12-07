"""混剪素材允许「未分类」：`mixcut_assets.category_id` 放宽为可空。

只放宽约束，**不动已有数据**：已有人工类别的素材在新旧两版里语义完全一致。
`category_id` 为 NULL 就是「未分类」；不变量是未分类行没有标签，这条靠接口
服务校验，不靠数据库约束（无法用一条 CHECK 表达跨表条件）。

回退是**有损**的：NOT NULL 要求每行都有类别，所以回退前先把未分类行回填到
排序最靠前的类别（一个类别都没有时兜底建「前段」，与 `f6a1c8d2e940` 的处理
保持一致）。升级路径不写任何数据，回退路径才写。

Revision ID: a7c3e9f12b84
Revises: f6a1c8d2e940
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9f12b84"
down_revision: str | Sequence[str] | None = "f6a1c8d2e940"
branch_labels = None
depends_on = None

_TABLE = "mixcut_assets"
_DEFAULT_CATEGORY = ("cat_front", "前段", 1)


def _now() -> datetime:
    return datetime.now(UTC)


def _unclassified_rows(bind: sa.Connection) -> int:
    return int(
        bind.execute(sa.text(f"SELECT COUNT(*) FROM {_TABLE} WHERE category_id IS NULL")).scalar()
        or 0
    )


def _first_category(bind: sa.Connection) -> str | None:
    found = bind.execute(
        sa.text("SELECT id FROM mixcut_categories ORDER BY sort_order, name LIMIT 1")
    ).scalar()
    return str(found) if found is not None else None


def upgrade() -> None:
    # 只放宽可空性：已有行的 category_id 原样保留，不重写任何数据。
    with op.batch_alter_table(_TABLE) as batch:
        batch.alter_column("category_id", existing_type=sa.String(32), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    if _unclassified_rows(bind):
        category_id = _first_category(bind)
        if category_id is None:
            now = _now()
            bind.execute(
                sa.text(
                    "INSERT INTO mixcut_categories "
                    "(id, name, sort_order, created_at, updated_at) "
                    "VALUES (:id, :name, :sort_order, :created_at, :updated_at)"
                ),
                {
                    "id": _DEFAULT_CATEGORY[0],
                    "name": _DEFAULT_CATEGORY[1],
                    "sort_order": _DEFAULT_CATEGORY[2],
                    "created_at": now,
                    "updated_at": now,
                },
            )
            category_id = _DEFAULT_CATEGORY[0]
        bind.execute(
            sa.text(f"UPDATE {_TABLE} SET category_id = :category_id WHERE category_id IS NULL"),
            {"category_id": category_id},
        )
    with op.batch_alter_table(_TABLE) as batch:
        batch.alter_column("category_id", existing_type=sa.String(32), nullable=False)
