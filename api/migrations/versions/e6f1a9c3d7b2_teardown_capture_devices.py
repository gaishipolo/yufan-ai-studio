"""浏览器采集设备：配对/授权/撤销记录（只存设备密钥指纹）。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6f1a9c3d7b2"
down_revision: str | Sequence[str] | None = "d8a6f1c3e5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_capture_devices",
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("browser", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("owner_id", sa.String(length=32), server_default="", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_capture_devices")),
        sa.UniqueConstraint("fingerprint", name="uq_teardown_capture_devices_fingerprint"),
    )
    op.create_index(
        op.f("ix_teardown_capture_devices_created_at"),
        "teardown_capture_devices",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_capture_devices_owner",
        "teardown_capture_devices",
        ["owner_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_teardown_capture_devices_owner", table_name="teardown_capture_devices")
    op.drop_index(
        op.f("ix_teardown_capture_devices_created_at"), table_name="teardown_capture_devices"
    )
    op.drop_table("teardown_capture_devices")
