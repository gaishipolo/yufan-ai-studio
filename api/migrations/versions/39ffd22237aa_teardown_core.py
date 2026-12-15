"""teardown core：创意拆解最小闭环五张表（纯新增）。

Revision ID: 39ffd22237aa
Revises: a7d2e5f9c1b3
Create Date: 2026-12-15 14:54:33.489016

- teardown_tag_groups / teardown_tags：内置词表（结构段落名带阶段属性）；
- teardown_templates：内置默认拆解模板 + 用户模板；
- teardown_items：创意视频（本期只有上传来源）；
- teardown_reports：一次拆解的模板快照、异步进度与完整结果 JSON。

全部是纯新增表，不触碰存量数据；downgrade 按依赖倒序删表即可。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '39ffd22237aa'
down_revision: str | Sequence[str] | None = 'a7d2e5f9c1b3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('teardown_items',
    sa.Column('owner_id', sa.String(length=32), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('origin', sa.String(length=16), nullable=False),
    sa.Column('source_label', sa.String(length=40), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=False),
    sa.Column('keyword', sa.String(length=120), nullable=False),
    sa.Column('platform', sa.String(length=40), nullable=False),
    sa.Column('author_name', sa.String(length=80), nullable=False),
    sa.Column('source_meta', sa.JSON(), nullable=False),
    sa.Column('duration_sec', sa.Float(), nullable=False),
    sa.Column('storage_key', sa.String(length=512), nullable=False),
    sa.Column('file_name', sa.String(length=255), nullable=False),
    sa.Column('content_type', sa.String(length=80), nullable=False),
    sa.Column('cover_seed', sa.String(length=64), nullable=False),
    sa.Column('product_id', sa.String(length=32), nullable=True),
    sa.Column('ownership_kind', sa.String(length=16), nullable=False),
    sa.Column('competitor_id', sa.String(length=32), nullable=True),
    sa.Column('import_status', sa.String(length=16), nullable=False),
    sa.Column('import_error', sa.String(length=300), nullable=False),
    sa.Column('language', sa.String(length=16), nullable=False),
    sa.Column('translated', sa.Boolean(), nullable=False),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teardown_items'))
    )
    with op.batch_alter_table('teardown_items', schema=None) as batch_op:
        batch_op.create_index('ix_teardown_items_created', ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_teardown_items_created_at'), ['created_at'], unique=False)

    op.create_table('teardown_reports',
    sa.Column('item_id', sa.String(length=32), nullable=False),
    sa.Column('template_id', sa.String(length=32), nullable=False),
    sa.Column('template_revision', sa.Integer(), nullable=False),
    sa.Column('template_name', sa.String(length=80), nullable=False),
    sa.Column('template_snapshot', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('stage', sa.String(length=16), nullable=False),
    sa.Column('progress_pct', sa.Integer(), nullable=False),
    sa.Column('shots_done', sa.Integer(), nullable=False),
    sa.Column('shots_total', sa.Integer(), nullable=False),
    sa.Column('error_message', sa.String(length=500), nullable=False),
    sa.Column('models', sa.String(length=255), nullable=False),
    sa.Column('usage', sa.Integer(), nullable=True),
    sa.Column('result', sa.JSON(), nullable=True),
    sa.Column('warnings', sa.JSON(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teardown_reports'))
    )
    with op.batch_alter_table('teardown_reports', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_teardown_reports_created_at'), ['created_at'], unique=False)
        batch_op.create_index('ix_teardown_reports_item_created', ['item_id', 'created_at'], unique=False)

    op.create_table('teardown_tag_groups',
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('purpose', sa.String(length=16), nullable=False),
    sa.Column('selection_mode', sa.String(length=8), nullable=False),
    sa.Column('ai_selectable', sa.Boolean(), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teardown_tag_groups'))
    )
    with op.batch_alter_table('teardown_tag_groups', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_teardown_tag_groups_created_at'), ['created_at'], unique=False)

    op.create_table('teardown_tags',
    sa.Column('group_id', sa.String(length=32), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('stage', sa.String(length=16), nullable=True),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teardown_tags'))
    )
    with op.batch_alter_table('teardown_tags', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_teardown_tags_created_at'), ['created_at'], unique=False)
        batch_op.create_index('ix_teardown_tags_group', ['group_id'], unique=False)

    op.create_table('teardown_templates',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('spec', sa.JSON(), nullable=False),
    sa.Column('built_in', sa.Boolean(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teardown_templates'))
    )
    with op.batch_alter_table('teardown_templates', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_teardown_templates_created_at'), ['created_at'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('teardown_templates', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_teardown_templates_created_at'))

    op.drop_table('teardown_templates')
    with op.batch_alter_table('teardown_tags', schema=None) as batch_op:
        batch_op.drop_index('ix_teardown_tags_group')
        batch_op.drop_index(batch_op.f('ix_teardown_tags_created_at'))

    op.drop_table('teardown_tags')
    with op.batch_alter_table('teardown_tag_groups', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_teardown_tag_groups_created_at'))

    op.drop_table('teardown_tag_groups')
    with op.batch_alter_table('teardown_reports', schema=None) as batch_op:
        batch_op.drop_index('ix_teardown_reports_item_created')
        batch_op.drop_index(batch_op.f('ix_teardown_reports_created_at'))

    op.drop_table('teardown_reports')
    with op.batch_alter_table('teardown_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_teardown_items_created_at'))
        batch_op.drop_index('ix_teardown_items_created')

    op.drop_table('teardown_items')
