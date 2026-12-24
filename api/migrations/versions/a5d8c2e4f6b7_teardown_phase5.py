"""Phase 5：条目 revision / 搜索文本、洞察勾选范围、导出台账。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "a5d8c2e4f6b7"
down_revision: str | Sequence[str] | None = "f1c3a7d9e2b5"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")


def _transcript_text(result: Any) -> str:
    if not isinstance(result, dict):
        return ""
    parts: list[str] = []
    for shot in result.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        for key in ("transcript_zh", "transcript_original"):
            text = str(shot.get(key) or "").strip()
            if text:
                parts.append(text)
    for seg in result.get("transcript_segments") or []:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "").strip()
        if text:
            parts.append(text)
    return " ".join(parts)


def _search_text(
    item_id: str,
    title: str,
    yyt_video_id: str,
    source_meta: Any,
    result: Any,
) -> str:
    parts: list[str] = [title or "", yyt_video_id or "", item_id or ""]
    meta = source_meta if isinstance(source_meta, dict) else {}
    for key in ("videoId", "awemeId", "materialId", "video_id", "aweme_id", "material_id"):
        value = meta.get(key)
        if value:
            parts.append(str(value))
    transcript = _transcript_text(result)
    if transcript:
        parts.append(transcript)
    return "\n".join(p for p in parts if p).strip()[:20000]


def _backfill_search_text() -> None:
    conn = op.get_bind()
    items = sa.table(
        "teardown_items",
        sa.column("id", sa.String),
        sa.column("title", sa.String),
        sa.column("yyt_video_id", sa.String),
        sa.column("source_meta", sa.JSON),
        sa.column("search_text", sa.Text),
    )
    reports = sa.table(
        "teardown_reports",
        sa.column("id", sa.String),
        sa.column("item_id", sa.String),
        sa.column("status", sa.String),
        sa.column("result", sa.JSON),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    latest: dict[str, Any] = {}
    rows = conn.execute(
        sa.select(reports.c.item_id, reports.c.result)
        .where(reports.c.status == "succeeded")
        .order_by(reports.c.item_id, reports.c.created_at, reports.c.id)
    ).all()
    for item_id, result in rows:
        latest[str(item_id)] = result
    item_rows = conn.execute(
        sa.select(
            items.c.id, items.c.title, items.c.yyt_video_id, items.c.source_meta
        )
    ).all()
    for item_id, title, yyt_video_id, source_meta in item_rows:
        text = _search_text(
            str(item_id),
            str(title or ""),
            str(yyt_video_id or ""),
            source_meta,
            latest.get(str(item_id)),
        )
        conn.execute(
            sa.update(items).where(items.c.id == item_id).values(search_text=text)
        )


def _ensure_trgm_index() -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    try:
        with conn.begin_nested():
            conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            conn.execute(
                sa.text(
                    "CREATE INDEX IF NOT EXISTS ix_teardown_items_search_trgm "
                    "ON teardown_items USING gin (search_text gin_trgm_ops)"
                )
            )
    except Exception as exc:  # noqa: BLE001 - 没权限装扩展时退回普通 ILIKE
        logger.warning("pg_trgm 扩展 / 索引不可用，搜索退回 ILIKE：%s", exc)


def upgrade() -> None:
    op.add_column(
        "teardown_items",
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "teardown_items",
        sa.Column("search_text", sa.Text(), server_default="", nullable=False),
    )
    op.add_column(
        "teardown_agent_threads",
        sa.Column(
            "scope_item_ids", sa.JSON(), server_default=sa.text("'[]'"), nullable=False
        ),
    )
    op.add_column(
        "teardown_agent_insights",
        sa.Column(
            "scope_item_ids", sa.JSON(), server_default=sa.text("'[]'"), nullable=False
        ),
    )
    op.create_table(
        "teardown_exports",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("ref_id", sa.String(length=32), nullable=False),
        sa.Column("file_name", sa.String(length=255), server_default="", nullable=False),
        sa.Column("storage_key", sa.String(length=512), server_default="", nullable=False),
        sa.Column("sha256", sa.String(length=64), server_default="", nullable=False),
        sa.Column("size_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("row_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by", sa.String(length=32), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_exports")),
    )
    op.create_index(
        op.f("ix_teardown_exports_created_at"),
        "teardown_exports",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_teardown_exports_ref",
        "teardown_exports",
        ["ref_id", "kind"],
        unique=False,
    )
    _backfill_search_text()
    _ensure_trgm_index()


def downgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        conn.execute(sa.text("DROP INDEX IF EXISTS ix_teardown_items_search_trgm"))
    op.drop_index("ix_teardown_exports_ref", table_name="teardown_exports")
    op.drop_index(
        op.f("ix_teardown_exports_created_at"), table_name="teardown_exports"
    )
    op.drop_table("teardown_exports")
    op.drop_column("teardown_agent_insights", "scope_item_ids")
    op.drop_column("teardown_agent_threads", "scope_item_ids")
    op.drop_column("teardown_items", "search_text")
    op.drop_column("teardown_items", "revision")
