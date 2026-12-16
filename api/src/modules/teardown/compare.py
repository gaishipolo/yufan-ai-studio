"""拆片对比：把两份拆解报告压成阶段摘要，调用文本模型生成差异、可借鉴点与建议。

报告的阶段摘要（aSummary / bSummary）由服务端按结构段落与台词确定性生成，
模型只负责差异分析、总结与借鉴建议，避免摘要字段被模型改写得不稳定。
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any

from infra.llm import LlmMessage
from modules.teardown.llm_settings import (
    FeatureState,
    defaults_for,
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


def _strings(value: Any, *, limit: int = 8) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()][:limit]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def summarize_stage(result: dict[str, Any], stage: str) -> str:
    segments = result.get("structure_segments") or []
    segs = [s for s in segments if (s.get("stage") or "unmarked") == stage]
    shots = result.get("shots") or []
    seg_idx = {s.get("index") for s in segs}
    matched = [sh for sh in shots if sh.get("segment_index") in seg_idx]
    names = (
        "、".join(
            (s.get("label") or "未命名")
            + f"({float(s.get('start_sec', 0)):.1f}-{float(s.get('end_sec', 0)):.1f}s)"
            for s in segs
        )
        or "无"
    )
    lines = " / ".join(
        text
        for sh in matched[:2]
        if (text := (sh.get("transcript_zh") or sh.get("transcript_original") or "").strip())
    )
    return names + ("：" + lines if lines else "")


def _brief_report(title: str, result: dict[str, Any]) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    for field in result.get("video_fields") or []:
        value = field.get("value")
        if isinstance(value, list):
            value = "、".join(str(x) for x in value)
        fields.append({"label": field.get("label"), "value": value})
    tags = [
        t.get("name")
        for group in result.get("video_tags") or []
        for t in group.get("tags") or []
        if t.get("name")
    ]
    segments = [
        {
            "label": seg.get("label") or "未命名",
            "stage": seg.get("stage") or "unmarked",
            "start": seg.get("start_sec"),
            "end": seg.get("end_sec"),
        }
        for seg in result.get("structure_segments") or []
    ]
    shots = [
        {
            "index": sh.get("index"),
            "start": sh.get("start_sec"),
            "end": sh.get("end_sec"),
            "transcript": (sh.get("transcript_zh") or sh.get("transcript_original") or "")[:120],
            "proof": (sh.get("proven_selling_points") or "")[:120],
            "tags": [t.get("name") for t in sh.get("function_tags") or []],
        }
        for sh in (result.get("shots") or [])[:20]
    ]
    return {
        "title": title,
        "segments": segments,
        "videoFields": fields,
        "videoTags": tags,
        "shots": shots,
    }


def build_compare_messages(
    *,
    left_title: str,
    left_result: dict[str, Any],
    right_title: str,
    right_result: dict[str, Any],
    stage_summaries: dict[str, dict[str, str]],
    system_prompt: str = "",
) -> list[LlmMessage]:
    payload = {
        "A": _brief_report(left_title, left_result),
        "B": _brief_report(right_title, right_result),
        "stageSummaries": stage_summaries,
    }
    system = system_prompt or defaults_for("compare").system_prompt
    user = (
        "下面是两条视频的拆解报告摘要（JSON）以及按阶段（opening 开头 / middle 中段 / "
        "ending 结尾 / unmarked 未标阶段）整理好的阶段摘要：\n"
        + json.dumps(payload, ensure_ascii=False)
        + "\n\n请输出 JSON 对象，包含：\n"
        "1. summary：总体对比总结（150 字以内，说明两条在结构链路、钩子、"
        "卖点举证与引导上的核心异同）\n"
        "2. stageDiffs：数组，4 项，分别对应 opening / middle / ending / unmarked，每项 "
        '{"stage":"opening","diff":"该阶段两条的具体差异"}；没有该阶段就说明哪边缺失\n'
        "3. learnings：2-4 条可复用的共性打法\n"
        "4. suggestions：2-4 条可执行的借鉴建议（说明 A 可借鉴 B 什么、B 可借鉴 A 什么）\n"
        '输出形状：{"summary":"...","stageDiffs":[{"stage":"opening","diff":"..."}],'
        '"learnings":["..."],"suggestions":["..."]}'
    )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user),
    ]


def normalize_conclusion(
    parsed: dict[str, Any], stage_summaries: dict[str, dict[str, str]]
) -> dict[str, Any]:
    diff_map: dict[str, str] = {}
    raw_diffs = parsed.get("stageDiffs")
    if isinstance(raw_diffs, list):
        for item in raw_diffs:
            if not isinstance(item, dict):
                continue
            stage = str(item.get("stage") or "").strip()
            diff = str(item.get("diff") or "").strip()
            if stage in _VALID_STAGES and diff:
                diff_map[stage] = diff
    stage_diffs = [
        {
            "stage": key,
            "stage_label": label,
            "a_summary": stage_summaries.get(key, {}).get("a_summary", ""),
            "b_summary": stage_summaries.get(key, {}).get("b_summary", ""),
            "diff": diff_map.get(key) or "请结合两侧该阶段的段落与台词对照差异。",
        }
        for key, label in _STAGES
    ]
    summary = (
        str(parsed.get("summary") or "").strip() or "两条视频在结构与表达上的差异见各阶段对照。"
    )
    learnings = _strings(parsed.get("learnings")) or ["保留对方更抓人的开头钩子与卖点举证顺序。"]
    suggestions = _strings(parsed.get("suggestions")) or [
        "可把对方转化更强的阶段技法迁移到自己的脚本里。"
    ]
    return {
        "summary": summary,
        "stage_diffs": stage_diffs,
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
    stage_summaries = {
        key: {
            "a_summary": summarize_stage(left_result, key),
            "b_summary": summarize_stage(right_result, key),
        }
        for key, _ in _STAGES
    }
    messages = build_compare_messages(
        left_title=left_title,
        left_result=left_result,
        right_title=right_title,
        right_result=right_result,
        stage_summaries=stage_summaries,
        system_prompt=cfg.system_prompt,
    )
    parsed, _tokens = await _call_json_retry(
        cfg.model,
        messages,
        max_tokens=cfg.max_tokens,
        deadline=time.monotonic() + 600,
        temperature=cfg.temperature,
    )
    return normalize_conclusion(parsed, stage_summaries), cfg.model
