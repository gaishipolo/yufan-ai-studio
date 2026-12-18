"""删除镜头库：drop shot_presets。

AI 工作台的镜头库（运镜指令词条页 + 首页“常用镜头”面板 + `/shots` 接口）整套下线，
表里只有种子运镜词条，且无其他表外键引用。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2b8d4e6a1c3"
down_revision: str | Sequence[str] | None = "d7a1c9e5b208"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("shot_presets")


def downgrade() -> None:
    op.create_table(
        "shot_presets",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("prompt_fragment", sa.Text(), nullable=False),
        sa.Column("duration_sec", sa.Integer(), nullable=False),
        sa.Column("cover_url", sa.String(length=512), nullable=False),
        sa.Column("popularity", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shot_presets")),
    )
    op.create_index(
        op.f("ix_shot_presets_created_at"), "shot_presets", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_shot_presets_popularity"), "shot_presets", ["popularity"], unique=False
    )
