"""拆解报告证据包表：采集层原始信号（逐镜头多帧拼图、词级时间、语速/停顿）独立存档。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9e3c7d1f4a2"
down_revision: str | Sequence[str] | None = "d4e6a1b9c2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_report_evidence",
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("report_id", name=op.f("pk_teardown_report_evidence")),
    )
    op.create_index(
        op.f("ix_teardown_report_evidence_created_at"),
        "teardown_report_evidence",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_report_evidence_created_at"), table_name="teardown_report_evidence"
    )
    op.drop_table("teardown_report_evidence")
