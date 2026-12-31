"""任务单通用后端 + 待办表 + 用户岗位字段。

Revision ID: b7177b2a307d
Revises: 9bf9eef41b90
Create Date: 2026-12-31

- `users.job_roles`（岗位，多选逗号串）：公共字段，所有产品组合都加。
- `inbox_todos`：待办表，只给工作台产品（加载 inbox 模块）建；创意服跳过。
- `task_orders` / `task_order_steps`：任务单两张表，只给工作台产品（加载 task_order 模块）建。
已有数据不受影响；downgrade 按同样门控删表、删列（可逆）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from core.product_modules import module_available

revision: str = "b7177b2a307d"
down_revision: str | Sequence[str] | None = "9bf9eef41b90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if module_available("inbox"):
        op.create_table(
            "inbox_todos",
            sa.Column("user_id", sa.String(length=32), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("link_url", sa.String(length=512), nullable=True),
            sa.Column("source", sa.String(length=32), nullable=False),
            sa.Column("task_order_id", sa.String(length=32), nullable=True),
            sa.Column("step_id", sa.String(length=32), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_inbox_todos")),
        )
        with op.batch_alter_table("inbox_todos", schema=None) as batch_op:
            batch_op.create_index(
                batch_op.f("ix_inbox_todos_created_at"), ["created_at"], unique=False
            )
            batch_op.create_index(
                batch_op.f("ix_inbox_todos_status"), ["status"], unique=False
            )
            batch_op.create_index(
                batch_op.f("ix_inbox_todos_step_id"), ["step_id"], unique=False
            )
            batch_op.create_index(
                batch_op.f("ix_inbox_todos_task_order_id"),
                ["task_order_id"],
                unique=False,
            )
            batch_op.create_index(
                batch_op.f("ix_inbox_todos_user_id"), ["user_id"], unique=False
            )

    if module_available("task_order"):
        op.create_table(
            "task_order_steps",
            sa.Column("task_order_id", sa.String(length=32), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=64), nullable=False),
            sa.Column("assignee_id", sa.String(length=32), nullable=True),
            sa.Column("reviewer_id", sa.String(length=32), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("review_note", sa.String(length=500), nullable=False),
            sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_task_order_steps")),
            sa.UniqueConstraint(
                "task_order_id", "seq", name="uq_task_order_steps_order_seq"
            ),
        )
        with op.batch_alter_table("task_order_steps", schema=None) as batch_op:
            batch_op.create_index(
                batch_op.f("ix_task_order_steps_assignee_id"),
                ["assignee_id"],
                unique=False,
            )
            batch_op.create_index(
                batch_op.f("ix_task_order_steps_created_at"),
                ["created_at"],
                unique=False,
            )
            batch_op.create_index(
                batch_op.f("ix_task_order_steps_task_order_id"),
                ["task_order_id"],
                unique=False,
            )
        op.create_table(
            "task_orders",
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("priority", sa.String(length=8), nullable=False),
            sa.Column("creator_id", sa.String(length=32), nullable=False),
            sa.Column("assignee_id", sa.String(length=32), nullable=True),
            sa.Column("reviewer_id", sa.String(length=32), nullable=True),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_task_orders")),
        )
        with op.batch_alter_table("task_orders", schema=None) as batch_op:
            batch_op.create_index(
                batch_op.f("ix_task_orders_assignee_id"),
                ["assignee_id"],
                unique=False,
            )
            batch_op.create_index(
                batch_op.f("ix_task_orders_created_at"), ["created_at"], unique=False
            )
            batch_op.create_index(
                batch_op.f("ix_task_orders_creator_id"), ["creator_id"], unique=False
            )
            batch_op.create_index(
                batch_op.f("ix_task_orders_reviewer_id"), ["reviewer_id"], unique=False
            )
            batch_op.create_index(
                batch_op.f("ix_task_orders_status"), ["status"], unique=False
            )

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("job_roles", sa.String(length=128), server_default="", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("job_roles")

    if module_available("task_order"):
        with op.batch_alter_table("task_orders", schema=None) as batch_op:
            batch_op.drop_index(batch_op.f("ix_task_orders_status"))
            batch_op.drop_index(batch_op.f("ix_task_orders_reviewer_id"))
            batch_op.drop_index(batch_op.f("ix_task_orders_creator_id"))
            batch_op.drop_index(batch_op.f("ix_task_orders_created_at"))
            batch_op.drop_index(batch_op.f("ix_task_orders_assignee_id"))
        op.drop_table("task_orders")
        with op.batch_alter_table("task_order_steps", schema=None) as batch_op:
            batch_op.drop_index(batch_op.f("ix_task_order_steps_task_order_id"))
            batch_op.drop_index(batch_op.f("ix_task_order_steps_created_at"))
            batch_op.drop_index(batch_op.f("ix_task_order_steps_assignee_id"))
        op.drop_table("task_order_steps")

    if module_available("inbox"):
        with op.batch_alter_table("inbox_todos", schema=None) as batch_op:
            batch_op.drop_index(batch_op.f("ix_inbox_todos_user_id"))
            batch_op.drop_index(batch_op.f("ix_inbox_todos_task_order_id"))
            batch_op.drop_index(batch_op.f("ix_inbox_todos_step_id"))
            batch_op.drop_index(batch_op.f("ix_inbox_todos_status"))
            batch_op.drop_index(batch_op.f("ix_inbox_todos_created_at"))
        op.drop_table("inbox_todos")
