"""同款脚本生成：基于参考视频的拆解报告 + 用户填写的 brief，调用文本模型产出可编辑脚本。

分两段调用：先产出稳定的脚本分镜 JSON，再产出分段格式的详细视频生成提示词与参考图槽位清单
（按产品品类自适应）；两段结果在接口内合并为一次返回，详细提示词失败时保留脚本并回退。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any

from core.logging import get_logger
from infra.llm import LlmMessage
from modules.teardown.llm_settings import (
    FeatureState,
    defaults_for,
    render_user_prompt,
    runtime_config,
    saved_model,
)
from modules.teardown.pipeline import _call_json_retry, select_models

logger = get_logger(__name__)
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
            "start": sh.get("start_sec"),
            "end": sh.get("end_sec"),
            "transcript": (sh.get("transcript_zh") or sh.get("transcript_original") or "")[:100],
            "fields": {
                str(k): str(v)[:120]
                for k, v in list((sh.get("fields") or {}).items())[:4]
                if str(v).strip()
            },
        }
        for sh in (result.get("shots") or [])[:16]
    ]
    return {"segments": segments, "videoFields": fields, "videoTags": tags, "shots": shots}


def _brief_payload(
    *,
    product_name: str,
    points: list[str],
    audience: str,
    extra: str,
    duration_sec: float,
    insight_notes: Sequence[str],
) -> dict[str, Any]:
    return {
        "productName": product_name,
        "sellingPoints": points,
        "audience": audience,
        "extra": extra,
        "durationSec": duration_sec,
        "insightNotes": list(insight_notes),
    }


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
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    payload = {
        "referenceTitle": item_title,
        "reference": _reference_digest(result),
        "brief": _brief_payload(
            product_name=product_name,
            points=points,
            audience=audience,
            extra=extra,
            duration_sec=duration_sec,
            insight_notes=insight_notes,
        ),
    }
    defaults = defaults_for("script")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    reference_shots = result.get("shots") or []
    user = render_user_prompt(
        "script",
        template,
        {
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "shot_count": str(len(reference_shots)),
            "duration_sec": f"{duration_sec:.0f}",
        },
    )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user),
    ]


def build_prompt_messages(
    *,
    item_title: str,
    result: dict[str, Any],
    product_name: str,
    points: list[str],
    audience: str,
    extra: str,
    duration_sec: float,
    script: dict[str, Any],
    insight_notes: Sequence[str] = (),
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    shots: list[dict[str, Any]] = []
    cursor = 0.0
    for shot in script.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        raw_dur = shot.get("duration_sec", shot.get("durationSec"))
        try:
            dur = float(raw_dur or 0)
        except (TypeError, ValueError):
            dur = 0.0
        shots.append(
            {
                "index": shot.get("index"),
                "durationSec": dur,
                "startSec": round(cursor, 2),
                "endSec": round(cursor + dur, 2),
                "voiceover": _as_text(shot.get("voiceover")),
                "visualPrompt": _as_text(shot.get("visual_prompt", shot.get("visualPrompt"))),
            }
        )
        cursor += dur
    payload = {
        "referenceTitle": item_title,
        "reference": _reference_digest(result),
        "brief": _brief_payload(
            product_name=product_name,
            points=points,
            audience=audience,
            extra=extra,
            duration_sec=duration_sec,
            insight_notes=insight_notes,
        ),
        "script": {
            "title": _as_text(script.get("title")),
            "summary": _as_text(script.get("summary")),
            "shots": shots,
        },
    }
    defaults = defaults_for("prompt")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    user = render_user_prompt(
        "prompt",
        template,
        {"payload_json": json.dumps(payload, ensure_ascii=False)},
    )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user),
    ]


def _normalize_reference_slots(value: Any) -> list[dict[str, Any]]:
    slots: list[dict[str, Any]] = []
    if not isinstance(value, list):
        return slots
    for item in value[:4]:
        if not isinstance(item, dict):
            continue
        role = _as_text(item.get("role") or item.get("name") or item.get("label"))[:40]
        note = _as_text(item.get("note") or item.get("description") or item.get("hint"))[:120]
        if not role and not note:
            continue
        index = len(slots) + 1
        slots.append({"index": index, "role": role or f"参考图{index}", "note": note})
    return slots


def normalize_video_prompt(parsed: dict[str, Any]) -> dict[str, Any]:
    video_prompt = _as_text(parsed.get("videoPrompt") or parsed.get("video_prompt"))[:8000]
    reference_slots = _normalize_reference_slots(
        parsed.get("referenceSlots") or parsed.get("reference_slots")
    )
    return {"video_prompt": video_prompt, "reference_slots": reference_slots}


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
                dur = float(raw_dur) if raw_dur is not None else 0.0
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
    extra_prompt = normalize_video_prompt(parsed)
    return {
        "title": title[:80],
        "summary": summary,
        "shots": shots,
        "video_prompt": extra_prompt["video_prompt"],
        "reference_slots": extra_prompt["reference_slots"],
    }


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
    llm_settings: Mapping[str, FeatureState] | None = None,
) -> tuple[dict[str, Any], str]:
    states = llm_settings or {}
    auto_text = ""
    if not (saved_model(states, "script") and saved_model(states, "prompt")):
        auto_text = select_models(require_image=False).text
    script_cfg = runtime_config("script", states, auto_model=auto_text)
    prompt_cfg = runtime_config("prompt", states, auto_model=auto_text)
    deadline = time.monotonic() + 300
    parsed, _tokens = await _call_json_retry(
        script_cfg.model,
        build_script_messages(
            item_title=item_title,
            result=result,
            product_name=product_name,
            points=points,
            audience=audience,
            extra=extra,
            duration_sec=duration_sec,
            insight_notes=insight_notes,
            system_prompt=script_cfg.system_prompt,
            user_prompt_template=script_cfg.user_prompt_template,
        ),
        max_tokens=script_cfg.max_tokens,
        deadline=deadline,
        retry_hint="请只输出一个 JSON 对象，不要代码围栏或解释；分镜描述从简，确保 JSON 完整结束。",
        temperature=script_cfg.temperature,
        thinking=script_cfg.thinking,
        fallback_models=script_cfg.fallbacks,
        backup_model=script_cfg.fallback_model,
    )
    fallback_title = product_name + " · " + (points[0] if points else "同款脚本")
    body = normalize_script(parsed, fallback_title=fallback_title, duration_sec=duration_sec)
    try:
        prompt_parsed, _prompt_tokens = await _call_json_retry(
            prompt_cfg.model,
            build_prompt_messages(
                item_title=item_title,
                result=result,
                product_name=product_name,
                points=points,
                audience=audience,
                extra=extra,
                duration_sec=duration_sec,
                script=body,
                insight_notes=insight_notes,
                system_prompt=prompt_cfg.system_prompt,
                user_prompt_template=prompt_cfg.user_prompt_template,
            ),
            max_tokens=prompt_cfg.max_tokens,
            deadline=deadline,
            retry_hint=(
                "请只输出一个 JSON 对象，不要代码围栏或解释；把 videoPrompt 压缩到 1500 字以内，"
                "referenceSlots 的 note 用短句，确保 JSON 完整结束。"
            ),
            temperature=prompt_cfg.temperature,
            thinking=prompt_cfg.thinking,
            fallback_models=prompt_cfg.fallbacks,
            backup_model=prompt_cfg.fallback_model,
        )
        prompt_part = normalize_video_prompt(prompt_parsed)
        body["video_prompt"] = prompt_part["video_prompt"]
        body["reference_slots"] = prompt_part["reference_slots"]
    except Exception as exc:  # noqa: BLE001 - 详细提示词是增强项，任何失败都保留脚本并回退
        logger.warning("同款脚本详细提示词生成失败: %s", exc)
    return body, script_cfg.model
