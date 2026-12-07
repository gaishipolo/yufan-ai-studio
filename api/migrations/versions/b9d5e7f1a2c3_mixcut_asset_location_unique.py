"""同一产品同一文件夹内，同一个素材库原片最多一条引用。

先**去重**再加唯一约束：01/02 期间「加入剪辑库」允许同一原片在同一位置重复建
引用（当时只用请求内的重复 id 去重），直接加约束会在有数据的库上失败。

去重策略（与 03 工单约定一致）：

- 同一 `(product_id, folder_id, library_asset_id)` 只保留**最早**一条（`created_at`
  相同则按 `id` 升序），它的类别原样保留；
- 被删掉的重复引用上的标签**并入**保留的那条（标签取并集），不丢标签信息；
- 重复引用的标签行与引用行一并删除。

这条迁移在 SQLite（测试/开发）与 PostgreSQL 上都能跑：去重逻辑走 Python 而不依赖
窗口函数，约束创建用 batch 模式（SQLite 重建表，PG 原生 ALTER）。

`downgrade()` 只删约束，**不恢复**被合并掉的重复引用（数据已合并，无法逆向）。

Revision ID: b9d5e7f1a2c3
Revises: a7c9e1b3d5f2
Create Date: 2026-12-02
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9d5e7f1a2c3"
down_revision: str | Sequence[str] | None = "a7c9e1b3d5f2"
branch_labels = None
depends_on = None

_TABLE = "mixcut_assets"
_TAGS = "mixcut_asset_tags"
_CONSTRAINT = "uq_mixcut_assets_product_folder_library"


def _merge_duplicate_references(conn: sa.Connection) -> int:
    """合并同一位置上的重复引用，返回被合并掉的引用条数。"""
    keys = conn.execute(
        sa.text(
            f"""
            SELECT product_id, folder_id, library_asset_id
            FROM {_TABLE}
            GROUP BY product_id, folder_id, library_asset_id
            HAVING COUNT(*) > 1
            """
        )
    ).all()
    merged = 0
    for product_id, folder_id, library_asset_id in keys:
        params = {
            "product_id": product_id,
            "folder_id": folder_id,
            "library_asset_id": library_asset_id,
        }
        ids = [
            str(row[0])
            for row in conn.execute(
                sa.text(
                    f"""
                    SELECT id FROM {_TABLE}
                    WHERE product_id = :product_id
                      AND folder_id = :folder_id
                      AND library_asset_id = :library_asset_id
                    ORDER BY created_at, id
                    """
                ),
                params,
            ).all()
        ]
        keeper, duplicates = ids[0], ids[1:]
        for duplicate_id in duplicates:
            tag_ids = [
                str(row[0])
                for row in conn.execute(
                    sa.text(f"SELECT tag_id FROM {_TAGS} WHERE mixcut_asset_id = :asset_id"),
                    {"asset_id": duplicate_id},
                ).all()
            ]
            for tag_id in tag_ids:
                already = conn.execute(
                    sa.text(
                        f"""
                        SELECT 1 FROM {_TAGS}
                        WHERE mixcut_asset_id = :keeper AND tag_id = :tag_id
                        """
                    ),
                    {"keeper": keeper, "tag_id": tag_id},
                ).first()
                if already is None:
                    conn.execute(
                        sa.text(
                            f"""
                            INSERT INTO {_TAGS} (id, mixcut_asset_id, tag_id)
                            VALUES (:id, :keeper, :tag_id)
                            """
                        ),
                        {"id": uuid.uuid4().hex, "keeper": keeper, "tag_id": tag_id},
                    )
            conn.execute(
                sa.text(f"DELETE FROM {_TAGS} WHERE mixcut_asset_id = :asset_id"),
                {"asset_id": duplicate_id},
            )
            conn.execute(
                sa.text(f"DELETE FROM {_TABLE} WHERE id = :asset_id"),
                {"asset_id": duplicate_id},
            )
            merged += 1
    return merged


def upgrade() -> None:
    conn = op.get_bind()
    _merge_duplicate_references(conn)
    with op.batch_alter_table(_TABLE) as batch:
        batch.create_unique_constraint(
            _CONSTRAINT, ["product_id", "folder_id", "library_asset_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="unique")