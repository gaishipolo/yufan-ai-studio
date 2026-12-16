"""模板帧插槽：槽位帧元数据 + 版本级帧候选数/帧生图模型（B1）。

- `template_spec_slots` 增 `frame` JSON NULL（老行/普通槽位为 NULL）；
- `template_spec_versions` 增 `frame_candidate_count INT NOT NULL`（默认 3）与
  `frame_image_model VARCHAR(80) NOT NULL`（默认空串）。

老数据全部取默认值 = 无帧配置，行为不变。downgrade 反向删列（丢弃帧配置）。

Revision ID: b1f3a7c9d2e4
Revises: 9e4b7c2f1a6d
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b1f3a7c9d2e4"
down_revision: str | Sequence[str] | None = "9e4b7c2f1a6d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("template_spec_slots", schema=None) as batch_op:
        batch_op.add_column(sa.Column("frame", sa.JSON(), nullable=True))

    with op.batch_alter_table("template_spec_versions", schema=None) as batch_op:
        # 表里已有行，NOT NULL 必须带 server_default 才加得上去。
        batch_op.add_column(
            sa.Column(
                "frame_candidate_count",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("3"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "frame_image_model",
                sa.String(length=80),
                nullable=False,
                server_default=sa.text("''"),
            )
        )
    # 约束回到应用层：ORM 有 Python default，新建行照样拿到 3 / ''。
    with op.batch_alter_table("template_spec_versions", schema=None) as batch_op:
        batch_op.alter_column("frame_candidate_count", server_default=None)
        batch_op.alter_column("frame_image_model", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("template_spec_versions", schema=None) as batch_op:
        batch_op.drop_column("frame_image_model")
        batch_op.drop_column("frame_candidate_count")
    with op.batch_alter_table("template_spec_slots", schema=None) as batch_op:
        batch_op.drop_column("frame")
