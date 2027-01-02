"""审稿台（V9.2 11）：审稿单 P / 审稿批注 / 审稿状态流水。

Revision ID: f4d2b8c6a1e3
Revises: e3b9a1c7d5f2
Create Date: 2027-01-02

- 新建 teardown_review_orders（审稿单 P，每个版本唯一，Q 通过自动生成）、
  teardown_review_comments（批注，挂段+字段或案例/框架关）、
  teardown_review_events（建单/认领/通过/退回状态流水）；
- 不修改既有表，不删数据；P 编号复用 teardown_object_sequences（kind=P → P0001）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4d2b8c6a1e3"
down_revision: str | Sequence[str] | None = "e3b9a1c7d5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(name))


def upgrade() -> None:
    op.create_table(
        "teardown_review_orders",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("q_id", sa.String(length=32), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("assignee_id", sa.String(length=32), nullable=False),
        sa.Column("gates", sa.JSON(), nullable=False),
        sa.Column("checklist", sa.JSON(), nullable=False),
        sa.Column("submitted_by", sa.String(length=32), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary_note", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_review_orders")),
        sa.UniqueConstraint("code", name="uq_teardown_review_orders_code"),
        sa.UniqueConstraint("version_id", name="uq_teardown_review_orders_version"),
    )
    op.create_index(
        op.f("ix_teardown_review_orders_created_at"),
        "teardown_review_orders",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_review_orders_script"),
        "teardown_review_orders",
        ["script_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_review_orders_status"),
        "teardown_review_orders",
        ["status"],
        unique=False,
    )
    op.create_table(
        "teardown_review_comments",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("review_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("segment_key", sa.String(length=8), nullable=False),
        sa.Column("field", sa.String(length=16), nullable=False),
        sa.Column("issue", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("author_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_review_comments")),
    )
    op.create_index(
        op.f("ix_teardown_review_comments_created_at"),
        "teardown_review_comments",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_review_comments_review"),
        "teardown_review_comments",
        ["review_id"],
        unique=False,
    )
    op.create_table(
        "teardown_review_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("review_id", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=False),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("actor_id", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_review_events")),
    )
    op.create_index(
        op.f("ix_teardown_review_events_created_at"),
        "teardown_review_events",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_review_events_review"),
        "teardown_review_events",
        ["review_id"],
        unique=False,
    )


def downgrade() -> None:
    for table_name in (
        "teardown_review_events",
        "teardown_review_comments",
        "teardown_review_orders",
    ):
        if _has_table(table_name):
            op.drop_table(table_name)
