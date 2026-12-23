"""拆解报告用量明细：分阶段 token 与费用（JSON，可空）。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a7c2b9e6d1"
down_revision: str | Sequence[str] | None = "e6f1a9c3d7b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("teardown_reports", sa.Column("usage_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("teardown_reports", "usage_detail")
