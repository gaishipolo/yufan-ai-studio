"""柚柚兔投放明细落库模型：成片×日指标、成片档案、同步运行记录。

数据来源：每日定时用 yyt-cli 按单日窗口拉取 `qcProduce/getProduceVideo` 全量成片行，
按 `(stat_date, video_id)` 全量替换当天切片；维度（团队/小组/成员/分类/标签/状态）随
当天行保存快照，避免后续调整改写历史。透视/明细查询全部读这三张表，不再实时调 yyt-cli。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin


class YytVideoDaily(Base, TimestampMixin):
    """成片 × 统计日的投放与播放指标（含当天维度快照）。"""

    __tablename__ = "yyt_video_daily"
    __table_args__ = (
        Index("ix_yyt_video_daily_date", "stat_date"),
        Index("ix_yyt_video_daily_video", "video_id"),
        Index("ix_yyt_video_daily_team", "team_id"),
    )

    stat_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    video_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    video_name: Mapped[str] = mapped_column(
        String(255), default="", server_default="", nullable=False
    )

    team_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    team_name: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    group_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    group_name: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    author_id: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    author_name: Mapped[str] = mapped_column(
        String(80), default="", server_default="", nullable=False
    )
    cate1: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    cate2: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    cate3: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    tags: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    tag_ids: Mapped[str] = mapped_column(String(512), default="", server_default="", nullable=False)
    launch_status: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    launch_status_text: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    link_url: Mapped[str] = mapped_column(
        String(500), default="", server_default="", nullable=False
    )
    cover_path: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    video_path: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    material_ids: Mapped[str] = mapped_column(
        String(500), default="", server_default="", nullable=False
    )

    stat_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    pay_order_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    pay_order_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    show_cnt: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    click_cnt: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    convert_cnt: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    create_order_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    total_play: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    play_over: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    dy_like: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    dy_comment: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    video_follow_count_for_roi2: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    pay_order_coupon_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    real_pay_order_amount_for_roi2: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    total_pay_order_gmv_for_roi2: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    total_order_settle_amount_for_roi2_1h: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    total_order_settle_count_for_roi2_1h: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    total_order_settle_amount_for_roi2_14d: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    total_order_settle_count_for_roi2_14d: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    total_refund_order_gmv_for_roi2_1h_all: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    total_refund_order_count_for_roi2_1h: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    roi: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    click_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    convert_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    convert_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    pay_order_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    play_over_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    play_duration_2s_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    play_duration_3s_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    play_duration_5s_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    play_duration_10s_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    total_ecpm_for_roi2: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    total_order_settle_amount_roi: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True
    )
    total_order_settle_count_for_roi2_14d_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 4), nullable=True
    )
    total_refund_order_gmv_for_roi2_1h_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 4), nullable=True
    )

    raw: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    run_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class YytVideoDim(Base, TimestampMixin):
    """成片当前档案（名称/分类/标签/成员/状态），来自最近一次采集。"""

    __tablename__ = "yyt_video_dims"
    __table_args__ = (Index("ix_yyt_video_dims_team", "team_id"),)

    video_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    file_name: Mapped[str] = mapped_column(
        String(255), default="", server_default="", nullable=False
    )
    cover_path: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    video_path: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    link_url: Mapped[str] = mapped_column(
        String(500), default="", server_default="", nullable=False
    )
    cate1: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    cate2: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    cate3: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    tags: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    tag_ids: Mapped[str] = mapped_column(String(512), default="", server_default="", nullable=False)
    launch_status: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    launch_status_text: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    audit_reason: Mapped[str] = mapped_column(
        String(500), default="", server_default="", nullable=False
    )
    team_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    team_name: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    group_id: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    group_name: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    author_id: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    author_name: Mapped[str] = mapped_column(
        String(80), default="", server_default="", nullable=False
    )
    create_time: Mapped[str] = mapped_column(
        String(32), default="", server_default="", nullable=False
    )
    material_ids: Mapped[str] = mapped_column(
        String(500), default="", server_default="", nullable=False
    )
    first_seen_date: Mapped[str] = mapped_column(
        String(10), default="", server_default="", nullable=False
    )
    last_seen_date: Mapped[str] = mapped_column(
        String(10), default="", server_default="", nullable=False
    )


class YytSyncRun(Base, UUIDMixin, TimestampMixin):
    """一次按日采集的运行记录（成功/失败、条数、页数、错误）。"""

    __tablename__ = "yyt_sync_runs"
    __table_args__ = (
        Index("ix_yyt_sync_runs_stat_date", "stat_date"),
        Index("ix_yyt_sync_runs_started_at", "started_at"),
    )

    stat_date: Mapped[str] = mapped_column(
        String(10), default="", server_default="", nullable=False
    )
    trigger: Mapped[str] = mapped_column(
        String(16), default="schedule", server_default="schedule", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="running", server_default="running", nullable=False
    )
    rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    pages: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    error: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)
    request_id: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class YytVideoAsset(Base, TimestampMixin):
    """成片素材缓存记录：首次拉取后视频/封面落对象存储（S3/MinIO），后续直接读缓存。

    以 `video_id` 为主键；`*_source_path` 记录缓存对应的柚柚兔相对路径，
    路径变化（换版本/换文件）时视为未缓存并重新拉取。
    """

    __tablename__ = "yyt_video_assets"

    video_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    video_source_path: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    video_key: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    video_size: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    cover_source_path: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    cover_key: Mapped[str] = mapped_column(
        String(400), default="", server_default="", nullable=False
    )
    cover_size: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    cached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
