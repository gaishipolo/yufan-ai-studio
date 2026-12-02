"""段级候选池与冻结：工单必选产品 + 段池快照表，删掉旧的 500 条 scope。

三处变化：

1. `mixcut_orders` 新增 `product_id`（工单必选产品，段的硬边界从它开始）；
2. 新表 `mixcut_segment_pools`：下单时把每段去重后的候选池冻结进来，
   唯一键 `(order_id, segment_key, library_asset_id)`；
3. 删掉 `mixcut_orders.scope`：v2 起范围在 `config.segments[]` 里（文件夹 + 类别 +
   标签），旧的「工单级 500 条手选」语义不再保留。

**不清业务数据**：旧框架/旧工单的清场归 ticket 07。旧行的 `config` 仍是 v1 形状，
新代码读到会明确报「配置版本过旧」，而不是静默按 v2 解释。

Revision ID: c4e6f8a2b3d4
Revises: a7c9e1b3d5f2
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e6f8a2b3d4"
down_revision: str | Sequence[str] | None = "a7c9e1b3d5f2"
branch_labels = None
depends_on = None

_ORDERS = "mixcut_orders"
_POOLS = "mixcut_segment_pools"


def upgrade() -> None:
    op.add_column(
        _ORDERS,
        sa.Column("product_id", sa.String(length=32), nullable=False, server_default=""),
    )
    op.create_index("ix_mixcut_orders_product", _ORDERS, ["product_id"])

    op.create_table(
        _POOLS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("order_id", sa.String(length=32), nullable=False),
        sa.Column("segment_key", sa.String(length=40), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("mixcut_asset_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "order_id",
            "segment_key",
            "library_asset_id",
            name="uq_mixcut_segment_pools_order_segment_asset",
        ),
    )
    op.create_index("ix_mixcut_segment_pools_order", _POOLS, ["order_id"])
    op.create_index("ix_mixcut_segment_pools_library", _POOLS, ["library_asset_id"])
    op.create_index("ix_mixcut_segment_pools_created_at", _POOLS, ["created_at"])

    with op.batch_alter_table(_ORDERS) as batch:
        batch.drop_column("scope")


def downgrade() -> None:
    with op.batch_alter_table(_ORDERS) as batch:
        batch.add_column(
            sa.Column("scope", sa.JSON(), nullable=False, server_default="{}")
        )

    op.drop_index("ix_mixcut_segment_pools_created_at", table_name=_POOLS)
    op.drop_index("ix_mixcut_segment_pools_library", table_name=_POOLS)
    op.drop_index("ix_mixcut_segment_pools_order", table_name=_POOLS)
    op.drop_table(_POOLS)

    op.drop_index("ix_mixcut_orders_product", table_name=_ORDERS)
    op.drop_column(_ORDERS, "product_id")
