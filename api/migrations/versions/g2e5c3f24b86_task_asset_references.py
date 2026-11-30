"""任务→参考素材反向索引，替换 JSON 全表 LIKE。

Revision ID: g2e5c3f24b86
Revises: f9d4b2e13a75
Create Date: 2026-11-30
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "g2e5c3f24b86"
down_revision: str | Sequence[str] | None = "f9d4b2e13a75"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = op.create_table(
        "task_asset_references",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "asset_id", name="uq_task_asset_refs_task_asset"),
    )
    op.create_index("ix_task_asset_refs_asset", "task_asset_references", ["asset_id"])

    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, reference_library_ids FROM video_tasks")
    ).fetchall()
    payload: list[dict[str, str]] = []
    for task_id, raw in rows:
        refs = raw
        if isinstance(refs, (str, bytes)):
            try:
                refs = json.loads(refs)
            except ValueError:
                continue
        if not isinstance(refs, list):
            continue
        seen: set[str] = set()
        for asset_id in refs:
            text = str(asset_id or "")
            if not text or text in seen:
                continue
            seen.add(text)
            payload.append({"id": uuid4().hex, "task_id": task_id, "asset_id": text})
    if payload:
        op.bulk_insert(table, payload)


def downgrade() -> None:
    op.drop_index("ix_task_asset_refs_asset", table_name="task_asset_references")
    op.drop_table("task_asset_references")
