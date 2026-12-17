"""截帧生图费用归属视频任务：template_frame_batches.cost_task_id。

- `cost_task_id`（VARCHAR(32) NULL）：截帧批次的生图费用只归第一条使用它的
  视频任务，避免同一批候选被多次生成视频时重复展示；老批次为 NULL（不追溯）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7a1c9e5b208"
down_revision: str | Sequence[str] | None = "c4e8b2a6f9d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("template_frame_batches", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("cost_task_id", sa.String(length=32), nullable=True)
        )
        batch_op.create_index(
            "ix_template_frame_batches_cost_task_id", ["cost_task_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("template_frame_batches", schema=None) as batch_op:
        batch_op.drop_index("ix_template_frame_batches_cost_task_id")
        batch_op.drop_column("cost_task_id")
