"""混剪标签改为类别下的二级词表。

标签原来是一张全局词表，资产可以跨类别复用同一个标签。现在类别是一级、
标签是二级：`mixcut_tags.category_id` 非空，同名标签在不同类别下允许共存。

已有标签按实际使用情况回填：
- 只在一个类别下用过 → 直接挂到该类别；
- 在多个类别下用过 → 原标签留在第一个类别，其余类别复制一份标签并改挂对应
  的资产标签、框架/工单配置；
- 没有用过 → 挂到排序最靠前的类别，避免词表里出现无父级标签。

跨库重建表：SQLite 不支持直接删除匿名 UNIQUE(name)，PostgreSQL 也统一走
「建新表 → 复制 → 改名」，升级/回退语义保持一致。

Revision ID: f6a1c8d2e940
Revises: d1e2f3a4b5c6
Create Date: 2026-12-03
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "f6a1c8d2e940"
down_revision: str | Sequence[str] | None = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None

_TABLE = "mixcut_tags"
_NEW = "mixcut_tags_new"
_LEGACY = "mixcut_tags_legacy"
_UNIQUE = "uq_mixcut_tags_category_name"
_CREATED_INDEX = "ix_mixcut_tags_created_at"
_CATEGORY_INDEX = "ix_mixcut_tags_category"


def _now() -> datetime:
    return datetime.now(UTC)


def _tag_table(name: str, *, with_category: bool = True) -> sa.TableClause:
    columns = [
        sa.column("id", sa.String),
        sa.column("name", sa.String),
        sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    ]
    if with_category:
        columns.insert(1, sa.column("category_id", sa.String))
    return sa.table(name, *columns)


def _categories(bind: sa.Connection) -> list[str]:
    rows = bind.execute(
        sa.text("SELECT id FROM mixcut_categories ORDER BY sort_order, name")
    ).scalars().all()
    return [str(row) for row in rows]


def _tag_usage(bind: sa.Connection) -> dict[str, dict[str, int]]:
    rows = bind.execute(
        sa.text(
            """
            SELECT t.tag_id, a.category_id, COUNT(*)
            FROM mixcut_asset_tags t
            JOIN mixcut_assets a ON a.id = t.mixcut_asset_id
            GROUP BY t.tag_id, a.category_id
            """
        )
    ).all()
    result: dict[str, dict[str, int]] = {}
    for tag_id, category_id, count in rows:
        result.setdefault(str(tag_id), {})[str(category_id)] = int(count)
    return result


def _replace_config_tags(
    bind: sa.Connection,
    table: str,
    replacements: dict[tuple[str, str], str],
) -> None:
    """把框架/工单配置里被复制到其它类别的标签 id 换成对应副本。"""
    if not replacements:
        return
    config_table = sa.table(
        table,
        sa.column("id", sa.String),
        sa.column("config", sa.JSON),
    )
    rows = bind.execute(sa.select(config_table.c.id, config_table.c.config)).all()
    for row_id, config in rows:
        if not isinstance(config, dict):
            continue
        segments = config.get("segments")
        if not isinstance(segments, list):
            continue
        changed = False
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            category_id = str(
                segment.get("category_id") or segment.get("categoryId") or ""
            )
            tag_ids = segment.get("tag_ids") or segment.get("tagIds") or []
            if not category_id or not isinstance(tag_ids, list):
                continue
            next_ids: list[str] = []
            for tag_id in tag_ids:
                replacement = replacements.get((str(tag_id), category_id), str(tag_id))
                if replacement not in next_ids:
                    next_ids.append(replacement)
            if next_ids != tag_ids:
                changed = True
                if "tag_ids" in segment:
                    segment["tag_ids"] = next_ids
                else:
                    segment["tagIds"] = next_ids
        if changed:
            bind.execute(
                config_table.update()
                .where(config_table.c.id == row_id)
                .values(config=config)
            )


def upgrade() -> None:
    bind = op.get_bind()
    categories = _categories(bind)

    old_tags = _tag_table(_TABLE, with_category=False)
    tags = bind.execute(
        sa.select(
            old_tags.c.id,
            old_tags.c.name,
            old_tags.c.sort_order,
            old_tags.c.created_at,
            old_tags.c.updated_at,
        ).order_by(old_tags.c.sort_order, old_tags.c.name)
    ).all()

    if tags and not categories:
        # 正常流程里 bootstrap 会先建默认类别；这里兜底，避免回填出无父级标签。
        now = _now()
        bind.execute(
            sa.text(
                "INSERT INTO mixcut_categories "
                "(id, name, sort_order, created_at, updated_at) "
                "VALUES (:id, :name, :sort_order, :created_at, :updated_at)"
            ),
            {
                "id": "cat_front",
                "name": "前段",
                "sort_order": 1,
                "created_at": now,
                "updated_at": now,
            },
        )
        categories = ["cat_front"]

    usage = _tag_usage(bind) if tags else {}
    rows: list[dict[str, object]] = []
    replacements: dict[tuple[str, str], str] = {}

    for tag in tags:
        tag_id = str(tag.id)
        used = [
            category_id
            for category_id in categories
            if category_id in usage.get(tag_id, {})
        ]
        assigned = used or [categories[0]]
        rows.append(
            {
                "id": tag_id,
                "category_id": assigned[0],
                "name": tag.name,
                "sort_order": tag.sort_order,
                "created_at": tag.created_at,
                "updated_at": tag.updated_at,
            }
        )
        for category_id in assigned[1:]:
            new_id = uuid.uuid4().hex
            rows.append(
                {
                    "id": new_id,
                    "category_id": category_id,
                    "name": tag.name,
                    "sort_order": tag.sort_order,
                    "created_at": tag.created_at,
                    "updated_at": _now(),
                }
            )
            replacements[(tag_id, category_id)] = new_id

    op.create_table(
        _NEW,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("category_id", "name", name=_UNIQUE),
    )
    if rows:
        op.bulk_insert(_tag_table(_NEW), rows)

    for (old_id, category_id), new_id in replacements.items():
        bind.execute(
            sa.text(
                "UPDATE mixcut_asset_tags SET tag_id = :new_id "
                "WHERE tag_id = :old_id AND mixcut_asset_id IN "
                "(SELECT id FROM mixcut_assets WHERE category_id = :category_id)"
            ),
            {"new_id": new_id, "old_id": old_id, "category_id": category_id},
        )

    _replace_config_tags(bind, "mixcut_frameworks", replacements)
    _replace_config_tags(bind, "mixcut_orders", replacements)

    op.drop_table(_TABLE)
    op.rename_table(_NEW, _TABLE)
    op.create_index(_CREATED_INDEX, _TABLE, ["created_at"])
    op.create_index(_CATEGORY_INDEX, _TABLE, ["category_id"])


def downgrade() -> None:
    bind = op.get_bind()
    new_tags = _tag_table(_TABLE)
    tags = bind.execute(
        sa.select(
            new_tags.c.id,
            new_tags.c.name,
            new_tags.c.sort_order,
            new_tags.c.created_at,
            new_tags.c.updated_at,
            new_tags.c.category_id,
        ).order_by(new_tags.c.sort_order, new_tags.c.name, new_tags.c.category_id)
    ).all()

    keep_by_name: dict[str, str] = {}
    legacy_rows: list[dict[str, object]] = []
    for tag in tags:
        kept = keep_by_name.get(tag.name)
        if kept is None:
            keep_by_name[tag.name] = str(tag.id)
            legacy_rows.append(
                {
                    "id": tag.id,
                    "name": tag.name,
                    "sort_order": tag.sort_order,
                    "created_at": tag.created_at,
                    "updated_at": tag.updated_at,
                }
            )

    op.create_table(
        _LEGACY,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    if legacy_rows:
        op.bulk_insert(_tag_table(_LEGACY, with_category=False), legacy_rows)

    for tag in tags:
        kept = keep_by_name[str(tag.name)]
        if kept != str(tag.id):
            bind.execute(
                sa.text(
                    "UPDATE mixcut_asset_tags SET tag_id = :kept WHERE tag_id = :old"
                ),
                {"kept": kept, "old": str(tag.id)},
            )

    # 回退后同名标签合并：配置里的旧 id 统一指向保留的那一条。
    tag_names = {str(tag.id): str(tag.name) for tag in tags}
    config_replacements: dict[tuple[str, str], str] = {}
    for tag in tags:
        kept = keep_by_name[str(tag.name)]
        config_replacements[(str(tag.id), "")] = kept
    for table in ("mixcut_frameworks", "mixcut_orders"):
        config_table = sa.table(
            table,
            sa.column("id", sa.String),
            sa.column("config", sa.JSON),
        )
        rows = bind.execute(sa.select(config_table.c.id, config_table.c.config)).all()
        for row_id, config in rows:
            if not isinstance(config, dict):
                continue
            segments = config.get("segments")
            if not isinstance(segments, list):
                continue
            changed = False
            for segment in segments:
                if not isinstance(segment, dict):
                    continue
                tag_ids = segment.get("tag_ids") or segment.get("tagIds") or []
                if not isinstance(tag_ids, list):
                    continue
                next_ids: list[str] = []
                for tag_id in tag_ids:
                    kept = config_replacements.get(
                        (str(tag_id), ""), keep_by_name.get(tag_names.get(str(tag_id), ""), str(tag_id))
                    )
                    if kept not in next_ids:
                        next_ids.append(kept)
                if next_ids != tag_ids:
                    changed = True
                    if "tag_ids" in segment:
                        segment["tag_ids"] = next_ids
                    else:
                        segment["tagIds"] = next_ids
            if changed:
                bind.execute(
                    config_table.update()
                    .where(config_table.c.id == row_id)
                    .values(config=config)
                )

    op.drop_table(_TABLE)
    op.rename_table(_LEGACY, _TABLE)
    op.create_index(_CREATED_INDEX, _TABLE, ["created_at"])