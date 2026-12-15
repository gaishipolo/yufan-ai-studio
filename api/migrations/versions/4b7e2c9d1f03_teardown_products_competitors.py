"""teardown：产品与竞品表（创意库归类与筛选）。

Revision ID: 4b7e2c9d1f03
Revises: 39ffd22237aa
Create Date: 2026-12-15 16:20:00

纯新增两张表：
- teardown_products：产品名唯一 + 备注；
- teardown_competitors：竞品/账号信息、active/archived 状态。

不触碰存量表；downgrade 直接删表（创意上已存的 product_id / competitor_id 是弱引用，
删表不会报错，但需由业务先保证没有引用——service 的删除产品接口会拦）。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "4b7e2c9d1f03"
down_revision: str | Sequence[str] | None = "39ffd22237aa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teardown_products",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_products")),
        sa.UniqueConstraint("name", name=op.f("uq_teardown_products_name")),
    )
    with op.batch_alter_table("teardown_products", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_teardown_products_created_at"), ["created_at"], unique=False
        )

    op.create_table(
        "teardown_competitors",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("shop_account", sa.String(length=120), nullable=False),
        sa.Column("douyin_url", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_competitors")),
        sa.UniqueConstraint("name", name=op.f("uq_teardown_competitors_name")),
    )
    with op.batch_alter_table("teardown_competitors", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_teardown_competitors_created_at"), ["created_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("teardown_competitors", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_teardown_competitors_created_at"))

    op.drop_table("teardown_competitors")
    with op.batch_alter_table("teardown_products", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_teardown_products_created_at"))

    op.drop_table("teardown_products")
