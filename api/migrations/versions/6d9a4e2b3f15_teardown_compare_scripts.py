"""teardown：拆片对比与同款脚本草稿两张表。

Revision ID: 6d9a4e2b3f15
Revises: 5c8f3d1a2e04
Create Date: 2026-12-15 17:20:00

纯新增：
- teardown_comparisons：两条报告的异步对比（running/succeeded/failed）+ 结论 JSON；
- teardown_scripts：同款脚本草稿（brief / script JSON，可编辑保存）。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "6d9a4e2b3f15"
down_revision: str | Sequence[str] | None = "5c8f3d1a2e04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teardown_comparisons",
        sa.Column("left_report_id", sa.String(length=32), nullable=False),
        sa.Column("right_report_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("conclusion", sa.JSON(), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("error_message", sa.String(length=300), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_comparisons")),
    )
    with op.batch_alter_table("teardown_comparisons", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_teardown_comparisons_created_at"), ["created_at"], unique=False
        )

    op.create_table(
        "teardown_scripts",
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("brief", sa.JSON(), nullable=False),
        sa.Column("script", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_scripts")),
    )
    with op.batch_alter_table("teardown_scripts", schema=None) as batch_op:
        batch_op.create_index("ix_teardown_scripts_report", ["report_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_teardown_scripts_created_at"), ["created_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("teardown_scripts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_teardown_scripts_created_at"))
        batch_op.drop_index("ix_teardown_scripts_report")

    op.drop_table("teardown_scripts")
    with op.batch_alter_table("teardown_comparisons", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_teardown_comparisons_created_at"))

    op.drop_table("teardown_comparisons")
