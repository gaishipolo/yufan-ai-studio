"""混剪去重重构：组合签名部分唯一 + cut_assets 唯一约束换段（T1）。

- `mixcut_cuts.combo_signature`（String(64), nullable）+ 部分唯一索引
  `(order_id, combo_signature)`：排除旧行（NULL）与已废弃 cut；旧数据不回填
  （历史工单可能已有重复集合，回填会撞索引）。
- `mixcut_cut_assets` 唯一约束由 `(cut_id, asset_id)` 改为 `(cut_id, segment_key)`：
  同一成片里同一素材允许出现在不同段（不同 segmentKey），同段仍唯一。
- 无数据回填、无业务列默认值变更。

downgrade 说明：**不无条件恢复**旧 `(cut_id, asset_id)` 唯一约束——新版数据可能
包含同一 cut 同素材不同段的合法行，恢复会直接失败或拒绝合法数据。这里保留
`(cut_id, segment_key)`（旧代码每段只插一条，兼容）；如需彻底回到旧 schema，
先人工清理重复 asset 行再手工恢复约束。

Revision ID: a7d2e5f9c1b3
Revises: f4a1c8d70b29
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d2e5f9c1b3"
down_revision: str | Sequence[str] | None = "f4a1c8d70b29"
branch_labels = None
depends_on = None

_COMBO_WHERE = "combo_signature IS NOT NULL AND status != 'discarded'"


def _unique_column_sets(bind: sa.engine.Connection, table: str) -> set[tuple[str, ...]]:
    """表上的唯一约束/唯一索引列集合（SQLite 的约束名不可靠，按列判定）。"""
    inspector = sa.inspect(bind)
    pairs: set[tuple[str, ...]] = set()
    for constraint in inspector.get_unique_constraints(table):
        columns = tuple(constraint.get("column_names") or ())
        if columns:
            pairs.add(columns)
    if bind.dialect.name == "sqlite":
        # SQLite 把 UNIQUE(...) 实现成唯一索引（sqlite_autoindex_*）。
        for index in inspector.get_indexes(table):
            if not index.get("unique"):
                continue
            columns = tuple(index.get("column_names") or ())
            if columns:
                pairs.add(columns)
    return pairs


def _index_names(bind: sa.engine.Connection, table: str) -> set[str]:
    return {
        str(index["name"])
        for index in sa.inspect(bind).get_indexes(table)
        if index.get("name")
    }


def _cut_assets_copy() -> sa.Table:
    """batch 重建用的显式表定义（含旧唯一约束与索引），避免 SQLite 反射丢约束。"""
    metadata = sa.MetaData()
    return sa.Table(
        "mixcut_cut_assets",
        metadata,
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("cut_id", sa.String(length=32), nullable=False),
        sa.Column("segment_key", sa.String(length=40), nullable=False),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.UniqueConstraint(
            "cut_id", "asset_id", name="uq_mixcut_cut_assets_cut_asset"
        ),
        sa.Index("ix_mixcut_cut_assets_asset", "asset_id"),
    )


def upgrade() -> None:
    bind = op.get_bind()

    op.add_column(
        "mixcut_cuts",
        sa.Column("combo_signature", sa.String(length=64), nullable=True),
    )
    if "uq_mixcut_cuts_order_combo" not in _index_names(bind, "mixcut_cuts"):
        op.create_index(
            "uq_mixcut_cuts_order_combo",
            "mixcut_cuts",
            ["order_id", "combo_signature"],
            unique=True,
            sqlite_where=sa.text(_COMBO_WHERE),
            postgresql_where=sa.text(_COMBO_WHERE),
        )

    pairs = _unique_column_sets(bind, "mixcut_cut_assets")
    old_exists = ("cut_id", "asset_id") in pairs
    new_exists = ("cut_id", "segment_key") in pairs
    if old_exists or not new_exists:
        with op.batch_alter_table(
            "mixcut_cut_assets", copy_from=_cut_assets_copy()
        ) as batch:
            if old_exists:
                batch.drop_constraint(
                    "uq_mixcut_cut_assets_cut_asset", type_="unique"
                )
            if not new_exists:
                batch.create_unique_constraint(
                    "uq_mixcut_cut_assets_cut_segment", ["cut_id", "segment_key"]
                )


def downgrade() -> None:
    bind = op.get_bind()
    # 先删引用该列的部分唯一索引，再删列（SQLite/PG 的 DROP COLUMN 都不会
    # 自动清理依赖它的索引）。
    if "uq_mixcut_cuts_order_combo" in _index_names(bind, "mixcut_cuts"):
        op.drop_index("uq_mixcut_cuts_order_combo", table_name="mixcut_cuts")
    # 用标准 SQL 删列：SQLite 3.35+ 与 PG 都支持；经 `op.drop_column` 在
    # SQLite 上会直接 NotImplementedError。
    op.execute("ALTER TABLE mixcut_cuts DROP COLUMN combo_signature")
    # cut_assets：保留新的 (cut_id, segment_key) 唯一约束（见文件头说明）。
