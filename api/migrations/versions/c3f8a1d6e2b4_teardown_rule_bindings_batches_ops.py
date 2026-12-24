"""拆解规则绑定与批次运行字段（Phase 2）：规则绑定表 + 批次来源/报告关联/模板摘要列。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3f8a1d6e2b4"
down_revision: str | Sequence[str] | None = "b7e4c2a9d6f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_rule_bindings",
        sa.Column("product_id", sa.String(length=32), nullable=False),
        sa.Column("template_id", sa.String(length=32), nullable=False),
        sa.Column("updated_by", sa.String(length=32), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("product_id", name=op.f("pk_teardown_rule_bindings")),
    )
    op.create_index(
        op.f("ix_teardown_rule_bindings_created_at"),
        "teardown_rule_bindings",
        ["created_at"],
        unique=False,
    )
    op.add_column(
        "teardown_batches",
        sa.Column("parent_batch_id", sa.String(length=32), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_batch_items",
        sa.Column("report_id", sa.String(length=32), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_reports",
        sa.Column("template_digest", sa.String(length=64), server_default="", nullable=False),
    )
    # Phase 1 建的存量批次状态是 imported，统一成 pending（start 也兼容 imported 别名）。
    op.execute("UPDATE teardown_batches SET status = 'pending' WHERE status = 'imported'")


def downgrade() -> None:
    op.drop_column("teardown_reports", "template_digest")
    op.drop_column("teardown_batch_items", "report_id")
    op.drop_column("teardown_batches", "parent_batch_id")
    op.drop_index(op.f("ix_teardown_rule_bindings_created_at"), table_name="teardown_rule_bindings")
    op.drop_table("teardown_rule_bindings")
