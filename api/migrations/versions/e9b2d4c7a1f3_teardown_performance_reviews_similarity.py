"""表现分析看板（Phase 3）：元素复核版本表与相似片段表。"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9b2d4c7a1f3"
down_revision: str | Sequence[str] | None = "c3f8a1d6e2b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teardown_performance_reviews",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("report_id", sa.String(length=32), nullable=False),
        sa.Column("shot_index", sa.Integer(), nullable=False),
        sa.Column("element_version", sa.String(length=64), server_default="", nullable=False),
        sa.Column("rev", sa.Integer(), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=300), server_default="", nullable=False),
        sa.Column("created_by", sa.String(length=32), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_performance_reviews")),
        sa.UniqueConstraint(
            "report_id",
            "shot_index",
            "element_version",
            "rev",
            name="uq_teardown_perf_review",
        ),
    )
    op.create_index(
        op.f("ix_teardown_performance_reviews_created_at"),
        "teardown_performance_reviews",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_perf_review_report",
        "teardown_performance_reviews",
        ["report_id", "shot_index"],
        unique=False,
    )
    op.create_table(
        "teardown_similarity_matches",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("item_a", sa.String(length=32), nullable=False),
        sa.Column("item_b", sa.String(length=32), nullable=False),
        sa.Column("shot_a", sa.Integer(), nullable=False),
        sa.Column("shot_b", sa.Integer(), nullable=False),
        sa.Column("start_a", sa.Float(), nullable=False),
        sa.Column("end_a", sa.Float(), nullable=False),
        sa.Column("start_b", sa.Float(), nullable=False),
        sa.Column("end_b", sa.Float(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("scanner_version", sa.String(length=64), server_default="", nullable=False),
        sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_similarity_matches")),
        sa.UniqueConstraint(
            "item_a",
            "item_b",
            "shot_a",
            "shot_b",
            "scanner_version",
            name="uq_teardown_similarity_match",
        ),
    )
    op.create_index(
        op.f("ix_teardown_similarity_matches_created_at"),
        "teardown_similarity_matches",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_similarity_item_a",
        "teardown_similarity_matches",
        ["item_a"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_similarity_item_b",
        "teardown_similarity_matches",
        ["item_b"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_teardown_similarity_item_b", table_name="teardown_similarity_matches")
    op.drop_index("ix_teardown_similarity_item_a", table_name="teardown_similarity_matches")
    op.drop_index(
        op.f("ix_teardown_similarity_matches_created_at"),
        table_name="teardown_similarity_matches",
    )
    op.drop_table("teardown_similarity_matches")
    op.drop_index("ix_teardown_perf_review_report", table_name="teardown_performance_reviews")
    op.drop_index(
        op.f("ix_teardown_performance_reviews_created_at"),
        table_name="teardown_performance_reviews",
    )
    op.drop_table("teardown_performance_reviews")
