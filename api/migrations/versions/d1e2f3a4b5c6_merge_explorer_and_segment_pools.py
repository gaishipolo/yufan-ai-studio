"""合并资源管理器与段级候选池两条迁移链。

Revision ID: d1e2f3a4b5c6
Revises: b9d5e7f1a2c3, c4e6f8a2b3d4
Create Date: 2026-12-03

两条链都从 a7c9e1b3d5f2 分出：资源管理器加了素材位置唯一索引（b9d5），
段级候选池加了工单产品与快照表（c4e6）。合并点本身不需要额外 DDL，
只把两个 head 收成一个，避免 `upgrade head` 因双头停滞。
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "d1e2f3a4b5c6"
down_revision: str | Sequence[str] | None = ("b9d5e7f1a2c3", "c4e6f8a2b3d4")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """两条链各自建表/加索引，合并点不需要额外 DDL。"""


def downgrade() -> None:
    """回退时同样不需要额外 DDL。"""