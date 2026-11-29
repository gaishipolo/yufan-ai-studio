"""library: 一张素材最多进一个封装

Revision ID: d2a6c8f01b47
Revises: b7e4c9a1d2f3
Create Date: 2026-11-29 16:00:00.000000

应用层 check-then-insert 挡不住并发：两边都读到「不在包里」就会各插一行，
同一张素材出现在两个包里，改一个包的成员会连带影响另一个。唯一索引把
这个不变量交给数据库；先清理历史重复行（保留最早那一行）再建索引。
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "d2a6c8f01b47"
down_revision: Union[str, Sequence[str], None] = "b7e4c9a1d2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # 保留每个 asset_id 的第一行（rowid 最小）
        op.execute(
            """
            DELETE FROM library_pack_items
            WHERE rowid NOT IN (
                SELECT MIN(rowid) FROM library_pack_items GROUP BY asset_id
            )
            """
        )
    else:
        op.execute(
            """
            DELETE FROM library_pack_items
            WHERE ctid NOT IN (
                SELECT MIN(ctid) FROM library_pack_items GROUP BY asset_id
            )
            """
        )
    op.drop_index("ix_library_pack_items_asset", table_name="library_pack_items")
    op.create_index(
        "uq_library_pack_item_asset",
        "library_pack_items",
        ["asset_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_library_pack_item_asset", table_name="library_pack_items")
    op.create_index(
        "ix_library_pack_items_asset", "library_pack_items", ["asset_id"]
    )
