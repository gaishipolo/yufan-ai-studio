"""拆解创意视频增加浏览器可播放副本字段：playback_key / playback_status。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1b9c4d7a2f5"
down_revision: str | Sequence[str] | None = "c7d2e9f4a1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teardown_items",
        sa.Column("playback_key", sa.String(length=512), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_items",
        sa.Column("playback_status", sa.String(length=16), server_default="", nullable=False),
    )


def downgrade() -> None:
    with op.batch_alter_table("teardown_items") as batch:
        batch.drop_column("playback_status")
        batch.drop_column("playback_key")
