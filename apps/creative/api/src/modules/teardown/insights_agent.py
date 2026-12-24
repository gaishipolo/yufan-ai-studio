"""AI 洞察 Agent：在固定筛选范围内用只读工具查拆解、多轮回答并校验引用。

- 范围快照：与 AI 洞察归纳同一口径（按产品/竞品/归属筛创意，每条取最新成功报告 + 当前词表）；
- 工具：6 个只读（列视频、读拆解、按标签统计、找片段、两组对比、逐片对照）+ 1 个存成洞察
  （只标记本次对话，不修改报告）；
- 引用：回答里的 [[拆解编号#镜头号]] 逐条校验 report 在范围内且镜头号存在，有效引用生成卡片，
  无效引用剔除并记 warning；超出轮次/时间/token 限额由 infra/llm 工具回路抛 ToolLoopLimitError。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest
from infra.llm import (
    CompleteFn,
    LlmMessage,
    LlmRequest,
    LlmToolCall,
    LlmUsage,
    ToolHandler,
    ToolLoopLimitError,
    run_tool_loop,
)
from modules.teardown.compare import build_blocks
from modules.teardown.insights import aggregate_insights
from modules.teardown.llm_settings import (
    FeatureRuntime,
    FeatureState,
    render_user_prompt,
    runtime_config,
    saved_model,
)
from modules.teardown.models import (
    TeardownItem,
    TeardownReport,
    TeardownTag,
    TeardownTagGroup,
)
from modules.teardown.pipeline import select_models

#: 同时最多几个问题在答（按数据库里 status=running 的轮次数计算）
AGENT_RUNNING_LIMIT = 2
#: 一个问题最多调用模型 14 轮（含最终无工具调用的那一轮）
AGENT_MAX_LLM_CALLS = 14
#: 单次问答总时长上限（秒）
AGENT_TURN_TIMEOUT_SEC = 6 * 60
#: 单次问答累计 token 上限
AGENT_MAX_TOTAL_TOKENS = 120_000
#: 用户问题最大字数
AGENT_QUESTION_MAX_CHARS = 2000
#: 存成洞察的标题最大字数
AGENT_SAVED_TITLE_MAX = 30

CITE_RE = re.compile(r"\[\[([^\[\]\n]{0,80})\]\]")
_SHOT_PART_RE = re.compile(r"^(\d{1,3})(?:-(\d{1,3}))?$")
_STAGE_LABELS: dict[str, str] = {
    "opening": "开头",
    "middle": "中段",
    "ending": "结尾",
    "unmarked": "未标阶段",
}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return value.strip() if isinstance(value, str) else ""


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


@dataclass(slots=True)
class AgentScope:
    """一次会话固定的筛选范围与范围内视频/词表快照。"""

    product_id: str
    competitor_id: str
    ownership_kind: str
    videos: list[dict[str, Any]]
    vocab: dict[str, Any]
    item_ids: list[str] = field(default_factory=list)


async def load_agent_scope(
    session: AsyncSession,
    *,
    product_id: str = "",
    competitor_id: str = "",
    ownership_kind: str = "",
    item_ids: Sequence[str] = (),
) -> AgentScope:
    """按产品/竞品/归属筛选或按勾选素材，每条创意取最新成功报告，并带上当前词表。"""
    if ownership_kind not in ("", "self", "competitor"):
        raise BadRequest("归属筛选不合法")
    picked_ids = list(dict.fromkeys(i.strip() for i in item_ids if i and i.strip()))
    item_stmt = select(TeardownItem)
    if picked_ids:
        item_stmt = item_stmt.where(TeardownItem.id.in_(picked_ids))
    else:
        if product_id:
            item_stmt = item_stmt.where(TeardownItem.product_id == product_id)
        if competitor_id:
            item_stmt = item_stmt.where(TeardownItem.competitor_id == competitor_id)
        if ownership_kind:
            item_stmt = item_stmt.where(TeardownItem.ownership_kind == ownership_kind)
    item_rows = list(await session.scalars(item_stmt))
    items: dict[str, TeardownItem] = {item.id: item for item in item_rows}
    picked: list[TeardownReport] = []
    if items:
        rows = list(
            await session.scalars(
                select(TeardownReport)
                .where(
                    TeardownReport.status == "succeeded",
                    TeardownReport.item_id.in_(list(items)),
                )
                .order_by(TeardownReport.created_at.desc(), TeardownReport.id.desc())
            )
        )
        latest: dict[str, TeardownReport] = {}
        for row in rows:
            if row.item_id in latest or not isinstance(row.result, dict):
                continue
            latest[row.item_id] = row
        picked = list(latest.values())

    videos: list[dict[str, Any]] = []
    for row in picked:
        item = items.get(row.item_id)
        videos.append(
            {
                "item_id": row.item_id,
                "report_id": row.id,
                "title": item.title if item is not None else "未命名视频",
                "duration_sec": item.duration_sec if item is not None else 0.0,
                "ownership_kind": item.ownership_kind if item is not None else "",
                "product_id": (item.product_id or "") if item is not None else "",
                "competitor_id": (item.competitor_id or "") if item is not None else "",
                "updated_at": row.updated_at.isoformat() if row.updated_at else "",
                "result": row.result or {},
            }
        )

    groups = list(
        await session.scalars(
            select(TeardownTagGroup).order_by(TeardownTagGroup.sort_order, TeardownTagGroup.id)
        )
    )
    tags = list(
        await session.scalars(
            select(TeardownTag)
            .where(TeardownTag.active.is_(True))
            .order_by(TeardownTag.sort_order, TeardownTag.id)
        )
    )
    vocab: dict[str, Any] = {
        "tags": {
            tag.id: {"name": tag.name, "stage": tag.stage, "group_id": tag.group_id} for tag in tags
        },
        "groups": {group.id: group.name for group in groups},
    }
    if picked_ids:
        order = {item_id: idx for idx, item_id in enumerate(picked_ids)}
        videos.sort(key=lambda v: order.get(str(v["item_id"]), len(order)))
    return AgentScope(
        product_id=product_id,
        competitor_id=competitor_id,
        ownership_kind=ownership_kind,
        item_ids=picked_ids,
        videos=videos,
        vocab=vocab,
    )


# ---------------- 读取辅助 ----------------


def _vocab_tags(vocab: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    raw = _dict(vocab.get("tags"))
    return {str(k): _dict(v) for k, v in raw.items() if isinstance(v, dict)}


def _as_id_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        items = [_text(v) for v in value]
    elif isinstance(value, str):
        items = [part for part in re.split(r"[\s,，、;；]+", value) if part]
    else:
        return []
    out: list[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def _words(value: Any) -> list[str]:
    return [w for w in re.split(r"[\s,，、;；|/]+", _text(value).lower()) if w]


def _has_any(text: str, words: Sequence[str]) -> bool:
    return not words or any(word in text for word in words)


def _arg_str(args: Mapping[str, Any], key: str) -> str:
    return _text(args.get(key))


def _arg_int(args: Mapping[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    raw = args.get(key)
    try:
        value = int(raw) if raw is not None and raw != "" else default
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def _resolve_tag_name(name: str, tag_id: str, vocab_tags: Mapping[str, dict[str, Any]]) -> str:
    entry = vocab_tags.get(tag_id) if tag_id else None
    if entry:
        return _text(entry.get("name")) or name
    return name


def _segment_info(
    seg: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]
) -> tuple[str, str]:
    tag_id = _text(seg.get("tag_id"))
    label = _text(seg.get("label")) or "未命名"
    stage = _text(seg.get("stage")) or "unmarked"
    entry = vocab_tags.get(tag_id) if tag_id else None
    if entry:
        label = _text(entry.get("name")) or label
        stage = _text(entry.get("stage")) or "unmarked"
    if stage not in _STAGE_LABELS:
        stage = "unmarked"
    return label, stage


def _video_shot_rows(
    video: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    result = _dict(video.get("result"))
    segments: dict[int, dict[str, Any]] = {}
    for seg in _list(result.get("structure_segments")):
        if not isinstance(seg, dict):
            continue
        try:
            segments[int(seg.get("index", -1))] = seg
        except (TypeError, ValueError):
            continue
    rows: list[dict[str, Any]] = []
    for shot in _list(result.get("shots")):
        if not isinstance(shot, dict):
            continue
        try:
            index = int(shot.get("index") or 0)
        except (TypeError, ValueError):
            index = 0
        try:
            seg_index = int(shot.get("segment_index", 0))
        except (TypeError, ValueError):
            seg_index = 0
        seg = segments.get(seg_index) or {}
        label, stage = _segment_info(seg, vocab_tags) if seg else ("未命名", "unmarked")
        tags: list[str] = []
        for raw_tag in _list(shot.get("function_tags")):
            tag = _dict(raw_tag)
            name = _text(tag.get("name"))
            tag_id = _text(tag.get("tag_id"))
            name = _resolve_tag_name(name, tag_id, vocab_tags)
            if name and name not in tags:
                tags.append(name)
        start = round(_num(shot.get("start_sec")), 2)
        end = round(_num(shot.get("end_sec")), 2)
        rows.append(
            {
                "index": index,
                "segment_index": seg_index,
                "segment_label": label,
                "stage": stage,
                "start_sec": start,
                "end_sec": end,
                "transcript": _text(shot.get("transcript_zh"))
                or _text(shot.get("transcript_original")),
                "proven_selling_points": _text(shot.get("proven_selling_points")),
                "on_screen_text": [_text(t) for t in _list(shot.get("on_screen_text")) if _text(t)],
                "function_tags": tags,
            }
        )
    rows.sort(key=lambda r: (r["start_sec"], r["index"]))
    return rows


def _video_has_tags(video: Mapping[str, Any]) -> bool:
    result = _dict(video.get("result"))
    for group in _list(result.get("video_tags")):
        if isinstance(group, dict):
            for tag in _list(group.get("tags")):
                if isinstance(tag, dict) and (_text(tag.get("tag_id")) or _text(tag.get("name"))):
                    return True
    return False


def _video_tag_names(
    video: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]
) -> list[str]:
    result = _dict(video.get("result"))
    names: list[str] = []
    for group in _list(result.get("video_tags")):
        if not isinstance(group, dict):
            continue
        for tag in _list(group.get("tags")):
            if not isinstance(tag, dict):
                continue
            name = _resolve_tag_name(_text(tag.get("name")), _text(tag.get("tag_id")), vocab_tags)
            if name and name not in names:
                names.append(name)
    return names


def _video_fields(video: Mapping[str, Any]) -> list[dict[str, str]]:
    result = _dict(video.get("result"))
    out: list[dict[str, str]] = []
    for raw in _list(result.get("video_fields")):
        field = _dict(raw)
        value = field.get("value")
        if isinstance(value, list):
            text = "、".join(str(x) for x in value if _text(x))
        else:
            text = _text(value)
        if not text:
            continue
        out.append({"label": _text(field.get("label")), "value": text[:200]})
    return out


def _video_formula(video: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]) -> str:
    result = _dict(video.get("result"))
    parts = [
        _segment_info(seg, vocab_tags)[0]
        for seg in _list(result.get("structure_segments"))
        if isinstance(seg, dict)
    ]
    return " → ".join(parts)


def _video_search_text(video: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]) -> str:
    chunks: list[str] = [_text(video.get("title"))]
    chunks.extend(f["label"] + " " + f["value"] for f in _video_fields(video))
    chunks.extend(_video_tag_names(video, vocab_tags))
    chunks.append(_video_formula(video, vocab_tags))
    for shot in _video_shot_rows(video, vocab_tags):
        chunks.append(shot["transcript"])
        chunks.append(shot["proven_selling_points"])
        chunks.extend(shot["on_screen_text"])
        chunks.extend(shot["function_tags"])
    return " ".join(c for c in chunks if c).lower()


def _filter_videos(
    scope: AgentScope,
    *,
    keyword: str = "",
    report_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    rows = scope.videos
    if report_ids:
        wanted = set(report_ids)
        rows = [v for v in rows if _text(v.get("report_id")) in wanted]
    words = _words(keyword)
    if words:
        vocab_tags = _vocab_tags(scope.vocab)
        rows = [v for v in rows if _has_any(_video_search_text(v, vocab_tags), words)]
    return rows


def _video_row(
    video: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    report_id = _text(video.get("report_id"))
    result = _dict(video.get("result"))
    return {
        "id": report_id,
        "report_id": report_id,
        "cite": f"[[{report_id}]]",
        "title": _text(video.get("title")) or "未命名视频",
        "duration_sec": round(_num(video.get("duration_sec")), 2),
        "ownership_kind": _text(video.get("ownership_kind")),
        "shot_count": len(_list(result.get("shots"))),
        "tagged": _video_has_tags(video),
        "video_tags": _video_tag_names(video, vocab_tags)[:8],
        "formula": _video_formula(video, vocab_tags)[:160],
    }


# ---------------- 工具实现 ----------------


def _tool_list_videos(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    rows = _filter_videos(
        ctx.scope,
        keyword=_arg_str(args, "keyword"),
        report_ids=_as_id_list(args.get("report_ids")),
    )
    limit = _arg_int(args, "limit", 20, 1, 50)
    vocab_tags = _vocab_tags(ctx.scope.vocab)
    videos = [_video_row(v, vocab_tags) for v in rows[:limit]]
    return {
        "scope_total": len(ctx.scope.videos),
        "matched": len(rows),
        "untagged_total": sum(1 for v in rows if not _video_has_tags(v)),
        "listed": len(videos),
        "videos": videos,
    }


def _tool_read_breakdown(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    ids = _as_id_list(args.get("report_ids"))[:6]
    if not ids:
        raise ValueError("report_ids 不能为空：先用 list_videos 拿编号")
    by_id = {_text(v.get("report_id")): v for v in ctx.scope.videos}
    vocab_tags = _vocab_tags(ctx.scope.vocab)
    with_shots = args.get("with_shots", True) is not False
    breakdowns: list[dict[str, Any]] = []
    for report_id in ids:
        video = by_id.get(report_id)
        if video is None:
            continue
        result = _dict(video.get("result"))
        segments = []
        for seg in _list(result.get("structure_segments")):
            if not isinstance(seg, dict):
                continue
            label, stage = _segment_info(seg, vocab_tags)
            segments.append(
                {
                    "index": seg.get("index"),
                    "label": label,
                    "stage": stage,
                    "start_sec": round(_num(seg.get("start_sec")), 2),
                    "end_sec": round(_num(seg.get("end_sec")), 2),
                }
            )
        groups: list[dict[str, Any]] = []
        for raw_group in _list(result.get("video_tags")):
            group = _dict(raw_group)
            names: list[str] = []
            for raw_tag in _list(group.get("tags")):
                tag = _dict(raw_tag)
                name = _resolve_tag_name(
                    _text(tag.get("name")), _text(tag.get("tag_id")), vocab_tags
                )
                if name and name not in names:
                    names.append(name)
            if names:
                groups.append({"group": _text(group.get("group_name")), "tags": names})
        entry: dict[str, Any] = {
            "report_id": report_id,
            "cite": f"[[{report_id}]]",
            "title": _text(video.get("title")) or "未命名视频",
            "duration_sec": round(_num(video.get("duration_sec")), 2),
            "ownership_kind": _text(video.get("ownership_kind")),
            "video_fields": _video_fields(video),
            "video_tags": groups,
            "formula": _video_formula(video, vocab_tags),
            "structure_segments": segments,
            "warnings": [str(w) for w in _list(result.get("warnings")) if _text(w)][:5],
        }
        if with_shots:
            entry["shots"] = [
                {
                    "index": shot["index"],
                    "start_sec": shot["start_sec"],
                    "end_sec": shot["end_sec"],
                    "segment_label": shot["segment_label"],
                    "stage": shot["stage"],
                    "function_tags": shot["function_tags"],
                    "proven_selling_points": shot["proven_selling_points"][:100],
                    "transcript": shot["transcript"][:100],
                    "on_screen_text": shot["on_screen_text"][:5],
                }
                for shot in _video_shot_rows(video, vocab_tags)
            ]
        breakdowns.append(entry)
    missing = [rid for rid in ids if rid not in by_id]
    out: dict[str, Any] = {"breakdowns": breakdowns, "missing": missing}
    if missing:
        out["note"] = "missing 里的编号不在当前范围，别编造它们的内容"
    return out


def _apply_keyword_and_limit(
    rows: list[dict[str, Any]], scope: AgentScope, *, keyword: str, limit: Any
) -> list[dict[str, Any]]:
    words = _words(keyword)
    if words:
        vocab_tags = _vocab_tags(scope.vocab)
        rows = [v for v in rows if _has_any(_video_search_text(v, vocab_tags), words)]
    if limit is not None and limit != "":
        rows = rows[: _arg_int({"limit": limit}, "limit", 20, 1, 500)]
    return rows


def _tool_tag_stats(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    rows = _apply_keyword_and_limit(
        ctx.scope.videos,
        ctx.scope,
        keyword=_arg_str(args, "keyword"),
        limit=args.get("limit"),
    )
    if not rows:
        raise ValueError("当前条件下没有视频可统计，换个关键词或去掉 limit 再试")
    stats = aggregate_insights(rows, ctx.scope.vocab)
    tagged = sum(1 for v in rows if _video_has_tags(v))
    out_stats = {k: v for k, v in stats.items() if k != "videos"}
    return {
        "count": len(rows),
        "tagged": tagged,
        "untagged": len(rows) - tagged,
        "report_ids": [_text(v.get("report_id")) for v in rows],
        "stats": out_stats,
        "note": (
            "数字都是程序算的：function_tags 按镜头计；untagged 是没有任何整条标签的条数"
            "（整条标签统计不含它们）。"
        ),
    }


def _shot_cite(report_id: str, start: int, end: int) -> str:
    if start == end:
        return f"[[{report_id}#{start}]]"
    return f"[[{report_id}#{start}-{end}]]"


def _segment_clips(
    video: Mapping[str, Any], vocab_tags: Mapping[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    report_id = _text(video.get("report_id"))
    result = _dict(video.get("result"))
    shots = _video_shot_rows(video, vocab_tags)
    by_seg: dict[int, list[dict[str, Any]]] = {}
    for shot in shots:
        by_seg.setdefault(int(shot["segment_index"]), []).append(shot)
    clips: list[dict[str, Any]] = []
    for raw_seg in _list(result.get("structure_segments")):
        if not isinstance(raw_seg, dict):
            continue
        raw_index = raw_seg.get("index")
        if raw_index is None:
            continue
        try:
            seg_index = int(raw_index)
        except (TypeError, ValueError):
            continue
        seg_shots = by_seg.get(seg_index) or []
        if not seg_shots:
            continue
        label, stage = _segment_info(raw_seg, vocab_tags)
        first, last = seg_shots[0], seg_shots[-1]
        start = min(shot["start_sec"] for shot in seg_shots)
        end = max(shot["end_sec"] for shot in seg_shots)
        tags: list[str] = []
        for shot in seg_shots:
            for tag in shot["function_tags"]:
                if tag not in tags:
                    tags.append(tag)
        transcripts = " ".join(s["transcript"] for s in seg_shots if s["transcript"])
        screen = " / ".join(t for shot in seg_shots for t in shot["on_screen_text"] if t)
        proven = "；".join(
            dict.fromkeys(
                s["proven_selling_points"] for s in seg_shots if s["proven_selling_points"]
            )
        )
        clips.append(
            {
                "report_id": report_id,
                "title": _text(video.get("title")) or "未命名视频",
                "ownership_kind": _text(video.get("ownership_kind")),
                "cite": _shot_cite(report_id, int(first["index"]), int(last["index"])),
                "stage": stage,
                "segment_label": label,
                "start_sec": round(start, 2),
                "end_sec": round(end, 2),
                "duration_sec": round(max(0.0, end - start), 2),
                "shot_from": int(first["index"]),
                "shot_to": int(last["index"]),
                "function_tags": tags,
                "transcript": transcripts[:160],
                "proven_selling_points": proven[:120],
                "on_screen_text": screen[:120],
                "shots": seg_shots,
            }
        )
    return clips


def _tool_find_segments(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    stage = _arg_str(args, "stage")
    if stage and stage not in _STAGE_LABELS:
        raise ValueError("stage 只能是：" + "、".join(_STAGE_LABELS))
    segment_label = _arg_str(args, "segment_label")
    function_tag = _arg_str(args, "function_tag")
    words = _words(args.get("keyword"))
    limit = _arg_int(args, "limit", 10, 1, 20)
    vocab_tags = _vocab_tags(ctx.scope.vocab)
    matched = 0
    out: list[dict[str, Any]] = []
    for video in ctx.scope.videos:
        for clip in _segment_clips(video, vocab_tags):
            if stage and clip["stage"] != stage:
                continue
            if segment_label and segment_label not in clip["segment_label"]:
                continue
            if function_tag and not any(
                function_tag == tag or function_tag in tag for tag in clip["function_tags"]
            ):
                continue
            if words:
                text = " ".join(
                    [
                        clip["segment_label"],
                        clip["transcript"],
                        clip["proven_selling_points"],
                        clip["on_screen_text"],
                        " ".join(clip["function_tags"]),
                    ]
                    + [s["transcript"] for s in clip["shots"]]
                ).lower()
                if not _has_any(text, words):
                    continue
            matched += 1
            if len(out) < limit:
                item = {k: v for k, v in clip.items() if k != "shots"}
                out.append(item)
    return {"matched": matched, "shown": len(out), "clips": out}


def _pick_group(
    scope: AgentScope, spec: Any, default_label: str
) -> tuple[str, list[dict[str, Any]]]:
    group = _dict(spec)
    label = _text(group.get("label")) or default_label
    rows = _filter_videos(
        scope,
        report_ids=_as_id_list(group.get("report_ids")),
    )
    rows = _apply_keyword_and_limit(
        rows, scope, keyword=_arg_str(group, "keyword"), limit=group.get("limit")
    )
    return label, rows


def _group_payload(
    label: str, rows: list[dict[str, Any]], vocab: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    stats = aggregate_insights(rows, vocab)
    tagged = sum(1 for v in rows if _video_has_tags(v))
    durations = [_num(v.get("duration_sec")) for v in rows]
    seg_list = [
        {"label": s["label"], "stage": s["stage"], "count": s["count"]}
        for s in stats["segments"][:20]
    ]
    tag_list = [
        {"group": g["group_name"], "tag": t["name"], "count": t["count"]}
        for g in stats["video_tags"]
        for t in g["tags"]
    ][:30]
    func_list = [{"name": t["name"], "count": t["count"]} for t in stats["function_tags"][:20]]
    struct_list = [{"formula": s["formula"], "count": s["count"]} for s in stats["structures"][:8]]
    payload = {
        "label": label,
        "count": len(rows),
        "tagged": tagged,
        "untagged": len(rows) - tagged,
        "report_ids": [_text(v.get("report_id")) for v in rows],
        "durations": {
            "avg": round(sum(durations) / len(durations), 2) if durations else None,
            "min": round(min(durations), 2) if durations else None,
            "max": round(max(durations), 2) if durations else None,
        },
        "segments": seg_list,
        "video_tags": tag_list,
        "function_tags": func_list,
        "structures": struct_list,
    }
    raw = {"stats": stats, "tagged": tagged}
    return payload, raw


def _diff_rows(
    a_counts: Mapping[str, int],
    b_counts: Mapping[str, int],
    a_base: int,
    b_base: int,
    limit: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for key in set(a_counts) | set(b_counts):
        a_count = int(a_counts.get(key, 0))
        b_count = int(b_counts.get(key, 0))
        a_pct = round(a_count / a_base * 100, 1) if a_base > 0 else 0.0
        b_pct = round(b_count / b_base * 100, 1) if b_base > 0 else 0.0
        rows.append(
            {
                "key": key,
                "a": a_count,
                "b": b_count,
                "a_pct": a_pct,
                "b_pct": b_pct,
            }
        )
    rows.sort(key=lambda r: (-abs(r["a_pct"] - r["b_pct"]), r["key"]))
    return rows[:limit]


def _tool_compare_groups(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    label_a, rows_a = _pick_group(ctx.scope, args.get("a"), "A 组")
    label_b, rows_b = _pick_group(ctx.scope, args.get("b"), "B 组")
    payload_a, raw_a = _group_payload(label_a, rows_a, ctx.scope.vocab)
    payload_b, raw_b = _group_payload(label_b, rows_b, ctx.scope.vocab)
    stats_a, stats_b = raw_a["stats"], raw_b["stats"]

    def count_map(items: Sequence[Mapping[str, Any]], *keys: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in items:
            key = "·".join(_text(item.get(k)) for k in keys if _text(item.get(k)))
            if key:
                out[key] = out.get(key, 0) + int(item.get("count") or 0)
        return out

    def merged_tags(stats: Mapping[str, Any]) -> dict[str, int]:
        out: dict[str, int] = {}
        for group in stats.get("video_tags") or []:
            gname = _text(group.get("group_name"))
            for tag in group.get("tags") or []:
                key = f"{gname}·{tag['name']}" if gname else str(tag["name"])
                out[key] = out.get(key, 0) + int(tag.get("count") or 0)
        return out

    seg_a = {str(s["label"]): int(s["count"]) for s in stats_a["segments"]}
    seg_b = {str(s["label"]): int(s["count"]) for s in stats_b["segments"]}
    diff = {
        "segments": _diff_rows(
            seg_a, seg_b, int(stats_a["total_segments"]), int(stats_b["total_segments"]), 8
        ),
        "video_tags": _diff_rows(
            merged_tags(stats_a),
            merged_tags(stats_b),
            int(raw_a["tagged"]),
            int(raw_b["tagged"]),
            8,
        ),
        "function_tags": _diff_rows(
            count_map(stats_a["function_tags"], "name"),
            count_map(stats_b["function_tags"], "name"),
            int(stats_a["total_shots"]),
            int(stats_b["total_shots"]),
            8,
        ),
        "structures": _diff_rows(
            count_map(stats_a["structures"], "formula"),
            count_map(stats_b["structures"], "formula"),
            int(stats_a["total_videos"]),
            int(stats_b["total_videos"]),
            5,
        ),
        "durations": {
            "a_avg": payload_a["durations"]["avg"],
            "b_avg": payload_b["durations"]["avg"],
        },
    }
    return {
        "a": payload_a,
        "b": payload_b,
        "diff": diff,
        "note": (
            "数字都是程序算的：segments 百分比按段落总数、video_tags 按已打整条标签条数、"
            "function_tags 按镜头总数、structures 按视频总数计算；没有同口径投放数据，"
            "不能把差异直接当成效果优劣。"
        ),
    }


def _tool_compare_videos(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    ids = _as_id_list(args.get("report_ids"))
    if len(ids) != 2 or ids[0] == ids[1]:
        raise ValueError("请选择当前范围里的两条不同视频（report_ids 传 2 个编号）")
    by_id = {_text(v.get("report_id")): v for v in ctx.scope.videos}
    videos = [by_id.get(rid) for rid in ids]
    if any(v is None for v in videos):
        raise ValueError("视频不在当前筛选范围，先用 list_videos 拿当前范围的编号")
    vocab_tags = _vocab_tags(ctx.scope.vocab)
    sources: list[dict[str, Any]] = []
    for prefix, video in zip(("a", "b"), videos, strict=True):
        assert video is not None
        blocks, stats = build_blocks(_dict(video.get("result")), prefix)
        report_id = _text(video.get("report_id"))
        sources.append(
            {
                "report_id": report_id,
                "cite": f"[[{report_id}]]",
                "title": _text(video.get("title")) or "未命名视频",
                "ownership_kind": _text(video.get("ownership_kind")),
                "duration_sec": round(_num(video.get("duration_sec")), 2),
                "video_fields": _video_fields(video)[:8],
                "video_tags": _video_tag_names(video, vocab_tags)[:8],
                "blocks": blocks,
                "stats": stats,
            }
        )
    return {
        "sources": sources,
        "note": (
            "只判断内容差异，不把差异等同优劣；没有同口径投放数据时不能作效果归因。"
            "引用镜头写成 [[report_id#镜头号]]（一段写 [[report_id#3-5]]），编号照抄 sources。"
        ),
    }


def _tool_save_insight(ctx: AgentTurnContext, args: Mapping[str, Any]) -> dict[str, Any]:
    title = _text(args.get("title"))[:AGENT_SAVED_TITLE_MAX]
    if not title:
        raise ValueError("title 不能为空")
    ctx.saved_title = title
    return {"saved": True, "title": title}


@dataclass(slots=True)
class AgentTurnContext:
    scope: AgentScope
    saved_title: str = ""


def _tool_def(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
            },
        },
    }


_STR: dict[str, Any] = {"type": "string"}
_STRS: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
_INT: dict[str, Any] = {"type": "integer"}
_BOOL: dict[str, Any] = {"type": "boolean"}

FILTER_PROPS: dict[str, Any] = {
    "keyword": {
        **_STR,
        "description": "按标题、整条字段/标签、段落、台词、卖点、画面文字、功能标签模糊匹配",
    },
    "report_ids": {**_STRS, "description": "只看这几条拆解编号（list_videos 给的 report_id）"},
}

TOOL_DEFS: list[dict[str, Any]] = [
    _tool_def(
        "list_videos",
        "列当前筛选范围内已拆好的视频：返回编号 report_id、标题、归属、时长、镜头数、整条标签、"
        "结构公式；limit 默认 20 最多 50，可再按 keyword / report_ids 筛。",
        {**FILTER_PROPS, "limit": {**_INT, "description": "最多几条，默认 20，最多 50"}},
    ),
    _tool_def(
        "read_breakdown",
        "读一条或几条拆解详情：整条字段、整条标签、结构段落、结构公式、逐镜头（时间、段落、"
        "功能标签、卖点、台词、画面文字）。一次最多 6 条；只看整条概况时 with_shots=false。",
        {
            "report_ids": {**_STRS, "description": "拆解编号（list_videos 给的 report_id）"},
            "with_shots": {**_BOOL, "description": "要不要逐镜头，默认 true"},
        },
        required=("report_ids",),
    ),
    _tool_def(
        "tag_stats",
        "对一批视频做统计（程序算的）：阶段、结构段落、整条标签、逐镜头功能标签、结构公式的频次，"
        "并返回 tagged / untagged 条数；可按 keyword 或 limit（取前几条）筛，不给就是整个范围。",
        {**FILTER_PROPS, "limit": {**_INT, "description": "只取前几条再统计"}},
    ),
    _tool_def(
        "find_segments",
        "按段落找片段：可再按 stage（opening/middle/ending/unmarked）、段落名、功能标签、关键词筛；"
        "返回每个片段的 cite、时间、台词、卖点、画面文字、功能标签。找开头创意/结尾催单用它。",
        {
            "stage": {**_STR, "description": "段落阶段：opening / middle / ending / unmarked"},
            "segment_label": {**_STR, "description": "段落名包含的词"},
            "function_tag": {**_STR, "description": "镜头功能标签（如 产品展示）"},
            "keyword": {**_STR, "description": "在这一段台词、卖点、画面文字里找的词"},
            "limit": {**_INT, "description": "最多几个片段，默认 10，最多 20"},
        },
    ),
    _tool_def(
        "compare_groups",
        "两组视频对比（程序算）：每组的段落、整条标签、功能标签、结构公式频次与时长，并给出占比差；"
        "每组可给 report_ids / keyword / limit 选组。",
        {
            "a": {
                "type": "object",
                "description": "第一组：{label?, report_ids?, keyword?, limit?}",
            },
            "b": {
                "type": "object",
                "description": "第二组：{label?, report_ids?, keyword?, limit?}",
            },
        },
        required=("a", "b"),
    ),
    _tool_def(
        "compare_videos",
        "两条具体视频的逐段对照（双片比较先用本工具）：返回两侧程序合并的段落块（起止、覆盖时长、"
        "镜头列表、台词/卖点/画面文字）与统计；引用镜头写成 [[report_id#镜头号]]。",
        {"report_ids": {**_STRS, "description": "要对比的两个不同 report_id"}},
        required=("report_ids",),
    ),
    _tool_def(
        "save_insight",
        "用户说「存下来」「存成洞察」时才用：把这次对话保存为洞察（标题 30 字以内），"
        "只标记不改任何拆解。",
        {"title": {**_STR, "description": "洞察的名字，30 个字以内"}},
        required=("title",),
    ),
]

TOOL_LABELS: dict[str, str] = {
    "list_videos": "列视频",
    "read_breakdown": "读拆解",
    "tag_stats": "按标签统计",
    "find_segments": "找片段",
    "compare_groups": "两组对比",
    "compare_videos": "逐片对照",
    "save_insight": "存成洞察",
}

_ARG_LABELS: dict[str, str] = {
    "keyword": "关键词",
    "report_ids": "编号",
    "limit": "条数",
    "with_shots": "逐镜头",
    "stage": "阶段",
    "segment_label": "段落",
    "function_tag": "镜头功能",
    "title": "名字",
    "a": "A 组",
    "b": "B 组",
}


def build_agent_tools(
    ctx: AgentTurnContext,
) -> tuple[list[dict[str, Any]], dict[str, ToolHandler]]:
    handlers: dict[str, ToolHandler] = {
        "list_videos": lambda args: _tool_list_videos(ctx, args),
        "read_breakdown": lambda args: _tool_read_breakdown(ctx, args),
        "tag_stats": lambda args: _tool_tag_stats(ctx, args),
        "find_segments": lambda args: _tool_find_segments(ctx, args),
        "compare_groups": lambda args: _tool_compare_groups(ctx, args),
        "compare_videos": lambda args: _tool_compare_videos(ctx, args),
        "save_insight": lambda args: _tool_save_insight(ctx, args),
    }
    return [json.loads(json.dumps(tool, ensure_ascii=False)) for tool in TOOL_DEFS], handlers


def _args_brief(name: str, arguments: str) -> str:
    try:
        args = json.loads(arguments) if arguments.strip() else {}
    except ValueError:
        return "参数不合法"
    if not isinstance(args, dict):
        return "参数不合法"
    if name == "compare_groups":
        a, b = _dict(args.get("a")), _dict(args.get("b"))
        return f"{_text(a.get('label')) or 'A 组'} vs {_text(b.get('label')) or 'B 组'}"
    parts: list[str] = []
    for key, label in _ARG_LABELS.items():
        if key not in args:
            continue
        value = args.get(key)
        if value is None or value == "" or (isinstance(value, list) and not value):
            continue
        if key == "report_ids":
            parts.append(f"{label}={len(_as_id_list(value))} 条")
        elif isinstance(value, list):
            parts.append(f"{label}={'、'.join(_text(v) for v in value)}")
        else:
            parts.append(f"{label}={value}")
    return "，".join(parts)


def tool_steps(calls: Sequence[LlmToolCall]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    for call in calls:
        known = call.name in TOOL_LABELS
        steps.append(
            {
                "name": call.name,
                "label": TOOL_LABELS.get(call.name, call.name),
                "args_brief": _args_brief(call.name, call.arguments),
                "state": "done" if known else "failed",
            }
        )
    return steps


# ---------------- 引用校验 ----------------


def _reason_of(line: str) -> str:
    text = CITE_RE.sub("", line)
    for ch in "|*#>`":
        text = text.replace(ch, " ")
    text = re.sub(r"^\s*(?:[-•]|\d+[.、)])\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()[:70]


def _shot_map(video: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    result = _dict(video.get("result"))
    out: dict[int, dict[str, Any]] = {}
    for position, shot in enumerate(_list(result.get("shots"))):
        if not isinstance(shot, dict):
            continue
        try:
            index = int(shot.get("index") or position + 1)
        except (TypeError, ValueError):
            continue
        out[index] = shot
    return out


def _cite_card(
    video: Mapping[str, Any],
    *,
    marker: str,
    from_shot: int | None,
    to_shot: int | None,
    reason: str,
) -> dict[str, Any]:
    report_id = _text(video.get("report_id"))
    title = _text(video.get("title")) or "未命名视频"
    card: dict[str, Any] = {
        "key": marker,
        "marker": marker,
        "report_id": report_id,
        "item_id": _text(video.get("item_id")),
        "title": title,
        "ownership_kind": _text(video.get("ownership_kind")),
        "from_shot": from_shot,
        "to_shot": to_shot,
        "start_sec": 0.0,
        "end_sec": round(_num(video.get("duration_sec")), 2),
        "transcript": "",
        "proven_selling_points": "",
        "on_screen_text": "",
        "reason": reason,
    }
    if from_shot is None or to_shot is None:
        return card
    shots = _shot_map(video)
    picked = [shots[i] for i in sorted(shots) if from_shot <= i <= to_shot]
    if not picked:
        return card
    card["start_sec"] = round(_num(picked[0].get("start_sec")), 2)
    card["end_sec"] = round(_num(picked[-1].get("end_sec")), 2)
    card["transcript"] = " ".join(
        _text(s.get("transcript_zh")) or _text(s.get("transcript_original")) for s in picked
    ).strip()[:160]
    proven_values = [
        _text(s.get("proven_selling_points"))
        for s in picked
        if _text(s.get("proven_selling_points"))
    ]
    card["proven_selling_points"] = "；".join(dict.fromkeys(proven_values))[:120]
    card["on_screen_text"] = " / ".join(
        str(t) for s in picked for t in _list(s.get("on_screen_text")) if _text(t)
    )[:120]
    return card


def validate_citations(
    answer: str, videos: Sequence[Mapping[str, Any]]
) -> tuple[str, list[dict[str, Any]], list[str], list[str]]:
    """校验回答里的 [[report_id#镜头]]：有效引用生成卡片，无效引用剔除并记 warning。"""
    by_id = {_text(v.get("report_id")): v for v in videos}
    shot_maps = {rid: _shot_map(video) for rid, video in by_id.items()}
    cards: list[dict[str, Any]] = []
    bad: list[str] = []
    seen_cards: set[str] = set()
    for line in answer.split("\n"):
        reason = ""
        for match in CITE_RE.finditer(line):
            marker = match.group(0)
            inner = match.group(1).strip()
            report_id, sep, shot_part = inner.partition("#")
            report_id = report_id.strip()
            raw_from: str | None = None
            raw_to: str | None = None
            valid = bool(report_id) and report_id in by_id
            if valid and sep:
                parsed = _SHOT_PART_RE.match(shot_part.strip())
                if parsed is None:
                    valid = False
                else:
                    raw_from, raw_to = parsed.group(1), parsed.group(2)
            from_shot: int | None = None
            to_shot: int | None = None
            if valid and raw_from is not None:
                from_shot = int(raw_from)
                to_shot = int(raw_to) if raw_to is not None else from_shot
                shots = shot_maps.get(report_id) or {}
                if from_shot not in shots or to_shot not in shots or from_shot > to_shot:
                    valid = False
            if not valid:
                if marker not in bad:
                    bad.append(marker)
                continue
            if not reason:
                reason = _reason_of(line)
            if marker in seen_cards:
                continue
            seen_cards.add(marker)
            cards.append(
                _cite_card(
                    by_id[report_id],
                    marker=marker,
                    from_shot=from_shot,
                    to_shot=to_shot,
                    reason=reason,
                )
            )
    if bad:
        bad_set = set(bad)
        cleaned = CITE_RE.sub(lambda m: "" if m.group(0) in bad_set else m.group(0), answer)
        cleaned = "\n".join(
            re.sub(r"[ \t]{2,}", " ", line).rstrip() for line in cleaned.split("\n")
        )
        cleaned = cleaned.strip()
    else:
        cleaned = answer.strip()
    warnings = [f"已剔除无效引用：{marker}" for marker in bad]
    return cleaned, cards, bad, warnings


# ---------------- 问答主流程 ----------------


@dataclass(slots=True)
class AgentTurnResult:
    answer: str
    cards: list[dict[str, Any]]
    bad_cites: list[str]
    warnings: list[str]
    steps: list[dict[str, Any]]
    model: str
    llm_calls: int
    usage: LlmUsage
    duration_ms: int
    saved_title: str


def build_agent_messages(
    *,
    history: Sequence[tuple[str, str]],
    question: str,
    scope: AgentScope,
    cfg: FeatureRuntime,
    today: str,
) -> list[LlmMessage]:
    scope_json = json.dumps(
        {
            "productId": scope.product_id,
            "competitorId": scope.competitor_id,
            "ownershipKind": scope.ownership_kind,
            "itemIds": scope.item_ids,
            "totalVideos": len(scope.videos),
        },
        ensure_ascii=False,
    )
    messages: list[LlmMessage] = [LlmMessage(role="system", content=cfg.system_prompt)]
    for prev_q, prev_a in history:
        prev_user = render_user_prompt(
            "insight_agent",
            cfg.user_prompt_template,
            {"today": today, "scope_json": scope_json, "question": prev_q},
        )
        messages.append(LlmMessage(role="user", content=prev_user))
        messages.append(LlmMessage(role="assistant", content=prev_a))
    current_user = render_user_prompt(
        "insight_agent",
        cfg.user_prompt_template,
        {"today": today, "scope_json": scope_json, "question": question},
    )
    messages.append(LlmMessage(role="user", content=current_user))
    return messages


def limit_error_message(exc: ToolLoopLimitError) -> str:
    if exc.reason == "max_rounds":
        return (
            f"查了 {exc.rounds} 轮还没查完，先停在这里。"
            "问得具体一点（比如限定条数、标签或视频）再试"
        )
    if exc.reason == "timeout":
        return "答了 6 分钟还没答完，先停在这里。把问题拆小一点再问"
    if exc.reason == "max_tokens":
        return "这次回答用量超过上限，先停在这里。把问题拆小一点再问"
    return str(exc)


async def run_agent_turn(
    *,
    scope: AgentScope,
    history: Sequence[tuple[str, str]],
    question: str,
    llm_settings: Mapping[str, FeatureState] | None = None,
    complete_fn: CompleteFn | None = None,
) -> AgentTurnResult:
    """跑一轮问答：调用工具回路 → 校验引用 → 返回可直接落库的结果。"""
    states = llm_settings or {}
    auto_text = ""
    if not saved_model(states, "insight_agent"):
        auto_text = select_models(require_image=False).text
    try:
        cfg = runtime_config("insight_agent", states, auto_model=auto_text)
    except ValueError as exc:
        raise ValueError(f"AI 洞察助手配置不可用：{exc}") from exc

    today = datetime.now(UTC).date().isoformat()
    ctx = AgentTurnContext(scope=scope)
    tools, handlers = build_agent_tools(ctx)
    messages = build_agent_messages(
        history=history, question=question, scope=scope, cfg=cfg, today=today
    )
    started = time.monotonic()
    agent_params: dict[str, Any] = {"temperature": cfg.temperature, "max_tokens": cfg.max_tokens}
    if not cfg.thinking:
        agent_params["enable_thinking"] = False
    request = LlmRequest(
        model=cfg.model,
        messages=tuple(messages),
        params=agent_params,
    )
    result = await run_tool_loop(
        request,
        tools=tools,
        handlers=handlers,
        max_rounds=AGENT_MAX_LLM_CALLS,
        max_total_tokens=AGENT_MAX_TOTAL_TOKENS,
        deadline=started + AGENT_TURN_TIMEOUT_SEC,
        fallback_models=(
            (*cfg.fallbacks, cfg.fallback_model)
            if cfg.fallback_model and cfg.fallback_model not in cfg.fallbacks
            else cfg.fallbacks
        ),
        complete_fn=complete_fn,
    )
    duration_ms = int((time.monotonic() - started) * 1000)
    answer, cards, bad_cites, warnings = validate_citations(result.text, scope.videos)
    return AgentTurnResult(
        answer=answer,
        cards=cards,
        bad_cites=bad_cites,
        warnings=warnings,
        steps=tool_steps(result.tool_calls),
        model=result.model or cfg.model,
        llm_calls=result.rounds,
        usage=result.usage,
        duration_ms=duration_ms,
        saved_title=ctx.saved_title,
    )


__all__ = [
    "AGENT_MAX_LLM_CALLS",
    "AGENT_MAX_TOTAL_TOKENS",
    "AGENT_QUESTION_MAX_CHARS",
    "AGENT_RUNNING_LIMIT",
    "AGENT_SAVED_TITLE_MAX",
    "AGENT_TURN_TIMEOUT_SEC",
    "CITE_RE",
    "TOOL_DEFS",
    "AgentScope",
    "AgentTurnContext",
    "AgentTurnResult",
    "build_agent_messages",
    "build_agent_tools",
    "limit_error_message",
    "load_agent_scope",
    "run_agent_turn",
    "tool_steps",
    "validate_citations",
]
