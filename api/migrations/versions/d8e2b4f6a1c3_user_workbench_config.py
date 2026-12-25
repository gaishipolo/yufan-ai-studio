"""用户个人资料新增 AI 工作台账号（账号 / 加密密码，作用于当前用户）。

工作台地址是全局配置（运维面板 runtime_settings 的 WORKBENCH_BASE_URL），不放个人资料。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8e2b4f6a1c3"
down_revision: str | Sequence[str] | None = "c7f1a2d9e4b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("workbench_username", sa.String(length=128), nullable=False, server_default=""),
    )
    op.add_column(
        "users",
        sa.Column(
            "workbench_password_enc", sa.String(length=1024), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("workbench_password_enc")
        batch.drop_column("workbench_username")
