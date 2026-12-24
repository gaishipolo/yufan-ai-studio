"""清理旧版整段视频同款脚本草稿（无镜头选择）。

Revision ID: d4e6a1b9c2f3
Revises: c8e4a2f6d1b9
Create Date: 2026-12-24
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e6a1b9c2f3"
down_revision: str | Sequence[str] | None = "c8e4a2f6d1b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """整段复刻已取消：删除 brief 里没有 shot_indices 的历史脚本任务。"""
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, brief FROM teardown_scripts")).fetchall()
    legacy_ids: list[str] = []
    for row_id, brief in rows:
        data = brief
        if isinstance(brief, (str, bytes, bytearray)):
            try:
                data = json.loads(brief)
            except ValueError:
                data = {}
        indices = data.get("shot_indices") if isinstance(data, dict) else None
        if not isinstance(indices, list) or not indices:
            legacy_ids.append(str(row_id))
    delete_sql = sa.text("DELETE FROM teardown_scripts WHERE id IN :ids").bindparams(
        sa.bindparam("ids", expanding=True)
    )
    for start in range(0, len(legacy_ids), 100):
        bind.execute(delete_sql, {"ids": legacy_ids[start : start + 100]})


def downgrade() -> None:
    """数据清理不可逆：降级不恢复已删除的旧草稿。"""
