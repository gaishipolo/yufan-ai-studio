"""混剪剪辑素材库：产品、文件夹、类别、标签与对素材库原片的引用。

**一条引用一行**：同一个素材库原片可以在不同产品/文件夹下各有一条引用，
每条引用有自己的类别和标签。`library_asset_id` 因此不再是主键，`id` 才是——
接口和前端认引用 id，素材库原片 id 只在深链和元数据投影里出现。

**不复制素材元数据**：名称、时长、封面由 `MixcutAssetProjection` 按原片维护；
原片被删或进回收站时，引用显示为失效。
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
    """二级标签：挂在类别下；不同类别允许同名标签。"""

    __tablename__ = "mixcut_tags"
    __table_args__ = (
        UniqueConstraint("category_id", "name", name="uq_mixcut_tags_category_name"),
        Index("ix_mixcut_tags_category", "category_id"),
    )

    category_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutProduct(Base, UUIDMixin, TimestampMixin):
    """业务分组：一张工单一个产品；产品全站共享，被引用后只能归档。"""

    __tablename__ = "mixcut_products"

    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), default="", nullable=False)


class MixcutFolder(Base, UUIDMixin, TimestampMixin):
    """产品下的目录树；`parent_id` 为空串表示产品根目录。"""

    __tablename__ = "mixcut_folders"
    __table_args__ = (
        UniqueConstraint(
            "product_id", "parent_id", "name", name="uq_mixcut_folders_product_parent_name"
        ),
        Index("ix_mixcut_folders_product", "product_id"),
        Index("ix_mixcut_folders_parent", "parent_id"),
    )

    product_id: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MixcutAsset(Base, UUIDMixin, TimestampMixin):
    """一条剪辑素材引用：指向一个素材库原片 + 一个产品/文件夹位置。"""

    __tablename__ = "mixcut_assets"
    __table_args__ = (
        # 同一产品、同一文件夹内，同一个原片最多一条引用；不同文件夹/产品可以各有一条。
        # 空串哨兵保证「未归属产品 / 未归档」也参与唯一性（PG 与 SQLite 语义一致）。
        UniqueConstraint(
            "product_id",
            "folder_id",
            "library_asset_id",
            name="uq_mixcut_assets_product_folder_library",
        ),
        Index("ix_mixcut_assets_library", "library_asset_id"),
        Index("ix_mixcut_assets_category", "category_id"),
        Index("ix_mixcut_assets_product", "product_id"),
        Index("ix_mixcut_assets_folder", "folder_id"),
    )

    # 可重复：同一原片可以在不同产品/文件夹下各有一条引用。
    library_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # 空串哨兵而不是 NULL：未归属产品 / 未归档，且 PG 与 SQLite 语义一致。
    product_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    folder_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    # 可空 = 「未分类」：允许先入库再补类别；不变量是未分类行**没有**标签。
    category_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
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
        Index("ix_mixcut_orders_product", "product_id"),
    )

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(32), nullable=False)
    framework_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    #: 工单必选产品：段的硬边界从它开始（框架本身不存产品）
    product_id: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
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


class MixcutSegmentPool(Base, UUIDMixin, TimestampMixin):
    """段候选池快照：下单时按**素材库原片**去重后冻结，重做与审片可复现。

    同一原片只留一行，`mixcut_asset_id` 是当时那条代表引用；之后目录移动或
    引用被删都不影响这里 —— 历史工单仍靠 `library_asset_id` 找原片。
    """

    __tablename__ = "mixcut_segment_pools"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "segment_key",
            "library_asset_id",
            name="uq_mixcut_segment_pools_order_segment_asset",
        ),
        Index("ix_mixcut_segment_pools_order", "order_id"),
        Index("ix_mixcut_segment_pools_library", "library_asset_id"),
    )

    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    segment_key: Mapped[str] = mapped_column(String(40), nullable=False)
    library_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 代表引用 id（可空语义用空串）：引用删除后快照仍靠原片 id 渲染
    mixcut_asset_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)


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
    """标签挂在**引用**上，不是原片上：同一原片的两条引用可以有不同标签。"""

    __tablename__ = "mixcut_asset_tags"
    __table_args__ = (
        UniqueConstraint("mixcut_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"),
        Index("ix_mixcut_asset_tags_tag", "tag_id"),
    )

    mixcut_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    tag_id: Mapped[str] = mapped_column(String(32), nullable=False)
