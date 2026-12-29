"""柚柚兔投放日明细：成片日指标、成片档案与同步运行记录。

Revision ID: e9a3c5d7f2b1
Revises: d8e2b4f6a1c3
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9a3c5d7f2b1"
down_revision: str | Sequence[str] | None = "d8e2b4f6a1c3"
branch_labels = None
depends_on = None


def _daily_columns() -> list[sa.Column[object]]:
    return [
        sa.Column("stat_date", sa.String(length=10), nullable=False),
        sa.Column("video_id", sa.String(length=64), nullable=False),
        sa.Column("video_name", sa.String(length=255), server_default="", nullable=False),
        sa.Column("team_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("team_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("group_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("group_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("author_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("author_name", sa.String(length=80), server_default="", nullable=False),
        sa.Column("cate1", sa.String(length=80), server_default="", nullable=False),
        sa.Column("cate2", sa.String(length=80), server_default="", nullable=False),
        sa.Column("cate3", sa.String(length=80), server_default="", nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("tag_ids", sa.String(length=512), server_default="", nullable=False),
        sa.Column("launch_status", sa.Integer(), server_default="0", nullable=False),
        sa.Column("launch_status_text", sa.String(length=32), server_default="", nullable=False),
        sa.Column("link_url", sa.String(length=500), server_default="", nullable=False),
        sa.Column("cover_path", sa.String(length=400), server_default="", nullable=False),
        sa.Column("video_path", sa.String(length=400), server_default="", nullable=False),
        sa.Column("material_ids", sa.String(length=500), server_default="", nullable=False),
        sa.Column(
            "stat_cost", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False
        ),
        sa.Column(
            "pay_order_amount",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column("pay_order_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("show_cnt", sa.Integer(), server_default="0", nullable=False),
        sa.Column("click_cnt", sa.Integer(), server_default="0", nullable=False),
        sa.Column("convert_cnt", sa.Integer(), server_default="0", nullable=False),
        sa.Column("create_order_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_play", sa.Integer(), server_default="0", nullable=False),
        sa.Column("play_over", sa.Integer(), server_default="0", nullable=False),
        sa.Column("dy_like", sa.Integer(), server_default="0", nullable=False),
        sa.Column("dy_comment", sa.Integer(), server_default="0", nullable=False),
        sa.Column("video_follow_count_for_roi2", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "pay_order_coupon_amount",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "real_pay_order_amount_for_roi2",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_pay_order_gmv_for_roi2",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_order_settle_amount_for_roi2_1h",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_order_settle_count_for_roi2_1h",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_order_settle_amount_for_roi2_14d",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_order_settle_count_for_roi2_14d",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_refund_order_gmv_for_roi2_1h_all",
            sa.Numeric(precision=18, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_refund_order_count_for_roi2_1h",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("roi", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("click_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("convert_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("convert_cost", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("pay_order_cost", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("play_over_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("play_duration_2s_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("play_duration_3s_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("play_duration_5s_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("play_duration_10s_rate", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("total_ecpm_for_roi2", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column(
            "total_order_settle_amount_roi", sa.Numeric(precision=14, scale=4), nullable=True
        ),
        sa.Column(
            "total_order_settle_count_for_roi2_14d_rate",
            sa.Numeric(precision=10, scale=4),
            nullable=True,
        ),
        sa.Column(
            "total_refund_order_gmv_for_roi2_1h_rate",
            sa.Numeric(precision=10, scale=4),
            nullable=True,
        ),
        sa.Column("raw", sa.JSON(), nullable=False),
        sa.Column("run_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("stat_date", "video_id", name=op.f("pk_yyt_video_daily")),
    ]


def upgrade() -> None:
    op.create_table("yyt_video_daily", *_daily_columns())
    op.create_index("ix_yyt_video_daily_date", "yyt_video_daily", ["stat_date"], unique=False)
    op.create_index("ix_yyt_video_daily_video", "yyt_video_daily", ["video_id"], unique=False)
    op.create_index("ix_yyt_video_daily_team", "yyt_video_daily", ["team_id"], unique=False)
    op.create_index(
        op.f("ix_yyt_video_daily_created_at"), "yyt_video_daily", ["created_at"], unique=False
    )

    op.create_table(
        "yyt_video_dims",
        sa.Column("video_id", sa.String(length=64), nullable=False),
        sa.Column("file_name", sa.String(length=255), server_default="", nullable=False),
        sa.Column("cover_path", sa.String(length=400), server_default="", nullable=False),
        sa.Column("video_path", sa.String(length=400), server_default="", nullable=False),
        sa.Column("link_url", sa.String(length=500), server_default="", nullable=False),
        sa.Column("cate1", sa.String(length=80), server_default="", nullable=False),
        sa.Column("cate2", sa.String(length=80), server_default="", nullable=False),
        sa.Column("cate3", sa.String(length=80), server_default="", nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("tag_ids", sa.String(length=512), server_default="", nullable=False),
        sa.Column("launch_status", sa.Integer(), server_default="0", nullable=False),
        sa.Column("launch_status_text", sa.String(length=32), server_default="", nullable=False),
        sa.Column("audit_reason", sa.String(length=500), server_default="", nullable=False),
        sa.Column("team_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("team_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("group_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("group_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("author_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("author_name", sa.String(length=80), server_default="", nullable=False),
        sa.Column("create_time", sa.String(length=32), server_default="", nullable=False),
        sa.Column("material_ids", sa.String(length=500), server_default="", nullable=False),
        sa.Column("first_seen_date", sa.String(length=10), server_default="", nullable=False),
        sa.Column("last_seen_date", sa.String(length=10), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("video_id", name=op.f("pk_yyt_video_dims")),
    )
    op.create_index("ix_yyt_video_dims_team", "yyt_video_dims", ["team_id"], unique=False)
    op.create_index(
        op.f("ix_yyt_video_dims_created_at"), "yyt_video_dims", ["created_at"], unique=False
    )

    op.create_table(
        "yyt_sync_runs",
        sa.Column("stat_date", sa.String(length=10), server_default="", nullable=False),
        sa.Column("trigger", sa.String(length=16), server_default="schedule", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="running", nullable=False),
        sa.Column("rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("pages", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(length=500), server_default="", nullable=False),
        sa.Column("request_id", sa.String(length=64), server_default="", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_yyt_sync_runs")),
    )
    op.create_index("ix_yyt_sync_runs_stat_date", "yyt_sync_runs", ["stat_date"], unique=False)
    op.create_index("ix_yyt_sync_runs_started_at", "yyt_sync_runs", ["started_at"], unique=False)
    op.create_index(
        op.f("ix_yyt_sync_runs_created_at"), "yyt_sync_runs", ["created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_yyt_sync_runs_created_at"), table_name="yyt_sync_runs")
    op.drop_index("ix_yyt_sync_runs_started_at", table_name="yyt_sync_runs")
    op.drop_index("ix_yyt_sync_runs_stat_date", table_name="yyt_sync_runs")
    op.drop_table("yyt_sync_runs")
    op.drop_index(op.f("ix_yyt_video_dims_created_at"), table_name="yyt_video_dims")
    op.drop_index("ix_yyt_video_dims_team", table_name="yyt_video_dims")
    op.drop_table("yyt_video_dims")
    op.drop_index(op.f("ix_yyt_video_daily_created_at"), table_name="yyt_video_daily")
    op.drop_index("ix_yyt_video_daily_team", table_name="yyt_video_daily")
    op.drop_index("ix_yyt_video_daily_video", table_name="yyt_video_daily")
    op.drop_index("ix_yyt_video_daily_date", table_name="yyt_video_daily")
    op.drop_table("yyt_video_daily")
