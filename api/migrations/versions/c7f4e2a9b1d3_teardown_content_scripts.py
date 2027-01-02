"""创意脚本（V9.2 04）：新表 + 清理旧脚本库链路表。

Revision ID: c7f4e2a9b1d3
Revises: b7177b2a307d
Create Date: 2027-01-02

- 新建 `teardown_content_scripts` / `teardown_content_script_versions`；
- 直接清理旧脚本库的 9 张表（用户已确认清理旧数据；生产执行前先备份）。
  旧表包括：teardown_creative_scripts、teardown_script_videos、teardown_script_comments、
  teardown_script_status_logs、teardown_script_tasks、teardown_script_task_logs、
  teardown_script_segments、teardown_script_sentences、teardown_segment_modules。
  注意：`teardown_scripts`（翻拍片单）不在此列，保留不动。
- downgrade 重建旧表结构（空表），保证回滚到更早 migration 时旧迁移的 drop_index 能执行；
  旧数据已按确认清理，不恢复。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7f4e2a9b1d3"
down_revision: str | Sequence[str] | None = "b7177b2a307d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_TABLES: tuple[str, ...] = (
    "teardown_segment_modules",
    "teardown_script_sentences",
    "teardown_script_segments",
    "teardown_script_task_logs",
    "teardown_script_tasks",
    "teardown_script_status_logs",
    "teardown_script_comments",
    "teardown_script_videos",
    "teardown_creative_scripts",
)


def _has_table(name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(name))


def _idx(table: str, name: str, columns: list[str]) -> None:
    op.create_index(op.f(name), table, columns, unique=False)


def _create_old_tables() -> None:
    """重建旧脚本库 9 张空表（结构同清理前最后一个 revision，仅用于 downgrade 可回滚）。"""
    if not _has_table("teardown_creative_scripts"):
        op.create_table(
            "teardown_creative_scripts",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("owner_id", sa.String(length=32), nullable=False),
            sa.Column("title", sa.String(length=160), nullable=False),
            sa.Column("category", sa.String(length=40), nullable=False),
            sa.Column("body", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("references", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_creative_scripts")),
        )
        _idx("teardown_creative_scripts", "ix_teardown_creative_scripts_created_at", ["created_at"])
        _idx("teardown_creative_scripts", "ix_teardown_creative_scripts_owner", ["owner_id"])
        _idx("teardown_creative_scripts", "ix_teardown_creative_scripts_status", ["status"])
    if not _has_table("teardown_script_videos"):
        op.create_table(
            "teardown_script_videos",
            sa.Column("script_id", sa.String(length=32), nullable=False),
            sa.Column("video_id", sa.String(length=100), nullable=False),
            sa.Column("created_by", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint(
                "script_id", "video_id", name=op.f("pk_teardown_script_videos")
            ),
        )
        _idx("teardown_script_videos", "ix_teardown_script_videos_created_at", ["created_at"])
    if not _has_table("teardown_script_comments"):
        op.create_table(
            "teardown_script_comments",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("script_id", sa.String(length=32), nullable=False),
            sa.Column("shot_index", sa.Integer(), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("author_id", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_comments")),
        )
        _idx("teardown_script_comments", "ix_teardown_script_comments_created_at", ["created_at"])
        _idx("teardown_script_comments", "ix_teardown_script_comments_script", ["script_id"])
    if not _has_table("teardown_script_status_logs"):
        op.create_table(
            "teardown_script_status_logs",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("script_id", sa.String(length=32), nullable=False),
            sa.Column("from_status", sa.String(length=20), nullable=False),
            sa.Column("to_status", sa.String(length=20), nullable=False),
            sa.Column("actor_id", sa.String(length=32), nullable=False),
            sa.Column("note", sa.String(length=200), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_status_logs")),
        )
        _idx(
            "teardown_script_status_logs",
            "ix_teardown_script_status_logs_created_at",
            ["created_at"],
        )
        _idx("teardown_script_status_logs", "ix_teardown_script_status_logs_script", ["script_id"])
    if not _has_table("teardown_script_tasks"):
        op.create_table(
            "teardown_script_tasks",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("script_id", sa.String(length=32), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("due_date", sa.String(length=10), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("note", sa.String(length=200), nullable=False),
            sa.Column("created_by", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_tasks")),
        )
        _idx("teardown_script_tasks", "ix_teardown_script_tasks_created_at", ["created_at"])
        _idx("teardown_script_tasks", "ix_teardown_script_tasks_script", ["script_id"])
    if not _has_table("teardown_script_task_logs"):
        op.create_table(
            "teardown_script_task_logs",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("task_id", sa.String(length=32), nullable=False),
            sa.Column("script_id", sa.String(length=32), nullable=False),
            sa.Column("from_status", sa.String(length=16), nullable=False),
            sa.Column("to_status", sa.String(length=16), nullable=False),
            sa.Column("actor_id", sa.String(length=32), nullable=False),
            sa.Column("note", sa.String(length=200), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_task_logs")),
        )
        _idx(
            "teardown_script_task_logs",
            "ix_teardown_script_task_logs_created_at",
            ["created_at"],
        )
        _idx("teardown_script_task_logs", "ix_teardown_script_task_logs_task", ["task_id"])
    if not _has_table("teardown_script_segments"):
        op.create_table(
            "teardown_script_segments",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("report_id", sa.String(length=32), nullable=False),
            sa.Column("item_id", sa.String(length=32), nullable=False),
            sa.Column("segment_index", sa.Integer(), nullable=False),
            sa.Column("label", sa.String(length=80), nullable=False),
            sa.Column("stage", sa.String(length=16), nullable=False),
            sa.Column("start_sec", sa.Float(), nullable=False),
            sa.Column("end_sec", sa.Float(), nullable=False),
            sa.Column("shot_count", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_segments")),
        )
        _idx("teardown_script_segments", "ix_teardown_script_segments_created_at", ["created_at"])
        _idx("teardown_script_segments", "ix_teardown_script_segments_item", ["item_id"])
        _idx("teardown_script_segments", "ix_teardown_script_segments_report", ["report_id"])
    if not _has_table("teardown_script_sentences"):
        op.create_table(
            "teardown_script_sentences",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("report_id", sa.String(length=32), nullable=False),
            sa.Column("item_id", sa.String(length=32), nullable=False),
            sa.Column("segment_index", sa.Integer(), nullable=False),
            sa.Column("segment_label", sa.String(length=80), nullable=False),
            sa.Column("stage", sa.String(length=16), nullable=False),
            sa.Column("shot_index", sa.Integer(), nullable=False),
            sa.Column("shot_id", sa.String(length=40), nullable=False),
            sa.Column("sentence_index", sa.Integer(), nullable=False),
            sa.Column("shot_sentence_index", sa.Integer(), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("chars", sa.Integer(), nullable=False),
            sa.Column("sentence_type", sa.String(length=16), nullable=False),
            sa.Column("is_question", sa.Boolean(), nullable=False),
            sa.Column("has_price", sa.Boolean(), nullable=False),
            sa.Column("emotion_words", sa.JSON(), nullable=False),
            sa.Column("techniques", sa.JSON(), nullable=False),
            sa.Column("function_tags", sa.JSON(), nullable=False),
            sa.Column("function", sa.String(length=16), server_default="", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_script_sentences")),
        )
        _idx(
            "teardown_script_sentences",
            "ix_teardown_script_sentences_created_at",
            ["created_at"],
        )
        _idx("teardown_script_sentences", "ix_teardown_script_sentences_item", ["item_id"])
        _idx(
            "teardown_script_sentences",
            "ix_teardown_script_sentences_label",
            ["segment_label"],
        )
        _idx("teardown_script_sentences", "ix_teardown_script_sentences_report", ["report_id"])
        _idx("teardown_script_sentences", "ix_teardown_script_sentences_type", ["sentence_type"])
    if not _has_table("teardown_segment_modules"):
        op.create_table(
            "teardown_segment_modules",
            sa.Column("id", sa.String(length=32), nullable=False),
            sa.Column("report_id", sa.String(length=32), nullable=False),
            sa.Column("item_id", sa.String(length=32), nullable=False),
            sa.Column("segment_index", sa.Integer(), nullable=False),
            sa.Column("label", sa.String(length=80), nullable=False),
            sa.Column("stage", sa.String(length=16), nullable=False),
            sa.Column("start_sec", sa.Float(), nullable=False),
            sa.Column("end_sec", sa.Float(), nullable=False),
            sa.Column("shot_count", sa.Integer(), nullable=False),
            sa.Column("shots", sa.JSON(), nullable=False),
            sa.Column("sentences", sa.JSON(), nullable=False),
            sa.Column("fields", sa.JSON(), nullable=False),
            sa.Column("techniques", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_segment_modules")),
        )
        _idx("teardown_segment_modules", "ix_teardown_segment_modules_created_at", ["created_at"])
        _idx("teardown_segment_modules", "ix_teardown_segment_modules_item", ["item_id"])
        _idx("teardown_segment_modules", "ix_teardown_segment_modules_label", ["label"])
        _idx("teardown_segment_modules", "ix_teardown_segment_modules_report", ["report_id"])
        _idx("teardown_segment_modules", "ix_teardown_segment_modules_stage", ["stage"])


def upgrade() -> None:
    op.create_table(
        "teardown_content_scripts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("framework_code", sa.String(length=40), nullable=False),
        sa.Column("current_version_id", sa.String(length=32), nullable=False),
        sa.Column("current_version_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_content_scripts")),
    )
    op.create_index(
        op.f("ix_teardown_content_scripts_created_at"),
        "teardown_content_scripts",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_content_scripts_owner"),
        "teardown_content_scripts",
        ["owner_id"],
        unique=False,
    )
    op.create_table(
        "teardown_content_script_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("segments", sa.JSON(), nullable=False),
        sa.Column("references", sa.JSON(), nullable=False),
        sa.Column("source_refs", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_content_script_versions")),
        sa.UniqueConstraint(
            "script_id",
            "version_no",
            name="uq_teardown_content_script_versions_script_no",
        ),
    )
    op.create_index(
        op.f("ix_teardown_content_script_versions_created_at"),
        "teardown_content_script_versions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_content_script_versions_script"),
        "teardown_content_script_versions",
        ["script_id"],
        unique=False,
    )
    for table_name in _OLD_TABLES:
        if _has_table(table_name):
            op.drop_table(table_name)


def downgrade() -> None:
    for table_name in ("teardown_content_script_versions", "teardown_content_scripts"):
        if _has_table(table_name):
            op.drop_table(table_name)
    # 旧数据已按确认清理；这里只重建空表结构，保证继续往更早 revision 回滚时旧迁移可执行。
    _create_old_tables()
