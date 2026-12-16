"""模板帧候选批次表 + 任务帧快照列 + 生图作业用途列（B2）。

- 新表 `template_frame_batches` / `template_frame_candidates`（候选帧不落素材库）；
- `video_tasks.frame_refs_json`（TEXT NOT NULL 默认空串）：任务受理时复制的帧快照；
- `image_jobs.purpose`（VARCHAR(24) NOT NULL 默认 `user`）：区分普通生图与帧候选内部作业。

老数据取默认值：`purpose='user'`、`frame_refs_json=''`，行为不变。
downgrade 删新增表与列（候选/快照数据丢弃）。

Revision ID: c4e8b2a6f9d1
Revises: b1f3a7c9d2e4
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8b2a6f9d1"
down_revision: str | Sequence[str] | None = "b1f3a7c9d2e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "template_frame_batches",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("spec_key", sa.String(length=80), nullable=False),
        sa.Column("spec_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("image_model", sa.String(length=80), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("inputs_json", sa.Text(), nullable=False),
        sa.Column("selections_json", sa.Text(), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_template_frame_batches_owner_status",
        "template_frame_batches",
        ["owner_id", "status"],
    )
    op.create_index(
        "ix_template_frame_batches_spec_version",
        "template_frame_batches",
        ["spec_key", "spec_version"],
    )
    op.create_index(
        "ix_template_frame_batches_created_at",
        "template_frame_batches",
        ["created_at"],
    )

    op.create_table(
        "template_frame_candidates",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("batch_id", sa.String(length=32), nullable=False),
        sa.Column("frame_slot_key", sa.String(length=40), nullable=False),
        sa.Column("frame_index", sa.Integer(), nullable=False),
        sa.Column("candidate_index", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("image_job_id", sa.String(length=32), nullable=True),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "batch_id",
            "frame_slot_key",
            "candidate_index",
            name="uq_template_frame_candidates_slot_index",
        ),
    )
    op.create_index(
        "ix_template_frame_candidates_batch",
        "template_frame_candidates",
        ["batch_id"],
    )
    op.create_index(
        "ix_template_frame_candidates_created_at",
        "template_frame_candidates",
        ["created_at"],
    )

    with op.batch_alter_table("video_tasks", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "frame_refs_json",
                sa.Text(),
                nullable=False,
                server_default=sa.text("''"),
            )
        )
    with op.batch_alter_table("image_jobs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "purpose",
                sa.String(length=24),
                nullable=False,
                server_default=sa.text("'user'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("image_jobs", schema=None) as batch_op:
        batch_op.drop_column("purpose")
    with op.batch_alter_table("video_tasks", schema=None) as batch_op:
        batch_op.drop_column("frame_refs_json")

    op.drop_index(
        "ix_template_frame_candidates_created_at",
        table_name="template_frame_candidates",
    )
    op.drop_index(
        "ix_template_frame_candidates_batch",
        table_name="template_frame_candidates",
    )
    op.drop_table("template_frame_candidates")
    op.drop_index(
        "ix_template_frame_batches_created_at",
        table_name="template_frame_batches",
    )
    op.drop_index(
        "ix_template_frame_batches_spec_version",
        table_name="template_frame_batches",
    )
    op.drop_index(
        "ix_template_frame_batches_owner_status",
        table_name="template_frame_batches",
    )
    op.drop_table("template_frame_batches")
