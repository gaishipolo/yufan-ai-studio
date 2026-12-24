"""拆解创意条目的搜索文本维护与匹配（Phase 5.3）。

搜索文本列 `teardown_items.search_text` 在写入时拼好：
标题 / 编号（条目 id、柚柚兔视频编号、来源里的平台视频编号）/ 台词（最新成功报告的镜头与转写段落）。
查询统一用 ILIKE/LIKE 匹配这一列；PostgreSQL 上由迁移尝试建 pg_trgm GIN 索引，
没有扩展时退化为顺序扫描（数据量不大时仍可用）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.teardown.models import TeardownItem, TeardownReport

SEARCH_TEXT_MAX = 20000


def transcript_text(result: Any) -> str:
    """从报告结果里取出台词文本（镜头转写 + 转写段落）。"""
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


def build_search_text(
    *,
    item_id: str,
    title: str,
    yyt_video_id: str,
    source_meta: Any,
    result: Any = None,
) -> str:
    parts: list[str] = [str(title or ""), str(yyt_video_id or ""), str(item_id or "")]
    meta = source_meta if isinstance(source_meta, dict) else {}
    for key in ("videoId", "awemeId", "materialId", "video_id", "aweme_id", "material_id"):
        value = meta.get(key)
        if value:
            parts.append(str(value))
    transcript = transcript_text(result)
    if transcript:
        parts.append(transcript)
    return "\n".join(p for p in parts if p).strip()[:SEARCH_TEXT_MAX]


def refresh_item_search_text(item: TeardownItem, result: Any = None) -> None:
    item.search_text = build_search_text(
        item_id=item.id,
        title=item.title or "",
        yyt_video_id=item.yyt_video_id or "",
        source_meta=item.source_meta,
        result=result,
    )


async def latest_succeeded_result(session: AsyncSession, item_id: str) -> Any:
    rows = list(
        await session.scalars(
            select(TeardownReport)
            .where(TeardownReport.item_id == item_id, TeardownReport.status == "succeeded")
            .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
            .limit(1)
        )
    )
    return rows[0].result if rows and isinstance(rows[0].result, dict) else None


async def refresh_item_search_text_from_db(session: AsyncSession, item: TeardownItem) -> None:
    """按最新成功报告重算搜索文本（报告成功 / 补跑修复后调用）。"""
    result = await latest_succeeded_result(session, item.id)
    refresh_item_search_text(item, result)


def escape_like(value: str) -> str:
    """转义 LIKE 通配符（配合 escape='\\' 使用）。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
