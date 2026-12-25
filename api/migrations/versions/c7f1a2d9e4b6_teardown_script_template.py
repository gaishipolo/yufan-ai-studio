"""拆解复刻脚本记录已封装的模板（template_key / template_name）。

云端工作台库清理时已删掉全部创意表（不含 teardown_scripts）：表在才加列，
两套库共用同一条迁移链，都能升到 head。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7f1a2d9e4b6"
down_revision: str | Sequence[str] | None = "b9e3c7d1f4a2"
branch_labels = None
depends_on = None


def _has_table() -> bool:
    return sa.inspect(op.get_bind()).has_table("teardown_scripts")


def upgrade() -> None:
    if not _has_table():
        return
    op.add_column(
        "teardown_scripts",
        sa.Column("template_key", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "teardown_scripts",
        sa.Column("template_name", sa.String(length=160), nullable=False, server_default=""),
    )


def downgrade() -> None:
    if not _has_table():
        return
    with op.batch_alter_table("teardown_scripts") as batch:
        batch.drop_column("template_name")
        batch.drop_column("template_key")
