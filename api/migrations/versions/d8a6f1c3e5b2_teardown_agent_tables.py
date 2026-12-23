"""AI 洞察 Agent：会话线程、对话轮次与已存洞察三张表。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8a6f1c3e5b2"
down_revision: str | Sequence[str] | None = "f4c2a8e6d1b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_agent_threads",
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("scope_product_id", sa.String(length=32), nullable=False),
        sa.Column("scope_competitor_id", sa.String(length=32), nullable=False),
        sa.Column("scope_ownership_kind", sa.String(length=16), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_agent_threads")),
    )
    op.create_index(
        op.f("ix_teardown_agent_threads_created_at"),
        "teardown_agent_threads",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_agent_threads_updated",
        "teardown_agent_threads",
        ["updated_at"],
        unique=False,
    )

    op.create_table(
        "teardown_agent_messages",
        sa.Column("thread_id", sa.String(length=32), nullable=False),
        sa.Column("turn_index", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_message", sa.String(length=300), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("cards", sa.JSON(), nullable=False),
        sa.Column("bad_cites", sa.JSON(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("llm_calls", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_agent_messages")),
        sa.UniqueConstraint(
            "thread_id", "turn_index", name="uq_teardown_agent_messages_turn"
        ),
    )
    op.create_index(
        op.f("ix_teardown_agent_messages_created_at"),
        "teardown_agent_messages",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_agent_messages_thread",
        "teardown_agent_messages",
        ["thread_id"],
        unique=False,
    )

    op.create_table(
        "teardown_agent_insights",
        sa.Column("thread_id", sa.String(length=32), nullable=False),
        sa.Column("message_id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=60), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("cards", sa.JSON(), nullable=False),
        sa.Column("scope_product_id", sa.String(length=32), nullable=False),
        sa.Column("scope_competitor_id", sa.String(length=32), nullable=False),
        sa.Column("scope_ownership_kind", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_agent_insights")),
    )
    op.create_index(
        op.f("ix_teardown_agent_insights_created_at"),
        "teardown_agent_insights",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_agent_insights_thread",
        "teardown_agent_insights",
        ["thread_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_teardown_agent_insights_thread", table_name="teardown_agent_insights"
    )
    op.drop_index(
        op.f("ix_teardown_agent_insights_created_at"),
        table_name="teardown_agent_insights",
    )
    op.drop_table("teardown_agent_insights")
    op.drop_index("ix_teardown_agent_messages_thread", table_name="teardown_agent_messages")
    op.drop_index(
        op.f("ix_teardown_agent_messages_created_at"),
        table_name="teardown_agent_messages",
    )
    op.drop_table("teardown_agent_messages")
    op.drop_index("ix_teardown_agent_threads_updated", table_name="teardown_agent_threads")
    op.drop_index(
        op.f("ix_teardown_agent_threads_created_at"), table_name="teardown_agent_threads"
    )
    op.drop_table("teardown_agent_threads")
