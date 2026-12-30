"""脚本库 · 段落模块（任务 10）：抽取、检索与效果聚合。

模块 = 结构段落 + 段内镜头 + 段内句子 + 按阶段引用的整条字段与手法标签；
段落名为空的标「未标段落」：可检索，但不进段落名筛选项（用 unlabeled 开关单独筛）。
模块随报告索引一起重建（见 script_reference.rebuild_report_index / rebuild_all_script_index）；
效果读时按 item 的 yyt_video_id 聚合，不落指标列。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.teardown.models import TeardownItem, TeardownSegmentModule
from modules.teardown.performance import DEFAULT_THRESHOLD
from modules.teardown.performance_math import pass_of
from modules.teardown.script_library import _aggregate, _resolve_range
from modules.teardown.script_reference_schema import (
    ScriptModuleFacetsOut,
    ScriptModuleFieldOut,
    ScriptModuleListOut,
    ScriptModuleSentenceOut,
    ScriptModuleShotOut,
    ScriptSegmentModuleOut,
)

STAGE_TECH_GROUPS: dict[str, str] = {
    "opening": "手法·开头",
    "middle": "手法·中段",
    "ending": "手法·结尾",
}
#: 按阶段引用的整条字段 key（与拆解模板内置整条字段 key 一致）
STAGE_FIELD_KEYS: dict[str, tuple[str, ...]] = {
    "opening": ("content_direction", "hook_5s", "pain_points", "audience"),
    "middle": ("core_selling_points", "mid_selling_points", "trust_evidence"),
    "ending": ("price_mechanism", "ending_guide", "viral_attribution"),
}
STAGES: tuple[str, ...] = ("opening", "middle", "ending")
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


def _as_str_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [s for s in (_as_str(v) for v in value) if s]
    text = _as_str(value)
    return [text] if text else []


def _tag_names(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        name = _as_str(item.get("name")) if isinstance(item, Mapping) else _as_str(item)
        if name and name not in out:
            out.append(name)
    return out


def _field_value(value: Any) -> str | list[str] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [_as_str(v) for v in value if _as_str(v)]
    return _as_str(value)


def extract_report_modules(
    result: Mapping[str, Any] | None,
    *,
    report_id: str,
    item_id: str,
    segments: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """纯函数：从报告 result + 已抽好的段落 / 句子行组装段落模块行。"""
    if not isinstance(result, Mapping):
        return []
    shots_raw = [s for s in (result.get("shots") or []) if isinstance(s, Mapping)]

    fields_by_key: dict[str, dict[str, Any]] = {}
    for field in result.get("video_fields") or []:
        if not isinstance(field, Mapping):
            continue
        key = _as_str(field.get("key"))
        if not key:
            continue
        fields_by_key[key] = {
            "key": key,
            "label": _as_str(field.get("label")),
            "value": _field_value(field.get("value")),
        }

    tech_by_group: dict[str, list[str]] = {}
    all_techs: list[str] = []
    wanted_groups = set(STAGE_TECH_GROUPS.values())
    for group in result.get("video_tags") or []:
        if not isinstance(group, Mapping):
            continue
        group_name = _as_str(group.get("group_name"))
        if group_name not in wanted_groups:
            continue
        names = _tag_names(group.get("tags"))
        tech_by_group[group_name] = names
        for name in names:
            if name not in all_techs:
                all_techs.append(name)

    modules: list[dict[str, Any]] = []
    for seg in segments:
        seg_index = _as_int(seg.get("segment_index"), 0)
        stage = _as_str(seg.get("stage"))
        seg_shots: list[dict[str, Any]] = []
        for shot in shots_raw:
            if _as_int(shot.get("segment_index"), 0) != seg_index:
                continue
            raw_fields = shot.get("fields")
            shot_fields = (
                {
                    _as_str(k): _as_str(v)
                    for k, v in raw_fields.items()
                    if _as_str(k) and v is not None
                }
                if isinstance(raw_fields, Mapping)
                else {}
            )
            seg_shots.append(
                {
                    "index": _as_int(shot.get("index"), len(seg_shots) + 1),
                    "shot_id": _as_str(shot.get("shot_id")),
                    "start_sec": _as_float(shot.get("start_sec")),
                    "end_sec": _as_float(shot.get("end_sec")),
                    "transcript": _as_str(
                        shot.get("transcript_zh") or shot.get("transcript_original")
                    ),
                    "on_screen_text": _as_str_list(shot.get("on_screen_text")),
                    "fields": shot_fields,
                    "function_tags": _tag_names(shot.get("function_tags")),
                }
            )
        seg_sentences = [
            {
                "text": _as_str(row.get("text")),
                "shot_index": _as_int(row.get("shot_index"), 0),
                "sentence_index": _as_int(row.get("sentence_index"), 0),
                "function": _as_str(row.get("function")),
                "sentence_type": _as_str(row.get("sentence_type")) or "statement",
                "is_question": bool(row.get("is_question")),
                "has_price": bool(row.get("has_price")),
                "chars": _as_int(row.get("chars"), 0),
                "emotion_words": _as_str_list(row.get("emotion_words")),
            }
            for row in sentences
            if _as_int(row.get("segment_index"), 0) == seg_index
        ]
        if stage in STAGE_TECH_GROUPS:
            techniques = list(tech_by_group.get(STAGE_TECH_GROUPS[stage], []))
            keys = STAGE_FIELD_KEYS.get(stage, ())
            fields = [fields_by_key[k] for k in keys if k in fields_by_key]
        else:
            # 未标阶段：不硬套阶段映射，引用三组手法与全部整条字段
            techniques = list(all_techs)
            fields = list(fields_by_key.values())
        modules.append(
            {
                "report_id": report_id,
                "item_id": item_id,
                "segment_index": seg_index,
                "label": _as_str(seg.get("label"))[:80],
                "stage": stage[:16],
                "start_sec": _as_float(seg.get("start_sec")),
                "end_sec": _as_float(seg.get("end_sec")),
                "shot_count": _as_int(seg.get("shot_count"), len(seg_shots)),
                "shots": seg_shots,
                "sentences": seg_sentences,
                "fields": fields,
                "techniques": techniques,
            }
        )
    return modules


def _module_out(
    row: TeardownSegmentModule, item: TeardownItem | None, metric: Any
) -> ScriptSegmentModuleOut:
    matched = metric is not None
    label = (row.label or "").strip()
    start_sec = float(row.start_sec or 0.0)
    end_sec = float(row.end_sec or 0.0)
    return ScriptSegmentModuleOut(
        id=row.id,
        report_id=row.report_id,
        item_id=row.item_id,
        item_title=item.title if item is not None else "",
        segment_index=row.segment_index,
        label=label,
        unlabeled=not label,
        stage=row.stage or "",
        start_sec=start_sec,
        end_sec=end_sec,
        duration_sec=round(max(0.0, end_sec - start_sec), 2),
        shot_count=int(row.shot_count or 0),
        shots=[
            ScriptModuleShotOut.model_validate(s)
            for s in (row.shots or [])
            if isinstance(s, Mapping)
        ],
        sentences=[
            ScriptModuleSentenceOut.model_validate(s)
            for s in (row.sentences or [])
            if isinstance(s, Mapping)
        ],
        fields=[
            ScriptModuleFieldOut.model_validate(f)
            for f in (row.fields or [])
            if isinstance(f, Mapping)
        ],
        techniques=list(row.techniques or []),
        matched=matched,
        cost=round(float(metric.cost), 2) if matched else 0.0,
        rate_3s=metric.rate_3s if matched else None,
        rate_5s=metric.rate_5s if matched else None,
        rate_10s=metric.rate_10s if matched else None,
        passed=(
            pass_of({"cost": metric.cost, "pay": metric.pay}, DEFAULT_THRESHOLD)
            if matched
            else None
        ),
    )


async def list_modules(
    session: AsyncSession,
    *,
    segment: str = "",
    stage: str = "",
    technique: str = "",
    unlabeled: bool | None = None,
    sort: str = "cost",
    start_date: str | None = None,
    end_date: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ScriptModuleListOut:
    """模块检索：段落名（不含未标段落）/ 阶段 / 手法过滤 + 是否未标段落开关；按效果排序分页。"""
    start, end = _resolve_range(start_date, end_date)
    stmt = select(TeardownSegmentModule)
    if segment.strip():
        stmt = stmt.where(TeardownSegmentModule.label == segment.strip())
    if stage.strip():
        stmt = stmt.where(TeardownSegmentModule.stage == stage.strip())
    if unlabeled is True:
        stmt = stmt.where(TeardownSegmentModule.label == "")
    elif unlabeled is False:
        stmt = stmt.where(TeardownSegmentModule.label != "")
    rows: list[TeardownSegmentModule] = list(await session.scalars(stmt))
    if technique.strip():
        wanted = technique.strip()
        rows = [r for r in rows if wanted in (r.techniques or [])]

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
        it.id: metrics[it.yyt_video_id]
        for it in items.values()
        if it.yyt_video_id and it.yyt_video_id in metrics
    }

    attr = _SORT_ATTR.get(sort, "cost")

    def sort_key(row: TeardownSegmentModule) -> tuple[int, float]:
        metric = by_item.get(row.item_id)
        if metric is None:
            return (0, 0.0)
        value = getattr(metric, attr)
        if value is None:
            return (1, -1.0)
        return (1, float(value))

    rows.sort(key=lambda r: (r.report_id, r.segment_index))
    rows.sort(key=sort_key, reverse=True)
    total = len(rows)
    start_pos = max(0, (page - 1) * page_size)
    page_rows = rows[start_pos : start_pos + page_size]
    return ScriptModuleListOut(
        items=[_module_out(r, items.get(r.item_id), by_item.get(r.item_id)) for r in page_rows],
        total=total,
        page=page,
        page_size=page_size,
        sort=sort,
        start_date=start,
        end_date=end,
    )


async def module_facets(session: AsyncSession) -> ScriptModuleFacetsOut:
    """模块筛选项：段落名去掉未标段落（空串）；阶段按固定顺序；手法去重排序。"""
    rows = (
        await session.execute(
            select(
                TeardownSegmentModule.label,
                TeardownSegmentModule.stage,
                TeardownSegmentModule.techniques,
            )
        )
    ).all()
    segments: set[str] = set()
    stages: set[str] = set()
    techniques: set[str] = set()
    for label, stage, techs in rows:
        if label:
            segments.add(str(label))
        if stage:
            stages.add(str(stage))
        techniques.update(str(x) for x in (techs or []) if str(x))
    rank = {v: i for i, v in enumerate(STAGES)}
    return ScriptModuleFacetsOut(
        segments=sorted(segments),
        stages=sorted(stages, key=lambda v: (rank.get(v, len(STAGES)), v)),
        techniques=sorted(techniques),
    )
