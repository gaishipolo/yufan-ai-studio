"""export: 同参数只允许一个活跃导出

Revision ID: e5b7d1a30c62
Revises: d2a6c8f01b47
Create Date: 2026-11-29 18:00:00.000000

应用层判重是 check-then-insert：两个并发请求都读到「没有活跃行」就各建一条，
同一份 100k 行数据被 worker 跑两遍。部分唯一索引
（`status IN ('queued','running')`）把并发收口到数据库。
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5b7d1a30c62"
down_revision: Union[str, Sequence[str], None] = "d2a6c8f01b47"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "exports",
        sa.Column("params_digest", sa.String(length=64), nullable=False, server_default=""),
    )
    # 历史行没有摘要：用 id 占位（每行唯一），不制造假冲突。
    op.execute("UPDATE exports SET params_digest = id WHERE params_digest = ''")
    op.create_index(
        "uq_exports_active_params",
        "exports",
        ["requested_by", "data_source", "params_digest"],
        unique=True,
        sqlite_where=sa.text("status IN ('queued','running')"),
        postgresql_where=sa.text("status IN ('queued','running')"),
    )


def downgrade() -> None:
    op.drop_index("uq_exports_active_params", table_name="exports")
    op.drop_column("exports", "params_digest")
