"""拆片对比：把两份拆解报告按段落块对齐，程序计算时长/覆盖，文本模型生成差异与建议。

段落块与统计（blocks/stats）完全由服务端确定性计算；模型只负责基于这些块写差异、
可借鉴点与建议，输出只能引用给定的块 id（a-1 / b-1），不编造块或内容。
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Mapping
from typing import Any

from infra.llm import LlmMessage
from modules.teardown.llm_settings import (
    COMPARE_OUTPUT_SHAPE,
    FeatureState,
    defaults_for,
    render_user_prompt,
    runtime_config,
    saved_model,
)
from modules.teardown.pipeline import _call_json_retry, select_models

_STAGES: tuple[tuple[str, str], ...] = (
    ("opening", "开头"),
    ("middle", "中段"),
    ("ending", "结尾"),
    ("unmarked", "未标阶段"),
)
_VALID_STAGES = {key for key, _ in _STAGES}
_TEXT_LIMIT = 240


def _strings(value: Any, *, limit: int = 8) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()][:limit]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _num(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def result_fingerprint(result: Mapping[str, Any]) -> str:
    """报告生效结果的规范化摘要（快照 hash）；人工修订或改标签后值会变。"""
    raw = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _merged_duration(intervals: list[tuple[float, float]]) -> float:
    if not intervals:
        return 0.0
    ordered = sorted((max(0.0, a), b) for a, b in intervals if b > a)
    total = 0.0
    cur_start: float | None = None
    cur_end = 0.0
    for start, end in ordered:
        if cur_start is None:
            cur_start, cur_end = start, end
            continue
        if start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            total += cur_end - cur_start
            cur_start, cur_end = start, end
    if cur_start is not None:
        total += cur_end - cur_start
    return total


def build_blocks(
    result: Mapping[str, Any], prefix: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """把一侧报告的镜头按「相邻 + 同结构段落 + 同功能标签集合」合并成段落块，并算统计。"""
    segments: dict[int, dict[str, Any]] = {}
    for seg in result.get("structure_segments") or []:
        if isinstance(seg, dict) and seg.get("index") is not None:
            try:
                segments[int(seg["index"])] = seg
            except (TypeError, ValueError):
                continue
    shots = [s for s in (result.get("shots") or []) if isinstance(s, dict)]
    shots_sorted = sorted(
        shots, key=lambda s: (_num(s.get("start_sec")), int(_num(s.get("index"))))
    )
    raw_blocks: list[dict[str, Any]] = []
    for shot in shots_sorted:
        start = _num(shot.get("start_sec"))
        end = _num(shot.get("end_sec"))
        if end <= start:
            continue
        try:
            seg_index = int(shot.get("segment_index", 0))
        except (TypeError, ValueError):
            seg_index = 0
        seg = segments.get(seg_index) or {}
        stage_raw = seg.get("stage")
        stage = str(stage_raw) if stage_raw in _VALID_STAGES else "unmarked"
        tag_names: list[str] = []
        tag_ids: list[str] = []
        for tag in shot.get("function_tags") or []:
            if not isinstance(tag, dict):
                continue
            name = str(tag.get("name") or "").strip()
            tid = str(tag.get("tag_id") or name).strip()
            if name and name not in tag_names:
                tag_names.append(name)
            if tid and tid not in tag_ids:
                tag_ids.append(tid)
        tag_key = tuple(sorted(tag_ids))
        shot_entry = {
            "index": int(_num(shot.get("index"))),
            "start_sec": round(start, 2),
            "end_sec": round(end, 2),
            "transcript": str(
                shot.get("transcript_zh") or shot.get("transcript_original") or ""
            )[:_TEXT_LIMIT],
            "proven_selling_points": str(shot.get("proven_selling_points") or "")[
                :_TEXT_LIMIT
            ],
            "function_tags": tag_names,
            "on_screen_text": [
                str(t) for t in (shot.get("on_screen_text") or []) if str(t).strip()
            ][:8],
        }
        prev = raw_blocks[-1] if raw_blocks else None
        if (
            prev is not None
            and prev["_segment_index"] == seg_index
            and prev["_tag_key"] == tag_key
            and abs(prev["_end_raw"] - start) <= 0.05
        ):
            prev["shots"].append(shot_entry)
            prev["_intervals"].append((start, end))
            prev["_end_raw"] = max(prev["_end_raw"], end)
            prev["end_sec"] = round(prev["_end_raw"], 2)
            for name in tag_names:
                if name not in prev["function_tags"]:
                    prev["function_tags"].append(name)
        else:
            raw_blocks.append(
                {
                    "segment_index": seg_index,
                    "label": str(seg.get("label") or "").strip() or "未命名",
                    "stage": stage,
                    "function_tags": list(tag_names),
                    "start_sec": round(start, 2),
                    "end_sec": round(end, 2),
                    "shots": [shot_entry],
                    "_segment_index": seg_index,
                    "_tag_key": tag_key,
                    "_intervals": [(start, end)],
                    "_end_raw": end,
                }
            )

    video_raw = result.get("video")
    video: Mapping[str, Any] = video_raw if isinstance(video_raw, dict) else {}
    total_duration = max(
        [_num(video.get("duration"))]
        + [_num(s.get("end_sec")) for s in shots]
        + [_num(seg.get("end_sec")) for seg in segments.values()]
        + [0.0]
    )
    stage_durations: dict[str, float] = {key: 0.0 for key, _ in _STAGES}
    stage_blocks: dict[str, int] = {key: 0 for key, _ in _STAGES}
    blocks: list[dict[str, Any]] = []
    covered_total = 0.0
    for index, item in enumerate(raw_blocks, start=1):
        merged = _merged_duration(item["_intervals"])
        covered_total += merged
        stage = str(item["stage"])
        stage_durations[stage] += merged
        stage_blocks[stage] += 1
        blocks.append(
            {
                "id": f"{prefix}-{index}",
                "segment_index": item["segment_index"],
                "label": item["label"],
                "stage": stage,
                "function_tags": item["function_tags"],
                "start_sec": item["start_sec"],
                "end_sec": item["end_sec"],
                "duration_sec": round(max(0.0, item["end_sec"] - item["start_sec"]), 2),
                "covered_sec": round(merged, 2),
                "shots": item["shots"],
            }
        )
    stats = {
        "total_duration_sec": round(total_duration, 2),
        "shot_count": len(shots),
        "block_count": len(blocks),
        "covered_sec": round(covered_total, 2),
        "coverage_ratio": (
            round(min(1.0, covered_total / total_duration), 4) if total_duration > 0 else 0.0
        ),
        "avg_block_duration_sec": (
            round(sum(b["duration_sec"] for b in blocks) / len(blocks), 2) if blocks else 0.0
        ),
        "stage_stats": [
            {
                "stage": key,
                "label": label,
                "duration_sec": round(stage_durations[key], 2),
                "ratio": (
                    round(stage_durations[key] / total_duration, 4)
                    if total_duration > 0
                    else 0.0
                ),
                "block_count": stage_blocks[key],
            }
            for key, label in _STAGES
        ],
    }
    return blocks, stats


def _brief_report(title: str, result: Mapping[str, Any]) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    for field in result.get("video_fields") or []:
        if not isinstance(field, dict):
            continue
        value = field.get("value")
        if isinstance(value, list):
            value = "、".join(str(x) for x in value)
        fields.append({"label": field.get("label"), "value": value})
    tags = [
        t.get("name")
        for group in result.get("video_tags") or []
        if isinstance(group, dict)
        for t in group.get("tags") or []
        if isinstance(t, dict) and t.get("name")
    ]
    return {"title": title, "videoFields": fields, "videoTags": tags}


def build_compare_messages(
    *,
    left_title: str,
    left_result: Mapping[str, Any],
    right_title: str,
    right_result: Mapping[str, Any],
    blocks_a: list[dict[str, Any]],
    stats_a: dict[str, Any],
    blocks_b: list[dict[str, Any]],
    stats_b: dict[str, Any],
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    payload = {
        "A": {**_brief_report(left_title, left_result), "blocks": blocks_a, "stats": stats_a},
        "B": {
            **_brief_report(right_title, right_result),
            "blocks": blocks_b,
            "stats": stats_b,
        },
    }
    defaults = defaults_for("compare")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    user = render_user_prompt(
        "compare",
        template,
        {
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "output_shape": COMPARE_OUTPUT_SHAPE,
        },
    )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user),
    ]


def normalize_conclusion(
    parsed: dict[str, Any],
    *,
    blocks_a: list[dict[str, Any]],
    blocks_b: list[dict[str, Any]],
    stats_a: dict[str, Any],
    stats_b: dict[str, Any],
) -> dict[str, Any]:
    valid_a = {str(b.get("id")) for b in blocks_a if b.get("id")}
    valid_b = {str(b.get("id")) for b in blocks_b if b.get("id")}
    differences: list[dict[str, Any]] = []
    raw_diffs = parsed.get("differences")
    if isinstance(raw_diffs, list):
        for item in raw_diffs:
            if not isinstance(item, dict):
                continue
            diff = str(item.get("diff") or "").strip()[:600]
            if not diff:
                continue
            a_id = str(item.get("aBlockId") or "").strip() or None
            b_id = str(item.get("bBlockId") or "").strip() or None
            a_id = a_id if a_id in valid_a else None
            b_id = b_id if b_id in valid_b else None
            if a_id is None and b_id is None:
                continue
            differences.append({"a_block_id": a_id, "b_block_id": b_id, "diff": diff})
    summary = (
        str(parsed.get("summary") or "").strip() or "两条视频在结构与表达上的差异见各段落块对照。"
    )
    learnings = _strings(parsed.get("learnings")) or ["保留对方更抓人的开头钩子与卖点举证顺序。"]
    suggestions = _strings(parsed.get("suggestions")) or [
        "可把对方转化更强的段落打法迁移到自己的脚本里。"
    ]
    return {
        "summary": summary,
        "blocks_a": blocks_a,
        "blocks_b": blocks_b,
        "stats_a": stats_a,
        "stats_b": stats_b,
        "differences": differences,
        "learnings": learnings,
        "suggestions": suggestions,
    }


async def generate_conclusion(
    *,
    left_title: str,
    left_result: dict[str, Any],
    right_title: str,
    right_result: dict[str, Any],
    llm_settings: Mapping[str, FeatureState] | None = None,
) -> tuple[dict[str, Any], str]:
    states = llm_settings or {}
    auto_text = ""
    if not saved_model(states, "compare"):
        auto_text = select_models(require_image=False).text
    try:
        cfg = runtime_config("compare", states, auto_model=auto_text)
    except ValueError as exc:
        raise ValueError(f"拆片对比配置不可用：{exc}") from exc
    blocks_a, stats_a = build_blocks(left_result, "a")
    blocks_b, stats_b = build_blocks(right_result, "b")
    messages = build_compare_messages(
        left_title=left_title,
        left_result=left_result,
        right_title=right_title,
        right_result=right_result,
        blocks_a=blocks_a,
        stats_a=stats_a,
        blocks_b=blocks_b,
        stats_b=stats_b,
        system_prompt=cfg.system_prompt,
        user_prompt_template=cfg.user_prompt_template,
    )
    parsed, _tokens = await _call_json_retry(
        cfg.model,
        messages,
        max_tokens=cfg.max_tokens,
        deadline=time.monotonic() + 600,
        temperature=cfg.temperature,
        thinking=cfg.thinking,
        fallback_models=cfg.fallbacks,
        backup_model=cfg.fallback_model,
    )
    conclusion = normalize_conclusion(
        parsed, blocks_a=blocks_a, blocks_b=blocks_b, stats_a=stats_a, stats_b=stats_b
    )
    return conclusion, cfg.model
