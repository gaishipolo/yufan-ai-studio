"""口播转写缓存（C1a / ADR-0009 前置）。

复合主键 = `(library_asset_id, model, model_version, language)`：模型/精度/
beam/vad/包版本变化时旧文本自然失效。`status` 索引给 prepare/巡检统计用。
不 backfill：开启口播后由 prepare 逐条转写。

Revision ID: c1a7d4e92b60
Revises: b7d2e4f19a63
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c1a7d4e92b60"
down_revision: str | Sequence[str] | None = "b7d2e4f19a63"
branch_labels = None
depends_on = None

_TABLE = "mixcut_asset_transcripts"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=32), nullable=False),
        sa.Column("model_version", sa.String(length=80), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("segments", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "library_asset_id",
            "model",
            "model_version",
            "language",
            name="pk_mixcut_asset_transcripts",
        ),
    )
    op.create_index(
        "ix_mixcut_asset_transcripts_created_at",
        _TABLE,
        ["created_at"],
    )
    op.create_index(
        "ix_mixcut_asset_transcripts_status",
        _TABLE,
        ["status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_mixcut_asset_transcripts_status",
        table_name=_TABLE,
    )
    op.drop_index(
        "ix_mixcut_asset_transcripts_created_at",
        table_name=_TABLE,
    )
    op.drop_table(_TABLE)