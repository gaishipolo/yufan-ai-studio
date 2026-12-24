"""分块上传会话（Phase 4.3）：teardown_upload_sessions。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1c3a7d9e2b5"
down_revision: str | Sequence[str] | None = "e9b2d4c7a1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_upload_sessions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(length=255), server_default="", nullable=False),
        sa.Column(
            "content_type",
            sa.String(length=80),
            server_default="application/octet-stream",
            nullable=False,
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("part_size", sa.Integer(), nullable=False),
        sa.Column("total_parts", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(length=128), server_default="", nullable=False),
        sa.Column("purpose", sa.String(length=24), server_default="creative", nullable=False),
        sa.Column("mode", sa.String(length=16), server_default="relay", nullable=False),
        sa.Column("storage_key", sa.String(length=512), server_default="", nullable=False),
        sa.Column("upload_id", sa.String(length=256), server_default="", nullable=False),
        sa.Column("parts", sa.JSON(), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("sha256", sa.String(length=64), server_default="", nullable=False),
        sa.Column("error", sa.String(length=300), server_default="", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_upload_sessions")),
    )
    op.create_index(
        op.f("ix_teardown_upload_sessions_created_at"),
        "teardown_upload_sessions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_upload_session_owner_state",
        "teardown_upload_sessions",
        ["owner_id", "state"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_teardown_upload_session_owner_state", table_name="teardown_upload_sessions"
    )
    op.drop_index(
        op.f("ix_teardown_upload_sessions_created_at"),
        table_name="teardown_upload_sessions",
    )
    op.drop_table("teardown_upload_sessions")
