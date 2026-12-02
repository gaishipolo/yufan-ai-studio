"""合并运行时配置库与混剪两条迁移链。

Revision ID: c3d4e5f6a7b8
Revises: i6c9d8e52f13, b4c9d0e1f123
Create Date: 2026-12-02

两条链都从 h3f6d4a35c97 分出：主线先加了 runtime_settings（i6c9），
混剪分支后加了审片/投影/临时成片三张表（b4c9）。生产库停在 i6c9，
发布版本必须同时带上混剪链并在这里收口，否则 `upgrade head` 会因双头停滞。
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = ("i6c9d8e52f13", "b4c9d0e1f123")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """两条链各自建表，合并点不需要额外 DDL。"""


def downgrade() -> None:
    """回退时同样不需要额外 DDL。"""