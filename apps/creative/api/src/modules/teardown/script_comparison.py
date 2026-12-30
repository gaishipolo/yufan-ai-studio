"""同结构对照（任务 09）：写作台里「我的开头 vs 同结构赢家」与前 3 秒播放率差值。

口径：
- 同结构 = 结构段落名集合的 Jaccard 相似度 ≥ 0.5（复用 structure_fingerprint 的阈值与集合口径，
  段落名为空的段落不参与比较）；
- 赢家 = 同结构成片里 消耗达到复盘门槛（¥500，review.DEFAULT_MIN_COST）且匹配到投放数据、
  前 3 秒播放率最高的一条（并列取消耗更高者）；找不到就返回 no_sample，不编造；
- 我的前 3 秒播放率 = 脚本已关联成片在区间内的聚合（按播放量加权，口径同 02）；
  没有关联成片时只并排开头不给差值。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from modules.teardown.models import (
    TeardownCreativeScript,
    TeardownItem,
    TeardownScriptSegment,
    TeardownScriptSentence,
)
from modules.teardown.review import DEFAULT_MIN_COST
from modules.teardown.script_library import (
    _aggregate,
    _resolve_range,
    _script_video_ids,
    _weighted_rate,
)
from modules.teardown.script_library_schema import (
    ScriptComparisonOut,
    ScriptComparisonWinnerOut,
)
from modules.teardown.structure_fingerprint import DEFAULT_MIN_SIMILARITY


def _segment_set(labels: Sequence[str]) -> frozenset[str]:
    return frozenset(label.strip() for label in labels if label and label.strip())


def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    inter = len(left & right)
    return inter / len(left | right) if inter else 0.0


async def compare_script_opening(
    session: AsyncSession,
    script_id: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> ScriptComparisonOut:
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    start, end = _resolve_range(start_date, end_date)
    body = row.body if isinstance(row.body, Mapping) else {}
    shots = [s for s in (body.get("shots") or []) if isinstance(s, Mapping)]
    mine_labels = _segment_set([str(s.get("segment") or "") for s in shots])
    opener = next((s for s in shots if str(s.get("voiceover") or "").strip()), None)
    mine_text = str(opener.get("voiceover") or "").strip() if opener is not None else ""
    mine_segment = str(opener.get("segment") or "").strip() if opener is not None else ""
    if not mine_labels:
        return ScriptComparisonOut(
            status="no_structure", mine_text=mine_text, mine_segment=mine_segment,
            start_date=start, end_date=end,
        )

    # 同结构候选：按段落名集合的 Jaccard 过滤（段落名为空的段落不参与）
    seg_rows = list(
        await session.scalars(
            select(TeardownScriptSegment).order_by(
                TeardownScriptSegment.report_id, TeardownScriptSegment.segment_index
            )
        )
    )
    report_labels: dict[str, set[str]] = {}
    report_item: dict[str, str] = {}
    for seg in seg_rows:
        report_item[seg.report_id] = seg.item_id
        if seg.label.strip():
            report_labels.setdefault(seg.report_id, set()).add(seg.label.strip())
    candidates = [
        rid
        for rid, labels in report_labels.items()
        if _jaccard(mine_labels, frozenset(labels)) >= DEFAULT_MIN_SIMILARITY
    ]
    if not candidates:
        return ScriptComparisonOut(
            status="no_sample", mine_text=mine_text, mine_segment=mine_segment,
            start_date=start, end_date=end,
        )

    item_ids = {report_item[rid] for rid in candidates}
    items: dict[str, TeardownItem] = {
        it.id: it
        for it in await session.scalars(
            select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
        )
    }
    video_ids = [it.yyt_video_id for it in items.values() if it.yyt_video_id]
    metrics = await _aggregate(video_ids, start, end)

    shortlist: list[tuple[float, float, str, TeardownItem, Any]] = []
    for rid in candidates:
        item = items.get(report_item[rid])
        if item is None or not item.yyt_video_id:
            continue
        metric = metrics.get(item.yyt_video_id)
        if metric is None or metric.cost < DEFAULT_MIN_COST or metric.rate_3s is None:
            continue
        shortlist.append((float(metric.rate_3s), float(metric.cost), rid, item, metric))
    if not shortlist:
        return ScriptComparisonOut(
            status="no_sample", mine_text=mine_text, mine_segment=mine_segment,
            start_date=start, end_date=end,
        )
    shortlist.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)

    winner: ScriptComparisonWinnerOut | None = None
    for _rate, _cost, rid, item, metric in shortlist:
        first = await session.scalar(
            select(TeardownScriptSentence)
            .where(TeardownScriptSentence.report_id == rid)
            .order_by(TeardownScriptSentence.sentence_index.asc())
            .limit(1)
        )
        if first is None or not (first.text or "").strip():
            continue
        winner = ScriptComparisonWinnerOut(
            report_id=rid,
            item_id=item.id,
            item_title=item.title or "",
            text=first.text,
            segment_label=first.segment_label,
            cost=round(float(metric.cost), 2),
            rate_3s=metric.rate_3s,
            rate_5s=metric.rate_5s,
            rate_10s=metric.rate_10s,
        )
        break
    if winner is None:
        return ScriptComparisonOut(
            status="no_sample", mine_text=mine_text, mine_segment=mine_segment,
            start_date=start, end_date=end,
        )

    links = await _script_video_ids(session, [script_id])
    my_ids = links.get(script_id, [])
    my_metrics = await _aggregate(my_ids, start, end)
    matched_mine = [my_metrics[vid] for vid in my_ids if vid in my_metrics]
    mine_rate = _weighted_rate(matched_mine, "rate_3s")
    diff: float | None = None
    if mine_rate is not None and winner.rate_3s is not None:
        diff = round(mine_rate - float(winner.rate_3s), 2)
    return ScriptComparisonOut(
        status="ok",
        mine_text=mine_text,
        mine_segment=mine_segment,
        mine_rate_3s=mine_rate,
        mine_matched=bool(matched_mine),
        winner=winner,
        diff_3s=diff,
        start_date=start,
        end_date=end,
    )
