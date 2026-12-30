"""脚本库写作参考索引（任务 06）：段落 / 句子级索引的抽取、同步与检索。

- 索引单位是「成功报告」：一份报告的 result 里有结构段落、逐镜头口播与整条标签。
  拆解成功 / 重拆 / 人工改标签或修订 / 还原后按 report_id 重建这一份报告的索引；
  删除条目时随报告一起清理。
- 句子特征复用 `speech_features.extract_speech_features`（确定性规则，不调模型）；
- 效果不落指标列：检索时按条目当前的 `yyt_video_id` 经 yyt 注入口按区间聚合，
  排序口径与脚本库一致（消耗 / 3s|5s|10s 播放率，降序；未匹配投放数据的排最后）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.teardown.models import (
    TeardownItem,
    TeardownReport,
    TeardownScriptSegment,
    TeardownScriptSentence,
    TeardownSegmentModule,
)
from modules.teardown.performance import DEFAULT_THRESHOLD
from modules.teardown.performance_math import pass_of
from modules.teardown.script_library import _aggregate, _resolve_range, _weighted_rate
from modules.teardown.script_modules import extract_report_modules
from modules.teardown.script_reference_schema import (
    ReferenceSort,
    ScriptFormulaListOut,
    ScriptFormulaOut,
    ScriptFormulaSegmentOut,
    ScriptReferenceFacetsOut,
    ScriptReferencePatternGroupOut,
    ScriptReferencePatternsOut,
    ScriptReferenceSentenceListOut,
    ScriptReferenceSentenceOut,
)
from modules.teardown.speech_features import (
    FUNCTION_LABELS,
    SENTENCE_FUNCTIONS,
    extract_speech_features,
    sentence_function,
)

#: 未标段落的段落名在公式里的占位（与写作台「未标段落」同文案）
UNLABELED_SEGMENT = "未标段落"

#: 整条手法标签组（报告 video_tags 的组名，与 features.TAG_GROUP_COLUMNS 同源）
TECHNIQUE_GROUPS: tuple[str, ...] = ("手法·开头", "手法·中段", "手法·结尾")
STAGES: tuple[str, ...] = ("opening", "middle", "ending")
SENTENCE_TYPES: tuple[str, ...] = ("question", "exclamation", "imperative", "statement")
_SORT_ATTR: dict[str, str] = {
    "cost": "cost",
    "rate3s": "rate_3s",
    "rate5s": "rate_5s",
    "rate10s": "rate_10s",
}


def _as_str(value: Any) -> str:
    if value is None:
        return ""
    return value.strip() if isinstance(value, str) else str(value).strip()


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _tag_names(value: Any) -> list[str]:
    """[{"tag_id", "name"}] 或 ["名字"] → 去重后的非空名字列表。"""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        name = _as_str(item.get("name")) if isinstance(item, Mapping) else _as_str(item)
        if name and name not in out:
            out.append(name)
    return out


def _technique_names(result: Mapping[str, Any]) -> list[str]:
    names: list[str] = []
    groups = result.get("video_tags")
    if not isinstance(groups, (list, tuple)):
        return names
    for group in groups:
        if not isinstance(group, Mapping):
            continue
        if _as_str(group.get("group_name")) not in TECHNIQUE_GROUPS:
            continue
        for name in _tag_names(group.get("tags")):
            if name not in names:
                names.append(name)
    return names


def extract_report_index(
    result: Mapping[str, Any] | None, *, report_id: str, item_id: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """纯函数：从报告 result 抽「结构段落行」与「口播句子行」。result 为空返回空。"""
    if not isinstance(result, Mapping):
        return [], []

    shots = [s for s in (result.get("shots") or []) if isinstance(s, Mapping)]
    shots_by_index: dict[int, Mapping[str, Any]] = {}
    shot_counts: dict[int, int] = {}
    for shot in shots:
        shot_index = _as_int(shot.get("index"), 0)
        shots_by_index[shot_index] = shot
        seg_index = _as_int(shot.get("segment_index"), 0)
        shot_counts[seg_index] = shot_counts.get(seg_index, 0) + 1

    segments: list[dict[str, Any]] = []
    seg_by_index: dict[int, dict[str, Any]] = {}
    for pos, seg in enumerate(
        s for s in (result.get("structure_segments") or []) if isinstance(s, Mapping)
    ):
        index = _as_int(seg.get("index"), pos)
        row: dict[str, Any] = {
            "report_id": report_id,
            "item_id": item_id,
            "segment_index": index,
            "label": _as_str(seg.get("label"))[:80],
            "stage": _as_str(seg.get("stage"))[:16],
            "start_sec": _as_float(seg.get("start_sec")),
            "end_sec": _as_float(seg.get("end_sec")),
            "shot_count": shot_counts.get(index, 0),
        }
        segments.append(row)
        seg_by_index[index] = row

    techniques = _technique_names(result)
    sentences: list[dict[str, Any]] = []
    shot_counter: dict[int, int] = {}
    for feature in extract_speech_features(result):
        shot_index = feature.shot_index
        shot = shots_by_index.get(shot_index) or {}
        seg_index = _as_int(shot.get("segment_index"), 0)
        seg_row = seg_by_index.get(seg_index) or {}
        seg_label = _as_str(seg_row.get("label"))[:80]
        within = shot_counter.get(shot_index, 0)
        shot_counter[shot_index] = within + 1
        sentences.append(
            {
                "report_id": report_id,
                "item_id": item_id,
                "segment_index": seg_index,
                "segment_label": seg_label,
                "stage": _as_str(seg_row.get("stage"))[:16],
                "shot_index": shot_index,
                "shot_id": _as_str(shot.get("shot_id"))[:40],
                "sentence_index": feature.sentence_index,
                "shot_sentence_index": within,
                "text": feature.text,
                "chars": feature.chars,
                "sentence_type": feature.sentence_type,
                "is_question": bool(feature.is_question),
                "has_price": bool(feature.has_price),
                "emotion_words": list(feature.emotion_words),
                "techniques": list(techniques),
                "function_tags": _tag_names(shot.get("function_tags")),
                "function": sentence_function(
                    feature.text,
                    has_price_value=feature.has_price,
                    sentence_type_value=feature.sentence_type,
                    segment_label=seg_label,
                ),
            }
        )
    return segments, sentences


async def rebuild_report_index(
    session: AsyncSession,
    *,
    report_id: str,
    item_id: str,
    result: Mapping[str, Any] | None,
) -> int:
    """按这一份报告重建索引：先删旧行再写入当前 result；不 commit。返回写入句子数。"""
    await session.execute(
        delete(TeardownScriptSegment).where(TeardownScriptSegment.report_id == report_id)
    )
    await session.execute(
        delete(TeardownScriptSentence).where(TeardownScriptSentence.report_id == report_id)
    )
    await session.execute(
        delete(TeardownSegmentModule).where(TeardownSegmentModule.report_id == report_id)
    )
    segments, sentences = extract_report_index(result, report_id=report_id, item_id=item_id)
    modules = extract_report_modules(
        result, report_id=report_id, item_id=item_id, segments=segments, sentences=sentences
    )
    for row in segments:
        session.add(TeardownScriptSegment(**row))
    for row in sentences:
        session.add(TeardownScriptSentence(**row))
    for row in modules:
        session.add(TeardownSegmentModule(**row))
    await session.flush()
    return len(sentences)


async def rebuild_all_script_index(session: AsyncSession) -> tuple[int, int]:
    """全量重建：清空索引后按全部成功报告重写；不 commit。返回 (报告数, 句子数)。"""
    await session.execute(delete(TeardownScriptSegment))
    await session.execute(delete(TeardownScriptSentence))
    await session.execute(delete(TeardownSegmentModule))
    rows = (
        await session.execute(
            select(TeardownReport.id, TeardownReport.item_id, TeardownReport.result)
            .where(TeardownReport.status == "succeeded")
            .order_by(TeardownReport.created_at.asc(), TeardownReport.id.asc())
        )
    ).all()
    reports = 0
    total_sentences = 0
    for report_id, item_id, result in rows:
        if not isinstance(result, Mapping):
            continue
        segments, sentences = extract_report_index(
            result, report_id=str(report_id), item_id=str(item_id)
        )
        modules = extract_report_modules(
            result,
            report_id=str(report_id),
            item_id=str(item_id),
            segments=segments,
            sentences=sentences,
        )
        for row in segments:
            session.add(TeardownScriptSegment(**row))
        for row in sentences:
            session.add(TeardownScriptSentence(**row))
        for row in modules:
            session.add(TeardownSegmentModule(**row))
        reports += 1
        total_sentences += len(sentences)
    await session.flush()
    return reports, total_sentences


def _verdict(cost: float, pay: float) -> bool | None:
    return pass_of({"cost": cost, "pay": pay}, DEFAULT_THRESHOLD)


def _sentence_out(
    row: TeardownScriptSentence,
    item: TeardownItem | None,
    metric: Any,
) -> ScriptReferenceSentenceOut:
    matched = metric is not None
    return ScriptReferenceSentenceOut(
        report_id=row.report_id,
        item_id=row.item_id,
        item_title=item.title if item is not None else "",
        segment_index=row.segment_index,
        segment_label=row.segment_label,
        stage=row.stage,
        shot_index=row.shot_index,
        shot_id=row.shot_id,
        sentence_index=row.sentence_index,
        shot_sentence_index=row.shot_sentence_index,
        text=row.text,
        chars=row.chars,
        sentence_type=row.sentence_type,
        is_question=row.is_question,
        has_price=row.has_price,
        emotion_words=list(row.emotion_words or []),
        techniques=list(row.techniques or []),
        function_tags=list(row.function_tags or []),
        function=row.function,
        matched=matched,
        cost=round(float(metric.cost), 2) if matched else 0.0,
        rate_3s=metric.rate_3s if matched else None,
        rate_5s=metric.rate_5s if matched else None,
        rate_10s=metric.rate_10s if matched else None,
        passed=_verdict(float(metric.cost), float(metric.pay)) if matched else None,
    )


async def search_sentences(
    session: AsyncSession,
    *,
    q: str = "",
    segment: str = "",
    stage: str = "",
    technique: str = "",
    function_tag: str = "",
    sentence_type: str = "",
    function: str = "",
    is_question: bool | None = None,
    has_price: bool | None = None,
    emotion: str = "",
    sort: ReferenceSort = "cost",
    start_date: str | None = None,
    end_date: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ScriptReferenceSentenceListOut:
    """检索可引用的句子：标量条件走库过滤，手法 / 功能标签 / 情绪词在结果集上过滤；
    效果按成片聚合后在内存里排序分页（索引量级 = 成功报告数，百级）。"""
    start, end = _resolve_range(start_date, end_date)
    stmt = select(TeardownScriptSentence)
    if segment.strip():
        stmt = stmt.where(TeardownScriptSentence.segment_label == segment.strip())
    if stage.strip():
        stmt = stmt.where(TeardownScriptSentence.stage == stage.strip())
    if sentence_type.strip():
        stmt = stmt.where(TeardownScriptSentence.sentence_type == sentence_type.strip())
    if function.strip():
        stmt = stmt.where(TeardownScriptSentence.function == function.strip())
    if is_question is not None:
        stmt = stmt.where(TeardownScriptSentence.is_question.is_(bool(is_question)))
    if has_price is not None:
        stmt = stmt.where(TeardownScriptSentence.has_price.is_(bool(has_price)))
    keyword = q.strip().lower()
    if keyword:
        stmt = stmt.where(
            func.lower(TeardownScriptSentence.text).contains(keyword, autoescape=True)
        )

    rows: list[TeardownScriptSentence] = list(await session.scalars(stmt))
    if technique.strip():
        wanted = technique.strip()
        rows = [r for r in rows if wanted in (r.techniques or [])]
    if function_tag.strip():
        wanted = function_tag.strip()
        rows = [r for r in rows if wanted in (r.function_tags or [])]
    if emotion.strip():
        wanted = emotion.strip()
        rows = [r for r in rows if wanted in (r.emotion_words or [])]

    item_ids = {r.item_id for r in rows}
    items: dict[str, TeardownItem] = {}
    if item_ids:
        items = {
            it.id: it
            for it in await session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
            )
        }
    video_ids = [it.yyt_video_id for it in items.values() if it.yyt_video_id]
    metrics = await _aggregate(video_ids, start, end)
    by_item: dict[str, Any] = {
        it.id: metrics.get(it.yyt_video_id)
        for it in items.values()
        if it.yyt_video_id and it.yyt_video_id in metrics
    }

    attr = _SORT_ATTR.get(sort, "cost")

    def sort_key(row: TeardownScriptSentence) -> tuple[int, float]:
        metric = by_item.get(row.item_id)
        if metric is None:
            return (0, 0.0)
        value = getattr(metric, attr)
        if value is None:
            return (1, -1.0)
        return (1, float(value))

    rows.sort(key=lambda r: (r.report_id, r.segment_index, r.shot_index, r.sentence_index))
    rows.sort(key=sort_key, reverse=True)
    total = len(rows)
    start_pos = max(0, (page - 1) * page_size)
    page_rows = rows[start_pos : start_pos + page_size]
    return ScriptReferenceSentenceListOut(
        items=[
            _sentence_out(r, items.get(r.item_id), by_item.get(r.item_id)) for r in page_rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        sort=sort,
        start_date=start,
        end_date=end,
    )


async def _items_and_metrics(
    session: AsyncSession, rows: Sequence[TeardownScriptSentence], start: str, end: str
) -> tuple[dict[str, TeardownItem], dict[str, Any]]:
    item_ids = {r.item_id for r in rows}
    items: dict[str, TeardownItem] = {}
    if item_ids:
        items = {
            it.id: it
            for it in await session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
            )
        }
    video_ids = [it.yyt_video_id for it in items.values() if it.yyt_video_id]
    metrics = await _aggregate(video_ids, start, end)
    by_item: dict[str, Any] = {
        it.id: metrics.get(it.yyt_video_id)
        for it in items.values()
        if it.yyt_video_id and it.yyt_video_id in metrics
    }
    return items, by_item


def _cost_rank_key(row: TeardownScriptSentence, by_item: Mapping[str, Any]) -> tuple[int, float]:
    metric = by_item.get(row.item_id)
    return (1, float(metric.cost)) if metric is not None else (0, 0.0)


async def sample_sentences_by_function(
    session: AsyncSession,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 5,
) -> ScriptReferencePatternsOut:
    """句式样本：按五类功能分组，每组按所属成片消耗降序取前 limit 条；未归类的句子不出现。"""
    start, end = _resolve_range(start_date, end_date)
    rows = list(
        await session.scalars(
            select(TeardownScriptSentence).where(TeardownScriptSentence.function != "")
        )
    )
    items, by_item = await _items_and_metrics(session, rows, start, end)
    grouped: dict[str, list[TeardownScriptSentence]] = {}
    for row in rows:
        grouped.setdefault(row.function, []).append(row)
    groups: list[ScriptReferencePatternGroupOut] = []
    for function in SENTENCE_FUNCTIONS:
        group_rows = grouped.get(function, [])
        group_rows.sort(
            key=lambda r: (r.report_id, r.segment_index, r.shot_index, r.sentence_index)
        )
        group_rows.sort(key=lambda r: _cost_rank_key(r, by_item), reverse=True)
        groups.append(
            ScriptReferencePatternGroupOut(
                function=function,
                label=FUNCTION_LABELS.get(function, function),
                total=len(group_rows),
                samples=[
                    _sentence_out(r, items.get(r.item_id), by_item.get(r.item_id))
                    for r in group_rows[:limit]
                ],
            )
        )
    return ScriptReferencePatternsOut(groups=groups, start_date=start, end_date=end)


async def list_formulas(
    session: AsyncSession,
    *,
    sort: ReferenceSort = "cost",
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 30,
) -> ScriptFormulaListOut:
    """结构公式列表：段落序列相同的报告成一组，按区间效果排序并带池内条数。"""
    from modules.teardown.review import DEFAULT_MIN_COST

    start, end = _resolve_range(start_date, end_date)
    seg_rows = list(
        await session.scalars(
            select(TeardownScriptSegment).order_by(
                TeardownScriptSegment.report_id, TeardownScriptSegment.segment_index
            )
        )
    )
    by_report: dict[str, list[TeardownScriptSegment]] = {}
    for seg in seg_rows:
        by_report.setdefault(seg.report_id, []).append(seg)
    groups: dict[str, list[tuple[str, list[TeardownScriptSegment]]]] = {}
    report_item: dict[str, str] = {}
    for report_id, segs in by_report.items():
        segs.sort(key=lambda s: s.segment_index)
        report_item[report_id] = segs[0].item_id
        key = " → ".join(s.label or UNLABELED_SEGMENT for s in segs)
        groups.setdefault(key, []).append((report_id, segs))

    item_ids = set(report_item.values())
    items: dict[str, TeardownItem] = {}
    if item_ids:
        items = {
            it.id: it
            for it in await session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
            )
        }
    video_ids = [it.yyt_video_id for it in items.values() if it.yyt_video_id]
    metrics = await _aggregate(video_ids, start, end)
    by_item: dict[str, Any] = {
        it.id: metrics[it.yyt_video_id]
        for it in items.values()
        if it.yyt_video_id and it.yyt_video_id in metrics
    }

    out: list[ScriptFormulaOut] = []
    for formula, members in groups.items():
        member_item_ids = list(dict.fromkeys(report_item[rid] for rid, _ in members))
        matched = [by_item[iid] for iid in member_item_ids if iid in by_item]
        cost = round(sum(float(m.cost) for m in matched), 2)
        passed = 0
        base = 0
        for metric in matched:
            verdict = pass_of({"cost": metric.cost, "pay": metric.pay}, DEFAULT_THRESHOLD)
            if verdict is None:
                continue
            base += 1
            if verdict:
                passed += 1
        segments_out: list[ScriptFormulaSegmentOut] = []
        for pos in range(len(members[0][1])):
            at_pos = [segs[pos] for _, segs in members]
            durations = [s.end_sec - s.start_sec for s in at_pos if s.end_sec > s.start_sec]
            segments_out.append(
                ScriptFormulaSegmentOut(
                    label=at_pos[0].label or UNLABELED_SEGMENT,
                    stage=next((s.stage for s in at_pos if s.stage), ""),
                    avg_duration_sec=(
                        round(sum(durations) / len(durations), 1) if durations else 0.0
                    ),
                    avg_shot_count=round(sum(s.shot_count for s in at_pos) / len(at_pos), 1),
                )
            )
        out.append(
            ScriptFormulaOut(
                formula=formula,
                segments=segments_out,
                video_count=len(members),
                matched_count=len(matched),
                cost=cost,
                rate_3s=_weighted_rate(matched, "rate_3s"),
                rate_5s=_weighted_rate(matched, "rate_5s"),
                rate_10s=_weighted_rate(matched, "rate_10s"),
                passed=passed,
                pass_base=base,
                verified=bool(matched) and cost >= DEFAULT_MIN_COST,
            )
        )

    attr = _SORT_ATTR.get(sort, "cost")

    def rank_key(formula: ScriptFormulaOut) -> tuple[int, float]:
        if formula.matched_count == 0:
            return (0, 0.0)
        value = getattr(formula, attr)
        if value is None:
            return (1, -1.0)
        return (1, float(value))

    out.sort(key=lambda f: f.formula)
    out.sort(key=rank_key, reverse=True)
    return ScriptFormulaListOut(
        items=out[:limit], total=len(out), sort=sort, start_date=start, end_date=end
    )


async def sentence_facets(session: AsyncSession) -> ScriptReferenceFacetsOut:
    """筛选项：从索引当前内容汇总（段落名去掉未标段落；情绪词 / 手法 / 功能标签去重排序）。"""
    rows = (
        await session.execute(
            select(
                TeardownScriptSentence.segment_label,
                TeardownScriptSentence.stage,
                TeardownScriptSentence.sentence_type,
                TeardownScriptSentence.techniques,
                TeardownScriptSentence.function_tags,
                TeardownScriptSentence.emotion_words,
            )
        )
    ).all()
    segments: set[str] = set()
    stages: set[str] = set()
    types: set[str] = set()
    techniques: set[str] = set()
    function_tags: set[str] = set()
    emotions: set[str] = set()
    for label, stage, sentence_type, techs, funcs, emos in rows:
        if label:
            segments.add(str(label))
        if stage:
            stages.add(str(stage))
        if sentence_type:
            types.add(str(sentence_type))
        techniques.update(str(x) for x in (techs or []) if str(x))
        function_tags.update(str(x) for x in (funcs or []) if str(x))
        emotions.update(str(x) for x in (emos or []) if str(x))

    def ordered(values: set[str], order: Sequence[str]) -> list[str]:
        rank = {v: i for i, v in enumerate(order)}
        return sorted(values, key=lambda v: (rank.get(v, len(order)), v))

    return ScriptReferenceFacetsOut(
        segments=sorted(segments),
        stages=ordered(stages, STAGES),
        techniques=sorted(techniques),
        function_tags=sorted(function_tags),
        sentence_types=ordered(types, SENTENCE_TYPES),
        emotions=sorted(emotions),
    )
