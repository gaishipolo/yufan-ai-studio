"""同款脚本生成：基于参考视频的拆解报告 + 用户填写的 brief，调用文本模型产出可编辑脚本。"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from typing import Any

from infra.llm import LlmMessage
from modules.teardown.pipeline import _call_json_retry, select_models

_POINT_SPLIT = re.compile(r"[，,、;；\n]")


def split_points(text: str) -> list[str]:
    return [p.strip() for p in _POINT_SPLIT.split(text or "") if p.strip()]


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "、".join(str(v).strip() for v in value if str(v).strip())
    return ""


def _reference_digest(result: dict[str, Any]) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    for field in result.get("video_fields") or []:
        value = field.get("value")
        if isinstance(value, list):
            value = "、".join(str(x) for x in value)
        fields.append({"key": field.get("key"), "label": field.get("label"), "value": value})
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
            "transcript": (sh.get("transcript_zh") or sh.get("transcript_original") or "")[:80],
            "visual": (sh.get("fields") or {}).get("visual", "")[:80],
        }
        for sh in (result.get("shots") or [])[:16]
    ]
    return {"segments": segments, "videoFields": fields, "videoTags": tags, "shots": shots}


def build_script_messages(
    *,
    item_title: str,
    result: dict[str, Any],
    product_name: str,
    points: list[str],
    audience: str,
    extra: str,
    duration_sec: float,
    insight_notes: Sequence[str] = (),
) -> list[LlmMessage]:
    payload = {
        "referenceTitle": item_title,
        "reference": _reference_digest(result),
        "brief": {
            "productName": product_name,
            "sellingPoints": points,
            "audience": audience,
            "extra": extra,
            "durationSec": duration_sec,
            "insightNotes": list(insight_notes),
        },
    }
    system = (
        "你是短视频脚本策划。根据参考视频的拆解报告，为用户的产品写一条同款结构的新视频脚本；"
        "不要编造未提供的价格、销量或功效数据。只输出 JSON。"
    )
    user = (
        "参考拆解报告与用户需求（JSON）：\n"
        + json.dumps(payload, ensure_ascii=False)
        + "\n\n请输出 JSON 对象：\n"
        '{"title":"脚本标题","summary":"一句话说明如何借鉴参考结构","shots":['
        '{"index":1,"durationSec":4.0,"voiceover":"口播文案","visualPrompt":"画面/镜头提示"}]}\n'
        f"要求：3-8 个分镜，所有分镜 durationSec 之和约等于 {duration_sec:.0f} 秒；"
        "每镜口播与画面都要具体可执行；开头 3-5 秒要有留人钩子；"
        "参考视频的结构与节奏，但卖点、人群、画面要换成用户 brief 里的内容。"
        "brief.insightNotes 是 AI 洞察筛出的可借鉴打法与建议，请尽量落实到分镜；"
        "产品、卖点与人群仍以 brief 其余字段为准。"
    )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user),
    ]


def normalize_script(
    parsed: dict[str, Any], *, fallback_title: str, duration_sec: float
) -> dict[str, Any]:
    title = str(parsed.get("title") or "").strip() or fallback_title
    summary = str(parsed.get("summary") or "").strip()
    raw_shots = parsed.get("shots")
    shots: list[dict[str, Any]] = []
    if isinstance(raw_shots, list):
        for item in raw_shots[:12]:
            if not isinstance(item, dict):
                continue
            raw_dur = item.get("durationSec", item.get("duration_sec", 0))
            try:
                dur = float(raw_dur)
            except (TypeError, ValueError):
                dur = 0.0
            voiceover = _as_text(item.get("voiceover") or item.get("voiceOver") or item.get("台词"))
            visual = _as_text(
                item.get("visualPrompt")
                or item.get("visual_prompt")
                or item.get("visual")
                or item.get("画面")
            )
            if not voiceover and not visual:
                continue
            shots.append(
                {
                    "index": len(shots) + 1,
                    "duration_sec": dur if dur > 0 else 3.0,
                    "voiceover": voiceover,
                    "visual_prompt": visual,
                }
            )
    if not shots:
        raise ValueError("模型未生成有效分镜")
    total = sum(s["duration_sec"] for s in shots)
    if total > 0 and duration_sec > 0:
        scaled = [max(0.5, round(s["duration_sec"] * duration_sec / total, 1)) for s in shots]
        diff = round(duration_sec - sum(scaled), 1)
        scaled[-1] = max(0.5, round(scaled[-1] + diff, 1))
        for shot, value in zip(shots, scaled, strict=True):
            shot["duration_sec"] = value
    return {"title": title[:80], "summary": summary, "shots": shots}


async def generate_script(
    *,
    item_title: str,
    result: dict[str, Any],
    product_name: str,
    points: list[str],
    audience: str,
    extra: str,
    duration_sec: float,
    insight_notes: Sequence[str] = (),
) -> tuple[dict[str, Any], str]:
    selection = select_models(require_image=False)
    messages = build_script_messages(
        item_title=item_title,
        result=result,
        product_name=product_name,
        points=points,
        audience=audience,
        extra=extra,
        duration_sec=duration_sec,
        insight_notes=insight_notes,
    )
    parsed, _tokens = await _call_json_retry(
        selection.text,
        messages,
        max_tokens=6000,
        deadline=time.monotonic() + 300,
    )
    fallback_title = product_name + " · " + (points[0] if points else "同款脚本")
    body = normalize_script(parsed, fallback_title=fallback_title, duration_sec=duration_sec)
    return body, selection.text
