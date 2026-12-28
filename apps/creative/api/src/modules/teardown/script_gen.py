"""同款脚本生成：基于参考视频的拆解报告 + 用户填写的 brief，调用文本模型产出可编辑脚本。

分两段调用：先产出稳定的脚本分镜 JSON，再产出分段格式的详细视频生成提示词与参考图槽位清单
（按产品品类自适应）；两段结果在接口内合并为一次返回，详细提示词失败时保留脚本并回退。
"""

from __future__ import annotations

import json
import math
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
_OLD_BRAND_RE = re.compile(r"雨范|语梵|雨芳|羽范|羽凡|雨梵|雨凡|YUFAN", re.I)
_UNDERWEAR_TEXT_RE = re.compile(r"文胸|胸罩|内衣|胸型|罩杯|副乳|聚拢|杯型|肩带")
_PROMO_HINT_RE = re.compile(r"折|买一送|只要|到手|这个数|元|块|价|促销|大促|优惠|活动")
_PROMO_CLAUSE_RE = re.compile(
    r"[^，。！？；\n]*(?:[一二三四五六七八九十\d]+\s*折|买一送[一二三四五六七八九十\d]?|打折|立减|"
    r"只要[^，。！？；\n]{0,8}|到手[^，。！？；\n]{0,6}|这个数|[0-9一二三四五六七八九十]+\s*[块元]|"
    r"大促|促销|优惠)[^，。！？；\n]*"
)


def _sanitize_ref_text(text: str, *, keep_underwear: bool, keep_promo: bool) -> str:
    """清洗参考文本里的旧产品信息。

    旧品牌一律去掉；brief 不是内衣品类时把内衣词换成「产品」；brief 没提价格或促销时
    删掉旧价格/促销分句——避免换品复刻时把参考视频的品牌、旧产品词、旧价格抄进新脚本。
    """
    if not text:
        return text
    out = _OLD_BRAND_RE.sub("", text)
    if not keep_underwear:
        out = _UNDERWEAR_TEXT_RE.sub("产品", out)
    if not keep_promo:
        out = _PROMO_CLAUSE_RE.sub("", out)
        out = re.sub(r"[，,]\s*([，,。！？；])", r"\1", out)
        out = re.sub(r"([！？。；])[，,]+", r"\1", out)
    return out.strip(" ，,")

#: 同款脚本复刻的默认上限：视频模型常用 15 秒，所选镜头原时长合计不得超过它。
MAX_REMAKE_DURATION_SEC = 15.0


def _shot_index(shot: Mapping[str, Any]) -> int:
    try:
        return int(shot.get("index") or 0)
    except (TypeError, ValueError):
        return 0


def _round_half_up(value: float) -> int:
    """0.5 进一取整（与提示词「整数秒」口径一致）。"""
    return int(math.floor(float(value) + 0.5 + 1e-9))


def _shot_seconds(shot: Mapping[str, Any]) -> float:
    try:
        start = float(shot.get("start_sec") or 0.0)
        end = float(shot.get("end_sec") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, end - start)


def validate_shot_range(
    result: Mapping[str, Any], shot_indices: Sequence[int]
) -> tuple[list[int], float]:
    """校验同款脚本的连续镜头选择：非空、连续、存在，且原时长合计不超过 15 秒。"""
    if not shot_indices:
        raise ValueError("请选择要复刻的镜头（至少 1 个）")
    try:
        wanted = [int(index) for index in shot_indices]
    except (TypeError, ValueError) as exc:
        raise ValueError("复刻镜头序号必须是整数") from exc
    if len(set(wanted)) != len(wanted):
        raise ValueError("复刻镜头不能重复")
    wanted.sort()
    if wanted[-1] - wanted[0] + 1 != len(wanted):
        raise ValueError("只能选择连续的一段镜头")
    shots: dict[int, Mapping[str, Any]] = {}
    for shot in result.get("shots") or []:
        if isinstance(shot, Mapping):
            idx = _shot_index(shot)
            if idx > 0:
                shots[idx] = shot
    missing = [index for index in wanted if index not in shots]
    if missing:
        raise ValueError("所选镜头不在拆解报告中：" + "、".join(str(i) for i in missing))
    total = sum(_shot_seconds(shots[index]) for index in wanted)
    if round(total, 2) > MAX_REMAKE_DURATION_SEC:
        raise ValueError(
            f"所选镜头合计 {total:.1f} 秒，超过 {MAX_REMAKE_DURATION_SEC:g} 秒上限"
        )
    return wanted, round(total, 2)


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


