"""拆解报告反馈表：teardown_report_feedback（点踩 + 评价，每用户每报告一条）。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3f7c2d9e5b1"
down_revision: str | Sequence[str] | None = "f2b8d4e6a1c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_report_feedback",
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_report_feedback")),
        sa.UniqueConstraint(
            "report_id", "user_id", name=op.f("uq_teardown_report_feedback_report_user")
        ),
    )
    op.create_index(
        op.f("ix_teardown_report_feedback_created_at"),
        "teardown_report_feedback",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_report_feedback_report",
        "teardown_report_feedback",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_report_feedback_item",
        "teardown_report_feedback",
        ["item_id"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_report_feedback_user",
        "teardown_report_feedback",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_teardown_report_feedback_user", table_name="teardown_report_feedback")
    op.drop_index("ix_teardown_report_feedback_item", table_name="teardown_report_feedback")
    op.drop_index("ix_teardown_report_feedback_report", table_name="teardown_report_feedback")
    op.drop_index(
        op.f("ix_teardown_report_feedback_created_at"), table_name="teardown_report_feedback"
    )
    op.drop_table("teardown_report_feedback")
