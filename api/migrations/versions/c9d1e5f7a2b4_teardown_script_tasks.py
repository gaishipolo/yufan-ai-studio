"""脚本库派发：teardown_script_tasks + teardown_script_task_logs。

Revision ID: c9d1e5f7a2b4
Revises: b5c8d2e4f6a9
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d1e5f7a2b4"
down_revision: str | Sequence[str] | None = "b5c8d2e4f6a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_script_tasks",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("due_date", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_tasks")),
    )
    op.create_index(
        op.f("ix_teardown_script_tasks_created_at"),
        "teardown_script_tasks",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_tasks_script"),
        "teardown_script_tasks",
        ["script_id"],
        unique=False,
    )
    op.create_table(
        "teardown_script_task_logs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=False),
        sa.Column("to_status", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_task_logs")),
    )
    op.create_index(
        op.f("ix_teardown_script_task_logs_created_at"),
        "teardown_script_task_logs",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_script_task_logs_task"),
        "teardown_script_task_logs",
        ["task_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_teardown_script_task_logs_task"), table_name="teardown_script_task_logs"
    )
    op.drop_index(
        op.f("ix_teardown_script_task_logs_created_at"), table_name="teardown_script_task_logs"
    )
    op.drop_table("teardown_script_task_logs")
    op.drop_index(op.f("ix_teardown_script_tasks_script"), table_name="teardown_script_tasks")
    op.drop_index(op.f("ix_teardown_script_tasks_created_at"), table_name="teardown_script_tasks")
    op.drop_table("teardown_script_tasks")
