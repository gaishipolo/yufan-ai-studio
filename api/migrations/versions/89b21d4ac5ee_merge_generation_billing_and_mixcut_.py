"""merge generation billing and mixcut classification heads

Revision ID: 89b21d4ac5ee
Revises: c7b4e2f10a63, e4b1c9a72d38
Create Date: 2026-12-07 14:00:42.696269

两条链各自在 `i6c9d8e52f13` 之后继续：

- `c7b4e2f10a63`：生成消耗采集（main）；
- `e4b1c9a72d38`：混剪 AI 分类任务（feature/mixcut-phase1）。

本 merge revision 只把 DAG 合回单头，不改 schema；两条链的建表 / 加列
各自在自己的 revision 里，顺序无关。
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "89b21d4ac5ee"
down_revision: str | Sequence[str] | None = ("c7b4e2f10a63", "e4b1c9a72d38")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass