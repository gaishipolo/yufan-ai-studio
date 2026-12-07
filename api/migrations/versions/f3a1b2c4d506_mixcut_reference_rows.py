"""混剪剪辑素材改成「一条引用一行」：引用 id 主键 + 产品/文件夹。

改造三处：

1. `mixcut_assets` 从「原片 id 当主键」变成「引用 id 主键」，原片 id 降为可重复列，
   并新增 `product_id` / `folder_id` 两个空串哨兵列（未归属 / 未归档）。
2. `mixcut_asset_tags` 改挂引用 id，而不是原片 id——类别和标签是引用的属性。
3. 新增只读的产品与文件夹表（素材库产品卡片墙与目录树的数据源）。

**不删业务数据**：每条老剪辑素材补一条稳定的 uuid 引用 id，标签跟着搬过去；
产品/文件夹留空，素材全部落进「未归属 / 未归档」。旧框架与旧工单的清场是后续工单。

用「建新表 → 搬数据 → 换名」而不是 batch_alter_table：`mixcut_assets` 这次要换主键，
sqlite 的 batch 模式需要反射出主键约束名（匿名约束拿不到），换表更直白、两种库一致。

Revision ID: f3a1b2c4d506
Revises: c3d4e5f6a7b8
Create Date: 2026-12-02
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a1b2c4d506"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None

_ASSETS = "mixcut_assets"
_ASSETS_V2 = "mixcut_assets_v2"
_TAGS = "mixcut_asset_tags"
_TAGS_V2 = "mixcut_asset_tags_v2"


def _new_id() -> str:
    return uuid.uuid4().hex


def upgrade() -> None:
    op.create_table(
        "mixcut_products",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_mixcut_products_created_at", "mixcut_products", ["created_at"])
    op.create_table(
        "mixcut_folders",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("product_id", sa.String(length=32), nullable=False),
        sa.Column("parent_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mixcut_folders_created_at", "mixcut_folders", ["created_at"])
    op.create_index("ix_mixcut_folders_product", "mixcut_folders", ["product_id"])
    op.create_index("ix_mixcut_folders_parent", "mixcut_folders", ["parent_id"])

    old_rows = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT library_asset_id, category_id, created_by, created_at, updated_at"
                " FROM mixcut_assets"
            )
        )
        .fetchall()
    )

    op.create_table(
        _ASSETS_V2,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("product_id", sa.String(length=32), nullable=False),
        sa.Column("folder_id", sa.String(length=32), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    reference_by_library: dict[str, str] = {}
    payload = []
    for row in old_rows:
        reference_id = _new_id()
        reference_by_library[str(row[0])] = reference_id
        payload.append(
            {
                "id": reference_id,
                "library_asset_id": row[0],
                "product_id": "",
                "folder_id": "",
                "category_id": row[1],
                "created_by": row[2],
                "created_at": row[3],
                "updated_at": row[4],
            }
        )
    if payload:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO mixcut_assets_v2 ("
                "id, library_asset_id, product_id, folder_id, category_id,"
                " created_by, created_at, updated_at"
                ") VALUES ("
                ":id, :library_asset_id, :product_id, :folder_id, :category_id,"
                " :created_by, :created_at, :updated_at"
                ")"
            ),
            payload,
        )

    old_tags = (
        op.get_bind()
        .execute(sa.text("SELECT id, library_asset_id, tag_id FROM mixcut_asset_tags"))
        .fetchall()
    )

    # PostgreSQL 的唯一约束名在同一 schema 内全局唯一：旧表还在时建同名约束
    # `uq_mixcut_asset_tags_asset_tag` 会报 `relation ... already exists`。
    # 这里先把标签读进内存、删掉旧表腾出约束名，再建同名约束的替代表——数据不丢，
    # 最终表也保留模型声明的约束名（否则 `alembic check` / `compare_metadata`
    # 会因约束名与模型不一致而判出差异）。不能用 batch_alter_table：换表更快、
    # 两种库一致，也是本条迁移既定的做法。
    op.drop_index("ix_mixcut_asset_tags_tag", table_name=_TAGS)
    op.drop_table(_TAGS)
    op.create_table(
        _TAGS_V2,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("mixcut_asset_id", sa.String(length=32), nullable=False),
        sa.Column("tag_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "mixcut_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"
        ),
    )
    tag_payload = [
        {
            "id": row[0],
            "mixcut_asset_id": reference_by_library[str(row[1])],
            "tag_id": row[2],
        }
        for row in old_tags
        if str(row[1]) in reference_by_library
    ]
    if tag_payload:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO mixcut_asset_tags_v2 (id, mixcut_asset_id, tag_id)"
                " VALUES (:id, :mixcut_asset_id, :tag_id)"
            ),
            tag_payload,
        )

    op.rename_table(_TAGS_V2, _TAGS)
    op.create_index("ix_mixcut_asset_tags_tag", _TAGS, ["tag_id"])

    op.drop_index("ix_mixcut_assets_created_at", table_name=_ASSETS)
    op.drop_index("ix_mixcut_assets_category", table_name=_ASSETS)
    op.drop_table(_ASSETS)
    op.rename_table(_ASSETS_V2, _ASSETS)
    op.create_index("ix_mixcut_assets_created_at", _ASSETS, ["created_at"])
    op.create_index("ix_mixcut_assets_category", _ASSETS, ["category_id"])
    op.create_index("ix_mixcut_assets_library", _ASSETS, ["library_asset_id"])
    op.create_index("ix_mixcut_assets_product", _ASSETS, ["product_id"])
    op.create_index("ix_mixcut_assets_folder", _ASSETS, ["folder_id"])


def downgrade() -> None:
    """退回「原片即主键」的老表：同一原片的多条引用只保留最早的一条。"""
    old_rows = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT library_asset_id, category_id, created_by, created_at, updated_at"
                " FROM mixcut_assets ORDER BY created_at, id"
            )
        )
        .fetchall()
    )
    kept: dict[str, tuple] = {}
    for row in old_rows:
        kept.setdefault(str(row[0]), row)

    op.create_table(
        "mixcut_assets_old",
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("library_asset_id"),
    )
    payload = [
        {
            "library_asset_id": row[0],
            "category_id": row[1],
            "created_by": row[2],
            "created_at": row[3],
            "updated_at": row[4],
        }
        for row in kept.values()
    ]
    if payload:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO mixcut_assets_old ("
                "library_asset_id, category_id, created_by, created_at, updated_at"
                ") VALUES ("
                ":library_asset_id, :category_id, :created_by, :created_at, :updated_at"
                ")"
            ),
            payload,
        )

    old_tags = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT mat.id, ma.library_asset_id, mat.tag_id"
                " FROM mixcut_asset_tags AS mat"
                " JOIN mixcut_assets AS ma ON ma.id = mat.mixcut_asset_id"
                " ORDER BY mat.id"
            )
        )
        .fetchall()
    )

    # 同升级：旧表还在时同名唯一约束会被 PostgreSQL 拒绝（relation already exists）。
    # 先读进内存、删旧表腾出约束名，再建同名约束的替代表，最终表沿用模型声明的约束名。
    op.drop_index("ix_mixcut_asset_tags_tag", table_name=_TAGS)
    op.drop_table(_TAGS)
    op.create_table(
        "mixcut_asset_tags_old",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("tag_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "library_asset_id", "tag_id", name="uq_mixcut_asset_tags_asset_tag"
        ),
    )
    seen: set[tuple[str, str]] = set()
    tag_payload = []
    for tag_id, library_asset_id, tag in old_tags:
        key = (str(library_asset_id), str(tag))
        if key in seen or str(library_asset_id) not in kept:
            continue
        seen.add(key)
        tag_payload.append(
            {"id": tag_id, "library_asset_id": library_asset_id, "tag_id": tag}
        )
    if tag_payload:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO mixcut_asset_tags_old (id, library_asset_id, tag_id)"
                " VALUES (:id, :library_asset_id, :tag_id)"
            ),
            tag_payload,
        )

    op.rename_table("mixcut_asset_tags_old", _TAGS)
    op.create_index("ix_mixcut_asset_tags_tag", _TAGS, ["tag_id"])

    for name in (
        "ix_mixcut_assets_created_at",
        "ix_mixcut_assets_category",
        "ix_mixcut_assets_library",
        "ix_mixcut_assets_product",
        "ix_mixcut_assets_folder",
    ):
        op.drop_index(name, table_name=_ASSETS)
    op.drop_table(_ASSETS)
    op.rename_table("mixcut_assets_old", _ASSETS)
    op.create_index("ix_mixcut_assets_created_at", _ASSETS, ["created_at"])
    op.create_index("ix_mixcut_assets_category", _ASSETS, ["category_id"])

    op.drop_index("ix_mixcut_folders_parent", table_name="mixcut_folders")
    op.drop_index("ix_mixcut_folders_product", table_name="mixcut_folders")
    op.drop_index("ix_mixcut_folders_created_at", table_name="mixcut_folders")
    op.drop_table("mixcut_folders")
    op.drop_index("ix_mixcut_products_created_at", table_name="mixcut_products")
    op.drop_table("mixcut_products")