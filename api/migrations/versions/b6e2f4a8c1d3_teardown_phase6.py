"""Phase 6：数据契约摘要、分享链接与一次性入口票据。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6e2f4a8c1d3"
down_revision: str | Sequence[str] | None = "a5d8c2e4f6b7"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    for table in ("teardown_reports", "teardown_batches", "teardown_metric_snapshots"):
        op.add_column(
            table,
            sa.Column("contract_digest", sa.String(length=32), server_default="", nullable=False),
        )

    op.create_table(
        "teardown_share_links",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), server_default="", nullable=False),
        sa.Column("scope_type", sa.String(length=16), server_default="all", nullable=False),
        sa.Column("scope_item_ids", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("writable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("use_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by", sa.String(length=32), server_default="", nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_share_links")),
        sa.UniqueConstraint("token_hash", name="uq_teardown_share_links_token"),
    )
    op.create_index(
        "ix_teardown_share_links_token", "teardown_share_links", ["token_hash"], unique=False
    )
    op.create_index(
        op.f("ix_teardown_share_links_created_at"),
        "teardown_share_links",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "teardown_share_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("link_id", sa.String(length=32), nullable=False),
        sa.Column("event", sa.String(length=24), nullable=False),
        sa.Column("detail", sa.String(length=200), server_default="", nullable=False),
        sa.Column("client_ip", sa.String(length=64), server_default="", nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_share_events")),
    )
    op.create_index(
        "ix_teardown_share_events_link", "teardown_share_events", ["link_id"], unique=False
    )
    op.create_index(
        op.f("ix_teardown_share_events_created_at"),
        "teardown_share_events",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "teardown_entry_tickets",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("ticket_hash", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("scope_type", sa.String(length=16), server_default="all", nullable=False),
        sa.Column("scope_item_ids", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by", sa.String(length=32), server_default="", nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_entry_tickets")),
        sa.UniqueConstraint("ticket_hash", name="uq_teardown_entry_tickets_hash"),
    )
    op.create_index(
        "ix_teardown_entry_tickets_hash", "teardown_entry_tickets", ["ticket_hash"], unique=False
    )
    op.create_index(
        op.f("ix_teardown_entry_tickets_created_at"),
        "teardown_entry_tickets",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_teardown_entry_tickets_created_at"), table_name="teardown_entry_tickets")
    op.drop_index("ix_teardown_entry_tickets_hash", table_name="teardown_entry_tickets")
    op.drop_table("teardown_entry_tickets")
    op.drop_index(op.f("ix_teardown_share_events_created_at"), table_name="teardown_share_events")
    op.drop_index("ix_teardown_share_events_link", table_name="teardown_share_events")
    op.drop_table("teardown_share_events")
    op.drop_index(op.f("ix_teardown_share_links_created_at"), table_name="teardown_share_links")
    op.drop_index("ix_teardown_share_links_token", table_name="teardown_share_links")
    op.drop_table("teardown_share_links")
    for table in ("teardown_metric_snapshots", "teardown_batches", "teardown_reports"):
        op.drop_column(table, "contract_digest")
