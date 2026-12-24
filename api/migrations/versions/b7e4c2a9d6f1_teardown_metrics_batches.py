"""投放数据底座：素材表现快照、导入批次 / 明细 / 事件；创意条目增加投放字段。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7e4c2a9d6f1"
down_revision: str | Sequence[str] | None = "f3a7c2b9e6d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_metric_snapshots",
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("batch_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("video_id", sa.String(length=100), nullable=False),
        sa.Column("title", sa.String(length=255), server_default="", nullable=False),
        sa.Column("period_start", sa.String(length=10), server_default="", nullable=False),
        sa.Column("period_end", sa.String(length=10), server_default="", nullable=False),
        sa.Column("author_type", sa.Integer(), server_default="0", nullable=False),
        sa.Column("author_id", sa.String(length=64), server_default="", nullable=False),
        sa.Column("author_name", sa.String(length=80), server_default="", nullable=False),
        sa.Column("row_no", sa.Integer(), server_default="0", nullable=False),
        sa.Column("source_sheet", sa.String(length=80), server_default="", nullable=False),
        sa.Column("excluded", sa.String(length=40), server_default="", nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=32), server_default="", nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_metric_snapshots")),
        sa.UniqueConstraint(
            "source",
            "batch_id",
            "video_id",
            "period_start",
            "period_end",
            "author_type",
            "author_id",
            "source_sheet",
            "row_no",
            name="uq_teardown_metric_snapshot",
        ),
    )
    op.create_index(
        op.f("ix_teardown_metric_snapshots_created_at"),
        "teardown_metric_snapshots",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_metric_video",
        "teardown_metric_snapshots",
        ["video_id"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_metric_batch",
        "teardown_metric_snapshots",
        ["batch_id"],
        unique=False,
    )
    op.create_table(
        "teardown_batches",
        sa.Column("name", sa.String(length=180), server_default="", nullable=False),
        sa.Column("source", sa.String(length=16), server_default="excel", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="imported", nullable=False),
        sa.Column("created_by", sa.String(length=32), server_default="", nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("source_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("excluded_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("invalid_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("item_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("source_sha256", sa.String(length=64), server_default="", nullable=False),
        sa.Column("raw_key", sa.String(length=512), server_default="", nullable=False),
        sa.Column("file_name", sa.String(length=255), server_default="", nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_batches")),
    )
    op.create_index(
        op.f("ix_teardown_batches_created_at"),
        "teardown_batches",
        ["created_at"],
        unique=False,
    )
    op.create_table(
        "teardown_batch_items",
        sa.Column("batch_id", sa.String(length=32), nullable=False),
        sa.Column("video_id", sa.String(length=100), nullable=False),
        sa.Column("title", sa.String(length=255), server_default="", nullable=False),
        sa.Column("state", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("item_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("record", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(length=300), server_default="", nullable=False),
        sa.Column("last_failure", sa.String(length=300), server_default="", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lease", sa.String(length=32), server_default="", nullable=False),
        sa.Column("after", sa.Float(), server_default="0", nullable=False),
        sa.Column("info", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_batch_items")),
        sa.UniqueConstraint("batch_id", "video_id", name="uq_teardown_batch_item"),
    )
    op.create_index(
        op.f("ix_teardown_batch_items_created_at"),
        "teardown_batch_items",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_batch_item_batch",
        "teardown_batch_items",
        ["batch_id"],
        unique=False,
    )
    op.create_table(
        "teardown_batch_events",
        sa.Column("batch_id", sa.String(length=32), nullable=False),
        sa.Column("video_id", sa.String(length=100), server_default="", nullable=False),
        sa.Column("event", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=300), server_default="", nullable=False),
        sa.Column("created_by", sa.String(length=32), server_default="", nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_batch_events")),
    )
    op.create_index(
        op.f("ix_teardown_batch_events_created_at"),
        "teardown_batch_events",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_batch_event_batch",
        "teardown_batch_events",
        ["batch_id"],
        unique=False,
    )
    op.add_column(
        "teardown_items",
        sa.Column("period", sa.String(length=80), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_items",
        sa.Column("yyt_video_id", sa.String(length=100), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_items",
        sa.Column("match_status", sa.String(length=16), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("teardown_items", "match_status")
    op.drop_column("teardown_items", "yyt_video_id")
    op.drop_column("teardown_items", "period")
    op.drop_index("ix_teardown_batch_event_batch", table_name="teardown_batch_events")
    op.drop_index(op.f("ix_teardown_batch_events_created_at"), table_name="teardown_batch_events")
    op.drop_table("teardown_batch_events")
    op.drop_index("ix_teardown_batch_item_batch", table_name="teardown_batch_items")
    op.drop_index(op.f("ix_teardown_batch_items_created_at"), table_name="teardown_batch_items")
    op.drop_table("teardown_batch_items")
    op.drop_index(op.f("ix_teardown_batches_created_at"), table_name="teardown_batches")
    op.drop_table("teardown_batches")
    op.drop_index("ix_teardown_metric_batch", table_name="teardown_metric_snapshots")
    op.drop_index("ix_teardown_metric_video", table_name="teardown_metric_snapshots")
    op.drop_index(op.f("ix_teardown_metric_snapshots_created_at"), table_name="teardown_metric_snapshots")
    op.drop_table("teardown_metric_snapshots")
