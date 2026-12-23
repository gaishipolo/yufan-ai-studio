"""拆解报告 AI 原值表：teardown_report_originals（一目标一行）。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7d2e9f4a1b3"
down_revision: str | Sequence[str] | None = "b4e8d3c1f2a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_report_originals",
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("target_key", sa.String(length=120), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("badge", sa.String(length=16), server_default="", nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_report_originals")),
        sa.UniqueConstraint(
            "report_id",
            "kind",
            "target_key",
            name="uq_teardown_report_originals_target",
        ),
    )
    op.create_index(
        op.f("ix_teardown_report_originals_created_at"),
        "teardown_report_originals",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_report_originals_report",
        "teardown_report_originals",
        ["report_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_teardown_report_originals_report", table_name="teardown_report_originals"
    )
    op.drop_index(
        op.f("ix_teardown_report_originals_created_at"),
        table_name="teardown_report_originals",
    )
    op.drop_table("teardown_report_originals")
