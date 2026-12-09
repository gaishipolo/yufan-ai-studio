"""镜头边界缓存表（ADR-0004）。

一条原片一行，按 `library_asset_id` 做主键。检测是全片解码量级，只服务
「片段时长 + 随机入点」这一个读者：建单/重做时读缓存，未命中回退
`start=0`；检测由 `mixcut.scene` job 在后台补齐。

幂等键 = `library_asset_id + duration_sec + detector_version`：素材时长变化
或检测器升级都要重算，旧行被 upsert 覆盖。表为空时可安全 downgrade（删表）；
已有检测结果回滚会丢失缓存（可重算，无业务数据损失）。

Revision ID: d5a9b3c7e104
Revises: c4f8a1d29b60
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5a9b3c7e104"
down_revision: str | Sequence[str] | None = "c4f8a1d29b60"
branch_labels = None
depends_on = None

_TABLE = "mixcut_scene_boundaries"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("duration_sec", sa.Float(), nullable=False),
        sa.Column("detector_version", sa.String(length=32), nullable=False),
        sa.Column("boundaries", sa.JSON(), nullable=False),
        # ok / empty / failed —— failed 也落库，避免每次建单都重新解码失败素材。
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("library_asset_id"),
    )
    # `created_at` 带 `index=True`（`TimestampMixin`），与模型保持一致。
    op.create_index(f"ix_{_TABLE}_created_at", _TABLE, ["created_at"])


def downgrade() -> None:
    op.drop_index(f"ix_{_TABLE}_created_at", table_name=_TABLE)
    op.drop_table(_TABLE)