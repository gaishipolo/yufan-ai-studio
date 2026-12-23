"""从拆解报告生成混剪框架草稿（只读：不落库、不改报告）。

草稿只带确定信息：段落顺序、建议时长（段落时长）、来源说明（段落名/阶段/功能标签/
画面要求文本）、来源报告元数据；混剪类别与标签留空，由用户在保存前选择，不猜两套词表。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_FIELD_ORDER = (
    "visual",
    "shot_size",
    "camera_move",
    "action",
    "scene",
    "character",
    "props",
)
_FIELD_LABELS = {
    "visual": "画面",
    "shot_size": "景别",
    "camera_move": "运镜",
    "action": "动作",
    "scene": "场景",
    "character": "人物",
    "props": "道具",
}
_STAGE_KEYS = {"opening", "middle", "ending", "unmarked"}
_VISUAL_LIMIT = 500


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


def _visual_requirement(shots: Sequence[Mapping[str, Any]]) -> str:
    """汇总段落内前几个镜头的画面字段为一段说明文本（只说明，不做自动核验）。"""
    values: dict[str, list[str]] = {}
    order: list[str] = []
    for shot in shots[:6]:
        fields = shot.get("fields")
        if not isinstance(fields, Mapping):
            continue
        for raw_key, raw in fields.items():
            key = str(raw_key).strip()
            if not key:
                continue
            value = _text(raw)
            if not value:
                continue
            if key not in values:
                values[key] = []
                order.append(key)
            if value not in values[key] and len(values[key]) < 2:
                values[key].append(value)
    parts: list[str] = []
    for key in list(_FIELD_ORDER) + [k for k in order if k not in _FIELD_ORDER]:
        vals = values.get(key) or []
        if not vals:
            continue
        label = _FIELD_LABELS.get(key, key)
        parts.append(f"{label}：{' / '.join(vals)}")
        if len(parts) >= 6:
            break
    return "；".join(parts)[:_VISUAL_LIMIT]


def _function_tags(shots: Sequence[Mapping[str, Any]]) -> list[str]:
    tags: list[str] = []
    for shot in shots:
        for raw in shot.get("function_tags") or []:
            if not isinstance(raw, Mapping):
                continue
            name = _text(raw.get("name"))
            if name and name not in tags:
                tags.append(name)
    return tags[:8]


def _draft_segment(
    *,
    index: int,
    label: str,
    stage: str,
    shots: Sequence[Mapping[str, Any]],
    start: float,
    end: float,
) -> dict[str, Any]:
    safe_start = max(0.0, start)
    safe_end = max(safe_start, end)
    duration = round(safe_end - safe_start, 2)
    shot_from: int | None = None
    shot_to: int | None = None
    if shots:
        shot_from = int(_num(shots[0].get("index")))
        shot_to = int(_num(shots[-1].get("index")))
    safe_stage = stage if stage in _STAGE_KEYS else "unmarked"
    return {
        "key": f"s_{index}",
        "category_id": "",
        "tag_ids": [],
        "clip_duration_sec": duration if duration > 0 else None,
        "visual_requirement": _visual_requirement(shots),
        "source_label": label,
        "source_stage": safe_stage,
        "source_function_tags": _function_tags(shots),
        "start_sec": round(safe_start, 2),
        "end_sec": round(safe_end, 2),
        "shot_from": shot_from,
        "shot_to": shot_to,
    }


def build_mixcut_draft(
    result: Mapping[str, Any], *, report_id: str, item_id: str, title: str
) -> dict[str, Any]:
    """按结构段落顺序生成框架草稿；无结构段落时按镜头 segment_index 兜底分组。"""
    raw_shots = [s for s in (result.get("shots") or []) if isinstance(s, dict)]
    shots = sorted(raw_shots, key=lambda s: (_num(s.get("start_sec")), _num(s.get("index"))))
    raw_segments = [
        s for s in (result.get("structure_segments") or []) if isinstance(s, dict)
    ]
    segments: list[dict[str, Any]] = []
    if raw_segments:
        ordered = sorted(
            raw_segments, key=lambda s: (_num(s.get("start_sec")), _num(s.get("index")))
        )
        for position, seg in enumerate(ordered, start=1):
            try:
                seg_index = int(seg.get("index", position - 1))
            except (TypeError, ValueError):
                seg_index = position - 1
            seg_shots = [
                s for s in shots if int(_num(s.get("segment_index", 0))) == seg_index
            ]
            start = _num(seg.get("start_sec"))
            end = _num(seg.get("end_sec"))
            if end <= start and seg_shots:
                start = _num(seg_shots[0].get("start_sec"))
                end = _num(seg_shots[-1].get("end_sec"))
            if end <= start:
                continue
            segments.append(
                _draft_segment(
                    index=position,
                    label=_text(seg.get("label")) or "未命名段落",
                    stage=_text(seg.get("stage")),
                    shots=seg_shots,
                    start=start,
                    end=end,
                )
            )
    else:
        groups: dict[int, list[dict[str, Any]]] = {}
        for shot in shots:
            groups.setdefault(int(_num(shot.get("segment_index", 0))), []).append(shot)
        for position, seg_index in enumerate(sorted(groups), start=1):
            seg_shots = groups[seg_index]
            start = _num(seg_shots[0].get("start_sec"))
            end = _num(seg_shots[-1].get("end_sec"))
            if end <= start:
                continue
            segments.append(
                _draft_segment(
                    index=position,
                    label=f"段落 {position}",
                    stage="unmarked",
                    shots=seg_shots,
                    start=start,
                    end=end,
                )
            )
    if not segments:
        raise ValueError("该报告没有可用于生成框架的镜头或结构段落")

    clean_title = _text(title) or "未命名视频"
    raw_video = result.get("video")
    video: Mapping[str, Any] = raw_video if isinstance(raw_video, Mapping) else {}
    total_duration = max(
        [
            _num(video.get("duration")),
            *(_num(s.get("end_sec")) for s in shots),
            *(
                _num(seg.get("end_sec"))
                for seg in raw_segments
            ),
            0.0,
        ]
    )
    return {
        "name": f"{clean_title} · 混剪框架草稿"[:80],
        "source_report_id": report_id,
        "source_item_id": item_id,
        "source_title": clean_title[:120],
        "source_duration_sec": round(total_duration, 2),
        "segments": segments,
        "limits": {"asset_max_uses_per_order": 0, "cut_max_duration_sec": None},
    }


__all__ = ["build_mixcut_draft"]
