"""脚本库审核：teardown_script_comments + teardown_script_status_logs。

Revision ID: b5c8d2e4f6a9
Revises: e2b6c9d4a7f1
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5c8d2e4f6a9"
down_revision: str | Sequence[str] | None = "e2b6c9d4a7f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_script_comments",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("shot_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("author_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_comments")),
    )
    op.create_index(
        op.f("ix_teardown_script_comments_created_at"),
        "teardown_script_comments",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_comments_script"),
        "teardown_script_comments",
        ["script_id"],
        unique=False,
    )
    op.create_table(
        "teardown_script_status_logs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=False),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("actor_id", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_status_logs")),
    )
    op.create_index(
        op.f("ix_teardown_script_status_logs_created_at"),
        "teardown_script_status_logs",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_status_logs_script"),
        "teardown_script_status_logs",
        ["script_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_script_status_logs_script"), table_name="teardown_script_status_logs"
    )
    op.drop_index(
        op.f("ix_teardown_script_status_logs_created_at"),
        table_name="teardown_script_status_logs",
    )
    op.drop_table("teardown_script_status_logs")
    op.drop_index(op.f("ix_teardown_script_comments_script"), table_name="teardown_script_comments")
    op.drop_index(
        op.f("ix_teardown_script_comments_created_at"), table_name="teardown_script_comments"
    )
    op.drop_table("teardown_script_comments")
