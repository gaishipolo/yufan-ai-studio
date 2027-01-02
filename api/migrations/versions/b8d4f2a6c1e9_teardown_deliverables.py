"""成片（V9.2 06）：成片回填表 teardown_deliverables。

Revision ID: b8d4f2a6c1e9
Revises: a7c3e9f1d4b6
Create Date: 2027-01-02

- 新建 teardown_deliverables：归属制作单 W 与锁定脚本版本，记录链接/上传文件、
  实际做法、时长、回填人/时间、备注；同一 W 可多条成片；
- 不修改既有表，不删数据；F 编号复用 teardown_object_sequences（kind=F → F0001）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f2a6c1e9"
down_revision: str | Sequence[str] | None = "a7c3e9f1d4b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(name))


def upgrade() -> None:
    op.create_table(
        "teardown_deliverables",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("link_url", sa.String(length=1000), nullable=False),
        sa.Column("storage_key", sa.String(length=300), nullable=False),
        sa.Column("file_name", sa.String(length=200), nullable=False),
        sa.Column("actual_method", sa.String(length=16), nullable=False),
        sa.Column("duration_sec", sa.Float(), nullable=True),
        sa.Column("delivered_by", sa.String(length=32), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("recheck_status", sa.String(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_deliverables")),
        sa.UniqueConstraint("code", name="uq_teardown_deliverables_code"),
    )
    op.create_index(
        op.f("ix_teardown_deliverables_created_at"),
        "teardown_deliverables",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_deliverables_script"),
        "teardown_deliverables",
        ["script_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_deliverables_work_order"),
        "teardown_deliverables",
        ["work_order_id"],
        unique=False,
    )


def downgrade() -> None:
    if _has_table("teardown_deliverables"):
        op.drop_table("teardown_deliverables")
