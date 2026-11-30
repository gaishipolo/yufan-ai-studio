"""混剪剪辑素材库：类别、标签与对素材库资产的引用。

**不复制素材元数据**：名称、时长、封面实时从素材库读；这里只存混剪自己的
分类（一个素材一个类别）和标签。原片被删或进回收站时，条目显示为失效。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin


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


class MixcutFramework(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "mixcut_frameworks"
    __table_args__ = (Index("ix_mixcut_frameworks_owner", "owner_id"),)

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class MixcutAssetTag(Base, UUIDMixin):
    __tablename__ = "mixcut_asset_tags"
    __table_args__ = (
        UniqueConstraint("library_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"),
        Index("ix_mixcut_asset_tags_tag", "tag_id"),
    )

    library_asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    tag_id: Mapped[str] = mapped_column(String(32), nullable=False)