def _reference_digest(
    result: dict[str, Any], *, shot_indices: Sequence[int], brief_text: str = ""
) -> dict[str, Any]:
    """只输出所选连续镜头及与片段重叠的段落；整段视频复刻已取消。

    brief_text 为本次 brief 的产品名/卖点/人群/补充要求，用来判断是否保留内衣词与价格促销；
    参考文本里的旧品牌、旧产品词、旧促销按 brief 口径清洗（见 _sanitize_ref_text）。
    """
    keep_underwear = bool(_UNDERWEAR_TEXT_RE.search(brief_text or ""))
    keep_promo = bool(_PROMO_HINT_RE.search(brief_text or ""))
    if not shot_indices:
        raise ValueError("请选择要复刻的镜头（至少 1 个）")
    wanted = {int(index) for index in shot_indices}
    raw_shots = sorted(
        (
            sh
            for sh in (result.get("shots") or [])
            if isinstance(sh, Mapping) and _shot_index(sh) in wanted
        ),
        key=_shot_index,
    )
    if not raw_shots:
        raise ValueError("所选镜头不在拆解报告中")
    first, last = raw_shots[0], raw_shots[-1]
    try:
        sel_start = float(first.get("start_sec") or 0.0)
        sel_end = float(last.get("end_sec") or 0.0)
    except (TypeError, ValueError):
        sel_start = sel_end = 0.0

    def _overlaps(seg: Mapping[str, Any]) -> bool:
        try:
            seg_start = float(seg.get("start_sec") or 0.0)
            seg_end = float(seg.get("end_sec") or 0.0)
        except (TypeError, ValueError):
            return False
        return seg_end > sel_start and seg_start < sel_end

    segments_src = [
        seg
        for seg in (result.get("structure_segments") or [])
        if isinstance(seg, Mapping) and _overlaps(seg)
    ]
    segments = [
        {
            "label": seg.get("label") or "未命名",
            "stage": seg.get("stage") or "unmarked",
            "start": seg.get("start_sec"),
            "end": seg.get("end_sec"),
        }
        for seg in segments_src
    ]
    def _clean(text: str) -> str:
        return _sanitize_ref_text(text, keep_underwear=keep_underwear, keep_promo=keep_promo)

    def _field_clip(key: str, value: Any) -> str:
        text = _clean(str(value or "")).strip()
        if not text:
            return ""
        limit = 260 if str(key) in ("visual", "画面") else 160
        return text[:limit]

    shots: list[dict[str, Any]] = []
    for sh in raw_shots:
        fields: dict[str, str] = {}
        for key, value in (sh.get("fields") or {}).items():
            clipped = _field_clip(str(key), value)
            if clipped:
                fields[str(key)] = clipped
        shot_row: dict[str, Any] = {
            "index": sh.get("index"),
            "start": sh.get("start_sec"),
            "end": sh.get("end_sec"),
            "transcript": _clean(
                str(sh.get("transcript_zh") or sh.get("transcript_original") or "")
            )[:200],
            "fields": fields,
        }
        screen_texts = [
            _clean(str(t)).strip()[:80]
            for t in (sh.get("on_screen_text") or [])
            if str(t).strip()
        ][:6]
        if screen_texts:
            shot_row["onScreenText"] = screen_texts
        tag_names = [
            str(t.get("name") or "").strip()
            for t in (sh.get("function_tags") or [])
            if isinstance(t, Mapping) and str(t.get("name") or "").strip()
        ][:5]
        if tag_names:
            shot_row["functionTags"] = tag_names
        shots.append(shot_row)
    # 整条字段只带与具体产品无关的中性键：换品复刻时旧的品牌、产品名、卖点、价格机制、
    # 信任背书等都带着参考视频的旧产品信息，带进来会被模型顺手抄进新脚本/新提示词。
    neutral_video_keys = ("content_direction", "audience")
    video_fields: dict[str, str] = {}
    for item in result.get("video_fields") or []:
        if not isinstance(item, Mapping):
            continue
        key = str(item.get("key") or "").strip()
        if key not in neutral_video_keys:
            continue
        raw_value = item.get("value")
        text = (
            _as_text(raw_value)
            if isinstance(raw_value, list)
            else str(raw_value or "").strip()
        )
        if key and text:
            # 中性整条字段只去旧品牌/旧内衣词，不删「活动促销」这类方向词
            cleaned = _sanitize_ref_text(text, keep_underwear=keep_underwear, keep_promo=True)
            if cleaned:
                video_fields[key] = cleaned[:200]
    video_tags: dict[str, list[str]] = {}
    for group in result.get("video_tags") or []:
        if not isinstance(group, Mapping):
            continue
        names = [
            str(tag.get("name") or "").strip()
            for tag in (group.get("tags") or [])
            if isinstance(tag, Mapping) and str(tag.get("name") or "").strip()
        ][:4]
        group_name = str(group.get("group_name") or group.get("group_id") or "").strip()
        if group_name and names:
            video_tags[group_name] = names
    return {
        "segments": segments,
        "videoFields": video_fields,
        "videoTags": video_tags,
        "shots": shots,
        "selection": {
            "shotIndices": sorted(wanted),
            "startSec": round(sel_start, 2),
            "endSec": round(sel_end, 2),
            "durationSec": round(sum(_shot_seconds(sh) for sh in raw_shots), 2),
        },
    }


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
    shot_indices: Sequence[int] = (),
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    brief_text = " ".join([product_name, " ".join(points), audience, extra])
    payload = {
        "referenceTitle": item_title,
        "reference": _reference_digest(
            result, shot_indices=shot_indices, brief_text=brief_text
        ),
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
    if shot_indices:
        wanted = {int(index) for index in shot_indices}
        reference_shots = [
            sh
            for sh in reference_shots
            if isinstance(sh, Mapping) and _shot_index(sh) in wanted
        ]
    user = render_user_prompt(
        "script",
        template,
        {
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "shot_count": str(len(reference_shots)),
            "duration_sec": f"{duration_sec:g}",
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
    shot_indices: Sequence[int] = (),
    system_prompt: str = "",
    user_prompt_template: str = "",
) -> list[LlmMessage]:
    raw_rows: list[dict[str, Any]] = []
    for shot in script.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        raw_dur = shot.get("duration_sec", shot.get("durationSec"))
        try:
            dur = max(0.0, float(raw_dur or 0))
        except (TypeError, ValueError):
            dur = 0.0
        raw_rows.append(
            {
                "index": shot.get("index"),
                "dur": dur,
                "voiceover": _as_text(shot.get("voiceover")),
                "visualPrompt": _as_text(shot.get("visual_prompt", shot.get("visualPrompt"))),
            }
        )
    # 视频生成按整数秒出片：把分镜时长按比例换算到 四舍五入(duration_sec) 的整数秒，
    # 作为提示词时间块的唯一边界依据，避免模型照抄原片实测秒数（如 8.8 秒）导致
    # 「总体描述 9 秒、末块却停 8.8 秒」的不一致。
    total_raw = sum(row["dur"] for row in raw_rows)
    total_int = _round_half_up(duration_sec) if duration_sec > 0 else 0
    if total_raw > 0 and total_int > 0:
        scaled = [
            max(0.1, round(row["dur"] * total_int / total_raw, 1)) for row in raw_rows
        ]
        diff = round(total_int - sum(scaled), 1)
        scaled[-1] = round(max(0.1, scaled[-1] + diff), 1)
    else:
        scaled = [row["dur"] for row in raw_rows]
    shots: list[dict[str, Any]] = []
    cursor = 0.0
    for row, dur in zip(raw_rows, scaled, strict=True):
        shots.append(
            {
                "index": row["index"],
                "durationSec": dur,
                "startSec": round(cursor, 2),
                "endSec": round(cursor + dur, 2),
                "voiceover": row["voiceover"],
                "visualPrompt": row["visualPrompt"],
            }
        )
        cursor += dur
    if shots and total_int > 0:
        shots[-1]["endSec"] = round(float(total_int), 2)
    brief_text = " ".join([product_name, " ".join(points), audience, extra])
    payload = {
        "referenceTitle": item_title,
        "reference": _reference_digest(
            result, shot_indices=shot_indices, brief_text=brief_text
        ),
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


#: videoPrompt 漏掉【负面提示词】时补上的模板库固定两行（与 _PROMPT_USER_TEMPLATE 一致）
_NEGATIVE_FALLBACK_LINES = (
    "无字幕、无文字、无贴纸、无UI或水印；不出现平台文字或竞品品牌字样",
    "不变脸、不换装、不改参考产品款色与结构、不增生样品、不畸变、不穿模、不截断对白或生硬收尾；",
)


def normalize_video_prompt(parsed: dict[str, Any]) -> dict[str, Any]:
    video_prompt = _as_text(parsed.get("videoPrompt") or parsed.get("video_prompt"))[:8000]
    # 模型偶尔把换行写成字面 \\n（双反斜杠转义），统一还原为真实换行，保证时间块/模块可被识别
    video_prompt = video_prompt.replace("\\n", "\n").replace("\r\n", "\n")
    if video_prompt.strip() and "负面提示词" not in video_prompt:
        tail = "\n".join(_NEGATIVE_FALLBACK_LINES)
        video_prompt = video_prompt.rstrip() + "\n\n【负面提示词】\n" + tail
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
    shot_indices: Sequence[int] = (),
    llm_settings: Mapping[str, FeatureState] | None = None,
) -> tuple[dict[str, Any], str]:
    if not shot_indices:
        raise ValueError("请选择要复刻的镜头（至少 1 个）")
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
            shot_indices=shot_indices,
            system_prompt=script_cfg.system_prompt,
            user_prompt_template=script_cfg.user_prompt_template,
        ),
        max_tokens=script_cfg.max_tokens,
        deadline=deadline,
        retry_hint="请只输出一个 JSON 对象，不要代码围栏或解释；分镜描述从简，确保 JSON 完整结束。",
        temperature=script_cfg.temperature,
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
                shot_indices=shot_indices,
                system_prompt=prompt_cfg.system_prompt,
                user_prompt_template=prompt_cfg.user_prompt_template,
            ),
            max_tokens=prompt_cfg.max_tokens,
            deadline=deadline,
            retry_hint=(
                "请只输出一个 JSON 对象，不要代码围栏或解释；确保 JSON 完整闭合，videoPrompt 仍须"
                "按模块写足 1550–2050 字（硬上限 2200 字，不超过 5 秒的单镜可 1100 字起），"
                "不得省略【负面提示词】或任何模块；referenceSlots 的 note 用短句。"
            ),
            temperature=prompt_cfg.temperature,
            fallback_models=prompt_cfg.fallbacks,
            backup_model=prompt_cfg.fallback_model,
        )
        prompt_part = normalize_video_prompt(prompt_parsed)
        body["video_prompt"] = prompt_part["video_prompt"]
        body["reference_slots"] = prompt_part["reference_slots"]
    except Exception as exc:  # noqa: BLE001 - 详细提示词是增强项，任何失败都保留脚本并回退
        logger.warning("同款脚本详细提示词生成失败: %s", exc)
    return body, script_cfg.model
