"""AI 洞察：基于已拆解报告与当前标签词表的确定性统计聚合 + 文本模型归纳（按数据指纹缓存）。

统计部分完全确定性（段落/标签/结构公式频次），名称与阶段按 tag_id 从当前词表解析
（词表删掉/改名后回退报告快照，同时词表摘要进入指纹触发缓存失效）；模型只负责归纳
常见打法与可提炼建议，且 evidence 只能引用给定视频标题，避免编造出处。
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from typing import Any

from infra.llm import LlmMessage
from modules.teardown.llm_settings import (
    INSIGHT_OUTPUT_SHAPE,
    FeatureState,
    defaults_for,
    render_user_prompt,
    runtime_config,
    saved_model,
)
from modules.teardown.pipeline import _call_json_retry, select_models

STAGES: tuple[tuple[str, str], ...] = (
    ("opening", "开头"),
    ("middle", "中段"),
    ("ending", "结尾"),
    ("unmarked", "未标阶段"),
)
_STAGE_LABEL = dict(STAGES)


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    return str(value).strip() if isinstance(value, str) else ""


def _vocab_parts(
    vocab: dict[str, Any] | None,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    data = _dict(vocab)
    return _dict(data.get("tags")), _dict(data.get("groups"))


def insight_fingerprint(
    entries: list[tuple[str, str, dict[str, Any]]],
    vocab: list[dict[str, Any]] | None = None,
    scope: dict[str, Any] | None = None,
) -> str:
    """数据指纹：参与统计的报告集合 + 当前词表摘要 + 筛选范围的 sha256。

    scope 为空（未筛选）时不写入 payload，保持全局范围的指纹与历史缓存兼容。
    """
    payload: dict[str, Any] = {
        "reports": [
            {"report_id": report_id, "updated_at": updated_at, "result": result}
            for report_id, updated_at, result in entries
        ],
        "vocab": vocab or [],
    }
    if scope:
        payload["scope"] = scope
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def aggregate_insights(
    videos: list[dict[str, Any]], vocab: dict[str, Any] | None = None
) -> dict[str, Any]:
    """确定性聚合：输入每条视频 {item_id, report_id, title, duration_sec, result}。

    vocab = {"tags": {tag_id: {"name","stage","group_id"}}, "groups": {group_id: name}}，
    按 tag_id 取当前名称/阶段；词表里查不到时回退报告快照。
    """
    vocab_tags, vocab_groups = _vocab_parts(vocab)
    stage_counts: dict[str, int] = {key: 0 for key, _ in STAGES}
    segment_counts: dict[tuple[str | None, str, str], int] = {}
    structures: dict[str, list[str]] = {}
    video_tag_groups: dict[str, dict[str, Any]] = {}
    function_tags: dict[str, dict[str, Any]] = {}
    total_shots = 0
    total_segments = 0
    out_videos: list[dict[str, Any]] = []

    def resolve_name(tag_id: str, fallback: str) -> str:
        entry = _dict(vocab_tags.get(tag_id))
        return _text(entry.get("name")) or fallback

    for video in videos:
        result = _dict(video.get("result"))
        title = _text(video.get("title")) or "未命名视频"
        try:
            duration = round(float(video.get("duration_sec") or 0.0), 2)
        except (TypeError, ValueError):
            duration = 0.0
        out_videos.append(
            {
                "item_id": _text(video.get("item_id")),
                "report_id": _text(video.get("report_id")),
                "title": title,
                "duration_sec": duration,
            }
        )

        shots = _list(result.get("shots"))
        total_shots += len(shots)
        for shot in shots:
            for raw_tag in _list(_dict(shot).get("function_tags")):
                tag = _dict(raw_tag)
                tag_id = _text(tag.get("tag_id")) or _text(tag.get("name"))
                if not tag_id:
                    continue
                name = resolve_name(tag_id, _text(tag.get("name")) or "未命名")
                entry = function_tags.setdefault(
                    tag_id, {"tag_id": tag_id, "name": name, "count": 0}
                )
                entry["count"] += 1

        segments = [
            _dict(seg) for seg in _list(result.get("structure_segments")) if isinstance(seg, dict)
        ]
        total_segments += len(segments)
        parts: list[str] = []
        for seg in segments:
            seg_tag_id = _text(seg.get("tag_id")) or None
            label = _text(seg.get("label")) or "未命名"
            stage = _text(seg.get("stage")) or "unmarked"
            if seg_tag_id and seg_tag_id in vocab_tags:
                entry = _dict(vocab_tags[seg_tag_id])
                label = _text(entry.get("name")) or label
                stage = _text(entry.get("stage")) or "unmarked"
            if stage not in stage_counts:
                stage = "unmarked"
            stage_counts[stage] += 1
            key = (seg_tag_id, label, stage)
            segment_counts[key] = segment_counts.get(key, 0) + 1
            parts.append(f"{label}（{_STAGE_LABEL[stage]}）")
        if parts:
            formula = " → ".join(parts)
            titles = structures.setdefault(formula, [])
            if title not in titles:
                titles.append(title)

        for raw_group in _list(result.get("video_tags")):
            group = _dict(raw_group)
            group_id = _text(group.get("group_id")) or "unknown"
            group_name = (
                _text(vocab_groups.get(group_id)) or _text(group.get("group_name")) or "未分组"
            )
            bucket = video_tag_groups.setdefault(
                group_id, {"group_id": group_id, "group_name": group_name, "tags": {}}
            )
            for raw_tag in _list(group.get("tags")):
                tag = _dict(raw_tag)
                tag_id = _text(tag.get("tag_id")) or _text(tag.get("name"))
                if not tag_id:
                    continue
                name = resolve_name(tag_id, _text(tag.get("name")) or "未命名")
                entry = bucket["tags"].setdefault(
                    tag_id, {"tag_id": tag_id, "name": name, "count": 0}
                )
                entry["count"] += 1

    segments_out = [
        {"tag_id": key[0], "label": key[1], "stage": key[2], "count": count}
        for key, count in sorted(
            segment_counts.items(), key=lambda kv: (-kv[1], kv[0][1], kv[0][2])
        )
    ]
    video_tags_out = []
    for bucket in sorted(
        video_tag_groups.values(),
        key=lambda g: (-sum(t["count"] for t in g["tags"].values()), g["group_name"]),
    ):
        tags = sorted(bucket["tags"].values(), key=lambda t: (-t["count"], t["name"]))
        if not tags:
            continue
        video_tags_out.append(
            {
                "group_id": bucket["group_id"],
                "group_name": bucket["group_name"],
                "tags": [
                    {"tag_id": t["tag_id"], "name": t["name"], "count": t["count"]} for t in tags
                ],
            }
        )
    function_tags_out = sorted(function_tags.values(), key=lambda t: (-t["count"], t["name"]))
    structures_out = [
        {"formula": formula, "count": len(titles), "titles": titles[:12]}
        for formula, titles in sorted(structures.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    return {
        "total_videos": len(videos),
        "total_shots": total_shots,
        "total_segments": total_segments,
        "stage_counts": [
            {"stage": key, "label": label, "count": stage_counts[key]} for key, label in STAGES
        ],
        "segments": segments_out,
        "video_tags": video_tags_out,
        "function_tags": function_tags_out,
        "structures": structures_out,
        "videos": out_videos,
    }


def _video_digest(video: dict[str, Any], vocab: dict[str, Any] | None = None) -> dict[str, Any]:
    vocab_tags, _vocab_groups = _vocab_parts(vocab)
    result = _dict(video.get("result"))
    fields: list[dict[str, str]] = []
    for raw_field in _list(result.get("video_fields")):
        field = _dict(raw_field)
        value = field.get("value")
        if isinstance(value, list):
            value = "、".join(str(x) for x in value if _text(x))
        text = _text(value)
        if not text:
            continue
        fields.append({"label": _text(field.get("label")), "value": text[:140]})
    segments: list[dict[str, str]] = []
    for raw_seg in _list(result.get("structure_segments")):
        if not isinstance(raw_seg, dict):
            continue
        tag_id = _text(raw_seg.get("tag_id"))
        label = _text(raw_seg.get("label")) or "未命名"
        stage = _text(raw_seg.get("stage")) or "unmarked"
        entry = _dict(vocab_tags.get(tag_id)) if tag_id else {}
        if entry:
            label = _text(entry.get("name")) or label
            stage = _text(entry.get("stage")) or "unmarked"
        segments.append({"label": label, "stage": stage})
    tags: list[str] = []
    for group in _list(result.get("video_tags")):
        if not isinstance(group, dict):
            continue
        for tag in _list(group.get("tags")):
            if not isinstance(tag, dict):
                continue
            tag_id = _text(tag.get("tag_id"))
            name = _text(tag.get("name"))
            entry = _dict(vocab_tags.get(tag_id)) if tag_id else {}
            if entry:
                name = _text(entry.get("name")) or name
            if name:
                tags.append(name)
    lines = [
        _text(shot.get("transcript_zh") or shot.get("transcript_original"))[:60]
        for shot in _list(result.get("shots"))
        if isinstance(shot, dict)
    ]
    return {
        "title": _text(video.get("title")) or "未命名视频",
        "durationSec": video.get("duration_sec") or 0.0,
        "segments": segments[:16],
        "tags": tags,
        "fields": fields[:8],
        "transcript": [line for line in lines if line][:10],
    }


def _model_stats(stats: dict[str, Any]) -> dict[str, Any]:
    return {
        "totalVideos": stats["total_videos"],
        "totalShots": stats["total_shots"],
        "totalSegments": stats["total_segments"],
        "stageCounts": [{"label": s["label"], "count": s["count"]} for s in stats["stage_counts"]],
        "topSegments": [
            {"label": s["label"], "stage": s["stage"], "count": s["count"]}
            for s in stats["segments"][:12]
        ],
        "videoTags": [
            {
                "group": g["group_name"],
                "tags": [f"{t['name']}×{t['count']}" for t in g["tags"][:8]],
            }
            for g in stats["video_tags"]
        ],
        "topFunctionTags": [f"{t['name']}×{t['count']}" for t in stats["function_tags"][:12]],
        "topStructures": [
            {"formula": s["formula"], "count": s["count"]} for s in stats["structures"][:6]
        ],
    }


def build_insight_messages(
    stats: dict[str, Any],
    videos: list[dict[str, Any]],
    vocab: dict[str, Any] | None = None,
    *,
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    video_digests = [_video_digest(v, vocab) for v in videos]
    payload = {
        "stats": _model_stats(stats),
        "videos": video_digests,
    }
    titles = [v["title"] for v in video_digests]
    defaults = defaults_for("insight")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    user = render_user_prompt(
        "insight",
        template,
        {
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "titles_json": json.dumps(titles, ensure_ascii=False),
            "output_shape": INSIGHT_OUTPUT_SHAPE,
        },
    )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user),
    ]


def normalize_insight(parsed: dict[str, Any], *, valid_titles: list[str]) -> dict[str, Any]:
    allowed = {t for t in valid_titles if t}
    summary = _text(parsed.get("summary"))
    if not summary:
        raise ValueError("模型未返回洞察总结")
    patterns: list[dict[str, Any]] = []
    raw_patterns = parsed.get("patterns")
    if isinstance(raw_patterns, list):
        for raw in raw_patterns[:8]:
            if not isinstance(raw, dict):
                continue
            title = _text(raw.get("title"))
            detail = _text(raw.get("detail"))
            if not title and not detail:
                continue
            evidence_raw = raw.get("evidence")
            if isinstance(evidence_raw, str):
                evidence_raw = [evidence_raw]
            evidence: list[str] = []
            for name in _list(evidence_raw):
                text = _text(name)
                if text in allowed and text not in evidence:
                    evidence.append(text)
            patterns.append(
                {
                    "title": (title or "常见打法")[:60],
                    "detail": detail[:500],
                    "evidence": evidence[:6],
                }
            )
    raw_learnings = parsed.get("learnings")
    learnings = [_text(item)[:200] for item in _list(raw_learnings) if _text(item)][:8]
    if not patterns and not learnings:
        raise ValueError("模型未返回有效的打法或建议")
    return {"summary": summary[:800], "patterns": patterns, "learnings": learnings}


async def generate_insight(
    stats: dict[str, Any],
    videos: list[dict[str, Any]],
    *,
    valid_titles: list[str],
    vocab: dict[str, Any] | None = None,
    llm_settings: Mapping[str, FeatureState] | None = None,
) -> tuple[dict[str, Any], str]:
    states = llm_settings or {}
    auto_text = ""
    if not saved_model(states, "insight"):
        auto_text = select_models(require_image=False).text
    cfg = runtime_config("insight", states, auto_model=auto_text)
    messages = build_insight_messages(
        stats,
        videos,
        vocab,
        system_prompt=cfg.system_prompt,
        user_prompt_template=cfg.user_prompt_template,
    )
    parsed, _tokens = await _call_json_retry(
        cfg.model,
        messages,
        max_tokens=cfg.max_tokens,
        deadline=time.monotonic() + 300,
        temperature=cfg.temperature,
        thinking=cfg.thinking,
        fallback_models=cfg.fallbacks,
        backup_model=cfg.fallback_model,
    )
    return normalize_insight(parsed, valid_titles=valid_titles), cfg.model
