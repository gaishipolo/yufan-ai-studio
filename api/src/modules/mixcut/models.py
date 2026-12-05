"""混剪剪辑素材库：类别、标签与对素材库资产的引用。

**不复制素材元数据**：名称、时长、封面实时从素材库读；这里只存混剪自己的
分类（一个素材一个类别）和标签。原片被删或进回收站时，条目显示为失效。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin, utcnow


class MixcutCategory(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_categories"

    name: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutTag(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_tags"

    name: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutAsset(Base, TimestampMixin):
    __tablename__ = "mixcut_assets"
    __table_args__ = (Index("ix_mixcut_assets_category", "category_id"),)

    # 一条素材库资产只能进剪辑库一次；主键就是素材库 id。
    library_asset_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), nullable=False)


class MixcutAssetProjection(Base, TimestampMixin):
    """素材库元数据的本地投影：列表/搜索/有效性判断不再跨模块实时查询。"""

    __tablename__ = "mixcut_asset_projections"
    __table_args__ = (
        Index("ix_mixcut_asset_projections_valid", "valid"),
        Index("ix_mixcut_asset_projections_synced", "synced_at"),
    )

    library_asset_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="video", nullable=False)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_cover: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    valid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    library_state: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class MixcutFramework(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_frameworks"
    __table_args__ = (Index("ix_mixcut_frameworks_owner", "owner_id"),)

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class MixcutOrder(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_orders"
    __table_args__ = (
        Index("ix_mixcut_orders_owner", "owner_id"),
        Index("ix_mixcut_orders_status", "status"),
    )

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(32), nullable=False)
    framework_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    scope: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    cut_count: Mapped[int] = mapped_column(Integer, nullable=False)
    seed: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    state_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MixcutCut(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_cuts"
    __table_args__ = (
        UniqueConstraint("order_id", "index", name="uq_mixcut_cuts_order_index"),
        Index("ix_mixcut_cuts_order", "order_id"),
    )

    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    seed: Mapped[str] = mapped_column(String(40), nullable=False)
    picks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)


class MixcutCutAsset(Base, UUIDMixin):
    __tablename__ = "mixcut_cut_assets"
    __table_args__ = (
        UniqueConstraint("cut_id", "asset_id", name="uq_mixcut_cut_assets_cut_asset"),
        Index("ix_mixcut_cut_assets_asset", "asset_id"),
    )

    cut_id: Mapped[str] = mapped_column(String(32), nullable=False)
    segment_key: Mapped[str] = mapped_column(String(40), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)


class MixcutRender(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_renders"
    __table_args__ = (
        UniqueConstraint("cut_id", "attempt", name="uq_mixcut_renders_cut_attempt"),
        Index("ix_mixcut_renders_order", "order_id"),
        Index("ix_mixcut_renders_status", "status"),
    )

    cut_id: Mapped[str] = mapped_column(String(32), nullable=False)
    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    temp_key: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    temp_size_bytes: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_code: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    error: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    library_asset_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class MixcutReview(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_reviews"
    __table_args__ = (
        Index("ix_mixcut_reviews_cut", "cut_id"),
        Index("ix_mixcut_reviews_order", "order_id"),
    )

    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    cut_id: Mapped[str] = mapped_column(String(32), nullable=False)
    render_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), default="", nullable=False)


class MixcutAssetTag(Base, UUIDMixin):
    __tablename__ = "mixcut_asset_tags"
    __table_args__ = (
        UniqueConstraint("library_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"),
        Index("ix_mixcut_asset_tags_tag", "tag_id"),
    )

    library_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    tag_id: Mapped[str] = mapped_column(String(32), nullable=False)
