"""修复已升级库中卡审规则 K 序列与 P/W 约束缺失的问题。

Revision ID: d2a6c9e4f1b7
Revises: c9e4f1a7d2b6
Create Date: 2027-01-02

本迁移是 P0 审查修复的兼容迁移，针对已经跑过 e3b9a1c7d5f2 / a7c3e9f1d4b6 /
f4d2b8c6a1e3 旧版迁移、库里已标记到 c9e4f1a7d2b6 的环境做幂等补齐；新库由
原地修正后的三条迁移直接建好，本迁移逐项检测后跳过：

- K 序列：e3b9 初版插入了 K-0001..K-0012 种子但没有写
  teardown_object_sequences 的 K 行；缺失则插入、偏小则抬到
  max(现有 K 规则编号) + 1。
- 审稿单乐观锁列：f4d2 初版没有 teardown_review_orders.version；缺列则补
  version INTEGER NOT NULL DEFAULT '0'。
- 制作单在途唯一索引：a7c3 初版没有 uq_teardown_work_orders_active_version；
  缺索引则建部分唯一索引（version_id WHERE status != 'cancelled'）。

downgrade 不回退（修复项可能是旧库缺失的结构，也可能是新库原生建好的结构，
无法区分来源；保留列/索引与编号不回退都不影响旧版本运行）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "d2a6c9e4f1b7"
down_revision: str | Sequence[str] | None = "c9e4f1a7d2b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(name))


def _max_k_value(bind: Connection) -> int:
    codes = bind.execute(
        sa.text("SELECT code FROM teardown_compliance_rules WHERE code LIKE 'K-%'")
    ).scalars()
    max_value = 0
    for code in codes:
        suffix = str(code or "")[2:]
        if suffix.isdigit():
            max_value = max(max_value, int(suffix))
    return max_value


def _repair_k_sequence(bind: Connection) -> None:
    target = _max_k_value(bind) + 1
    current = bind.execute(
        sa.text("SELECT next_value FROM teardown_object_sequences WHERE kind = 'K'")
    ).scalar_one_or_none()
    if current is None:
        bind.execute(
            sa.text(
                "INSERT INTO teardown_object_sequences (kind, next_value) "
                "VALUES ('K', :next_value)"
            ),
            {"next_value": target},
        )
    elif int(current) < target:
        bind.execute(
            sa.text(
                "UPDATE teardown_object_sequences SET next_value = :next_value "
                "WHERE kind = 'K'"
            ),
            {"next_value": target},
        )


def _repair_review_version_column(bind: Connection) -> None:
    columns = {col["name"] for col in sa.inspect(bind).get_columns("teardown_review_orders")}
    if "version" in columns:
        return
    op.add_column(
        "teardown_review_orders",
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
    )


def _repair_active_work_order_index(bind: Connection) -> None:
    indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("teardown_work_orders")}
    if "uq_teardown_work_orders_active_version" in indexes:
        return
    op.create_index(
        "uq_teardown_work_orders_active_version",
        "teardown_work_orders",
        ["version_id"],
        unique=True,
        sqlite_where=sa.text("status != 'cancelled'"),
        postgresql_where=sa.text("status != 'cancelled'"),
    )


def upgrade() -> None:
    bind = op.get_bind()
    if _has_table("teardown_compliance_rules") and _has_table("teardown_object_sequences"):
        _repair_k_sequence(bind)
    if _has_table("teardown_review_orders"):
        _repair_review_version_column(bind)
    if _has_table("teardown_work_orders"):
        _repair_active_work_order_index(bind)


def downgrade() -> None:
    # 修复迁移不回退：保留补齐的列/索引与编号序列不影响旧版本运行。
    pass
