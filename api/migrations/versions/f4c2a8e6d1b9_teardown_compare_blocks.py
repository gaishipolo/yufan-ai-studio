"""拆片对比重构：结论改为段落块对照，并记录两侧报告快照 hash；旧对比数据清空。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4c2a8e6d1b9"
down_revision: str | Sequence[str] | None = "e1b9c4d7a2f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teardown_comparisons",
        sa.Column("left_snapshot_hash", sa.String(length=64), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_comparisons",
        sa.Column("right_snapshot_hash", sa.String(length=64), server_default="", nullable=False),
    )
    # 旧对比结论是 stageDiffs 结构，新结构不再兼容；旧数据可清理（尚未正式使用）。
    op.execute("DELETE FROM teardown_comparisons")


def downgrade() -> None:
    with op.batch_alter_table("teardown_comparisons") as batch:
        batch.drop_column("right_snapshot_hash")
        batch.drop_column("left_snapshot_hash")
