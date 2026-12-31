"""用户飞书绑定：users 加 feishu_open_id / feishu_name。

Revision ID: 9bf9eef41b90
Revises: a9c9ad86496d
Create Date: 2026-12-31

- `feishu_open_id`：绑定的飞书账号 open_id（同一应用内唯一；一个飞书账号只能绑一个用户），
  飞书加急通知按它发消息。
- `feishu_name`：飞书账号显示名快照（只作展示；旧行为空串）。

两列只在「用户与权限」页由管理员从飞书通讯录选择账号时写入；已有数据不受影响。
可逆：downgrade 删唯一约束与两列。共用迁移链，创意服旧库下次部署时同样新增两列
（用户 2026-12-31 确认接受）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9bf9eef41b90"
down_revision: str | Sequence[str] | None = "a9c9ad86496d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("feishu_open_id", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("feishu_name", sa.String(length=64), server_default="", nullable=False)
        )
        batch_op.create_unique_constraint("uq_users_feishu_open_id", ["feishu_open_id"])


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_constraint("uq_users_feishu_open_id", type_="unique")
        batch_op.drop_column("feishu_name")
        batch_op.drop_column("feishu_open_id")
