"""站内信（inbox）：消息主表 inbox_messages 与收件记录 inbox_receipts。

Revision ID: a9c9ad86496d
Revises: b3e7f1a9c2d4
Create Date: 2026-12-31

只给工作台产品（APP_PRODUCTS=workbench 或留空的全量模式）建表：
创意服（APP_PRODUCTS=creative）不加载 inbox 模块、消息主库在云端，
这条迁移在创意服上直接跳过，旧库不新增任何表（只推进 alembic_version）。

回滚：drop 这两张表。它们只存站内信（可丢的派生数据），删表不牵连业务表。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from core.product_modules import module_available

revision: str = "a9c9ad86496d"
down_revision: str | Sequence[str] | None = "b3e7f1a9c2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if not module_available("inbox"):
        # 创意服产品组合：不加载 inbox 模块，消息主库在云端，旧库不动。
        return
    op.create_table(
        "inbox_messages",
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("sender_id", sa.String(length=32), nullable=True),
        sa.Column("sender_name", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("link_url", sa.String(length=512), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inbox_messages")),
    )
    with op.batch_alter_table("inbox_messages", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_inbox_messages_created_at"), ["created_at"], unique=False
        )

    op.create_table(
        "inbox_receipts",
        sa.Column("message_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_id", sa.String(length=32), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inbox_receipts")),
        sa.UniqueConstraint(
            "message_id",
            "recipient_id",
            name="uq_inbox_receipts_message_recipient",
        ),
    )
    with op.batch_alter_table("inbox_receipts", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_inbox_receipts_created_at"), ["created_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inbox_receipts_message_id"), ["message_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_inbox_receipts_recipient_id"), ["recipient_id"], unique=False
        )


def downgrade() -> None:
    if not module_available("inbox"):
        return
    with op.batch_alter_table("inbox_receipts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_inbox_receipts_recipient_id"))
        batch_op.drop_index(batch_op.f("ix_inbox_receipts_message_id"))
        batch_op.drop_index(batch_op.f("ix_inbox_receipts_created_at"))
    op.drop_table("inbox_receipts")
    with op.batch_alter_table("inbox_messages", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_inbox_messages_created_at"))
    op.drop_table("inbox_messages")
