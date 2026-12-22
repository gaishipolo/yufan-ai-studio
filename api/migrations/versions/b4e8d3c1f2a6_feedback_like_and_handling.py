"""拆解报告反馈扩展：点赞/点踩二选一 + 点踩处理状态（运维闭环）。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4e8d3c1f2a6"
down_revision: str | Sequence[str] | None = "a3f7c2d9e5b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teardown_report_feedback",
        sa.Column("kind", sa.String(length=16), server_default="dislike", nullable=False),
    )
    op.add_column(
        "teardown_report_feedback",
        sa.Column("handled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "teardown_report_feedback",
        sa.Column("handled_note", sa.Text(), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_report_feedback",
        sa.Column("handled_by", sa.String(length=32), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_report_feedback",
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("teardown_report_feedback") as batch:
        batch.drop_column("handled_at")
        batch.drop_column("handled_by")
        batch.drop_column("handled_note")
        batch.drop_column("handled")
        batch.drop_column("kind")
