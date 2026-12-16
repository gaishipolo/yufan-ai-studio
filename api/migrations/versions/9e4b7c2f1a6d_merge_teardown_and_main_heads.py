"""merge teardown and main heads

Revision ID: 9e4b7c2f1a6d
Revises: c7e2a9f4d1b8, 3a7c9d1e5b82
Create Date: 2026-12-16 13:45:00

两条链各自从 a7d2e5f9c1b3 之后继续：

- c7e2a9f4d1b8：模板首发/更新时间（main）；
- 3a7c9d1e5b82：拆解工作台及同款脚本异步状态（feat/teardown-frontend-mock）。

本 merge revision 只把 DAG 合回单头，不改 schema。
"""

from collections.abc import Sequence

revision: str = "9e4b7c2f1a6d"
down_revision: str | Sequence[str] | None = ("c7e2a9f4d1b8", "3a7c9d1e5b82")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
