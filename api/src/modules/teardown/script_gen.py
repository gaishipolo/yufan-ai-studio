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
    system = system_prompt or defaults_for("script").system_prompt
    reference_shots = result.get("shots") or []
    user = (
        "参考拆解报告与用户需求（JSON）：\n"
        + json.dumps(payload, ensure_ascii=False)
        + "\n\n请输出 JSON 对象：\n"
        '{"title":"脚本标题","summary":"一句话说明如何借鉴参考结构","shots":['
        '{"index":1,"durationSec":4.0,"voiceover":"口播文案","visualPrompt":"画面/镜头提示"}]}\n'
        f"要求：分镜数量与参考视频基本一致（原视频 {len(reference_shots)} 个镜头），"
        f"所有分镜 durationSec 之和约等于 {duration_sec:.0f} 秒；"
        "分镜时长按参考视频各镜头时长比例缩放到目标时长；"
        "每个分镜的 visualPrompt 必须沿用参考报告对应镜头的场景、机位、人物站位、动作与画面质感，"
        "只把原产品替换成 brief 产品（款式与配色以 brief 为准）；"
        "除非 brief.extra 明确要求更换场景或风格，不要新增参考视频没有的场景、新机位、"
        "上身穿着演示、新人物或新镜头；口播换成新卖点与人群文案，开头沿用参考视频的留人钩子；"
        "brief.insightNotes 是可借鉴打法与建议，在不改变画面结构的前提下落实；"
        "产品、卖点与人群以 brief 其余字段为准。"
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
    system = system_prompt or defaults_for("prompt").system_prompt
    user = (
        "产品需求、分镜脚本与参考视频拆解报告（JSON）：\n"
        + json.dumps(payload, ensure_ascii=False)
        + "\n\n请输出 JSON 对象：\n"
        '{"videoPrompt":"详细视频生成提示词（分段格式）",'
        '"referenceSlots":[{"index":1,"role":"产品正面图","note":"锁定什么"}]}\n\n'
        "videoPrompt（详细视频生成提示词）必须遵守：\n"
        "1) 用简体中文，按以下分段顺序书写，每段以【标题】开头，内容具体且有画面密度：\n"
        "【总体描述】写明时长（与目标时长一致）、9:16竖屏、720P、开启声音；"
        "拍摄风格、机位与运镜必须按参考视频实际形式复刻（参考视频是固定机位棚拍/桌面讲解，"
        "就写固定机位棚拍/桌面讲解，不要套用第一人称 POV 手持跟拍等与参考不符的风格）。\n"
        "【产品】锁定 brief 产品的真实款式、配色与结构：如需产品参考图，"
        "写「参考图1（产品正面图）为产品正面主参考」，只按参考图可见内容呈现、不自行增改；"
        "没有产品参考图时用文字准确描述产品外观。\n"
        "【场景】严格复刻参考视频的实际场景（环境、背景墙面/陈设、灯光、桌面与道具、色调），"
        "只把原产品相关道具替换为 brief 产品，不自行换到新地点或新风格。\n"
        "【人物_A】【人物_B】沿用参考视频的人物数量、角色分工、站位/坐姿、服装、妆发与动作职责"
        "（原视频是谁口播、谁展示产品就保持一致），只替换口播内容；原视频只有一个人物就写一个人物。\n"
        "【服装_B】沿用参考视频人物的实际服装与配饰，不虚构与原视频不同的穿搭；"
        "如需服装参考图写「参考图2（人物服装参考图）」。\n"
        "【镜头】逐镜对齐参考视频：镜头数量、顺序、时长边界、景别/机位/运镜、人物动作、"
        "产品持物/展示方式与参考视频一致，只把原产品换成 brief 产品；"
        "不得新增原视频没有的上身穿着演示、新场景、新机位、新人物或新道具，"
        "除非 brief.extra 明确要求。\n"
        "2) 按参考视频与 script.shots 的镜头/时间边界逐段写镜头（以 payload 的 reference.shots "
        "与 script.shots 为准：参考视频有几个镜头就写几段，保持相同顺序与时间段，不合并、不重排）；"
        "每段以 [起–止秒] 起行，可带小标题；每段画面描述对应参考视频该镜头的场景/人物/机位/动作"
        "（只换产品与卖点），精简为 1-2 句 + 对白；有对话时每句写 "
        "对白｜人物A（画外/画内，语气）：“台词”，结尾留自然气口。\n"
        "3) 最后写「声音：…」与「【负面提示词】…」"
        "（无字幕、无水印、无贴纸、无平台文字、无竞品品牌字样、不换装、不畸变穿模、"
        "不截断对白或生硬收尾，以及该产品专属禁忌）。\n"
        "4) 产品适配：产品品类词与专属展示细节按 brief 替换，但画面场景、机位、人物与镜头结构"
        "仍按参考视频复刻，不要因为换品类另编场景或展示形式（除非 brief.extra 要求）；"
        "非内衣/贴身服饰产品时，视频提示词全文（包括【负面提示词】）都不得出现内衣、文胸、胸型、"
        "罩杯、聚拢、副乳等词；若为内衣/服饰类，可保留产品结构展示与身材气质描述（不低俗、不露点），"
        "但展示方式仍按参考视频实际镜头。\n"
        "5) 参考图规则：videoPrompt 里统一用「参考图1（产品正面图）」「参考图2（人物服装参考图）」"
        "这类带序号的称呼，不写具体文件名；referenceSlots 只列 videoPrompt 实际引用的参考图，"
        "index 从 1 连续编号，role 简短，note 用 1 句话（40 字以内）写清锁定什么；"
        "不需要参考图时 referenceSlots 为 []。\n"
        "6) videoPrompt 总长控制在 2200 字以内（建议 1200–2000 字），各段与时间块不要重复相同信息；"
        "只输出 JSON，确保闭合完整。"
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
        ),
        max_tokens=script_cfg.max_tokens,
        deadline=deadline,
        retry_hint="请只输出一个 JSON 对象，不要代码围栏或解释；分镜描述从简，确保 JSON 完整结束。",
        temperature=script_cfg.temperature,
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
            ),
            max_tokens=prompt_cfg.max_tokens,
            deadline=deadline,
            retry_hint=(
                "请只输出一个 JSON 对象，不要代码围栏或解释；把 videoPrompt 压缩到 1500 字以内，"
                "referenceSlots 的 note 用短句，确保 JSON 完整结束。"
            ),
            temperature=prompt_cfg.temperature,
        )
        prompt_part = normalize_video_prompt(prompt_parsed)
        body["video_prompt"] = prompt_part["video_prompt"]
        body["reference_slots"] = prompt_part["reference_slots"]
    except Exception as exc:  # noqa: BLE001 - 详细提示词是增强项，任何失败都保留脚本并回退
        logger.warning("同款脚本详细提示词生成失败: %s", exc)
    return body, script_cfg.model
