"""同款脚本生成：基于参考视频的拆解报告 + 用户填写的 brief，调用文本模型产出可编辑脚本。

分两段调用：先产出稳定的脚本分镜 JSON，再产出分段格式的详细视频生成提示词与参考图槽位清单
（按产品品类自适应）；两段结果在接口内合并为一次返回，详细提示词失败时保留脚本并回退。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from typing import Any

from core.logging import get_logger
from infra.llm import LlmMessage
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
            "transcript": (sh.get("transcript_zh") or sh.get("transcript_original") or "")[:80],
            "visual": (sh.get("fields") or {}).get("visual", "")[:80],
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
) -> list[LlmMessage]:
    shots = [
        {
            "index": shot.get("index"),
            "durationSec": shot.get("duration_sec", shot.get("durationSec")),
            "voiceover": _as_text(shot.get("voiceover")),
            "visualPrompt": _as_text(shot.get("visual_prompt", shot.get("visualPrompt"))),
        }
        for shot in (script.get("shots") or [])
        if isinstance(shot, dict)
    ]
    payload = {
        "referenceTitle": item_title,
        "reference": {
            k: v for k, v in _reference_digest(result).items() if k in ("videoFields", "videoTags")
        },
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
    system = (
        "你是视频生成提示词策划。根据给定的产品需求与已写好的分镜脚本，产出一份可直接给视频生成模型使用的中文"
        "详细提示词与参考图清单；不要编造未提供的价格、销量、功效数据或具体品牌。只输出 JSON。"
    )
    user = (
        "产品需求与分镜脚本（JSON）：\n"
        + json.dumps(payload, ensure_ascii=False)
        + "\n\n请输出 JSON 对象：\n"
        '{"videoPrompt":"详细视频生成提示词（分段格式）",'
        '"referenceSlots":[{"index":1,"role":"产品正面图","note":"锁定什么"}]}\n\n'
        "videoPrompt（详细视频生成提示词）必须遵守：\n"
        "1) 用简体中文，按以下分段顺序书写，每段以【标题】开头，内容具体且有画面密度，"
        "不要只写概括句：\n"
        "【总体描述】写明参考模式、时长（与目标时长一致）、9:16竖屏、720P、开启声音；"
        "默认整体风格为真实手机随拍生活种草视频，朋友第一人称 POV 手持跟拍，"
        "中近景与手部/产品特写多镜衔接，节奏自然轻快（可按产品调整）。\n"
        "【产品】锁定产品真实款式、配色与结构：如需产品参考图，写「参考图1（产品正面图）为产品正面主参考」，"
        "只按参考图可见内容呈现、不自行增改；没有产品参考图时用文字准确描述产品外观。\n"
        "【场景】写清具体环境、光线、色调、材质与生活实拍质感，不出现任何竞品标识或水印。\n"
        "【人物_A】【人物_B】写清年龄气质、外形妆发、出镜方式与职责（画外音/画内口播/动作与手部细节）；"
        "人物数量与角色可按产品品类调整。\n"
        "【服装_B】写清人物穿搭与配饰；如需服装参考图，写「参考图2（人物服装参考图）」"
        "并限定只继承服装配饰、不继承参考图背景与姿势；若不需要服装参考，写适配场景的服装描述即可。\n"
        "【镜头】写清构图站位、产品持物/展示方式与禁忌、动作与运镜如何衔接；非实体产品按品类改写展示方式。\n"
        "2) 随后按时间分段写镜头：每段以 [起–止秒] 起行，可带小标题（如 硬切近景 / 同一镜头衔接），"
        f"各段连续覆盖 0–{duration_sec:.0f} 秒，段落与 script.shots 的分镜、口播对齐；"
        "每段描述精简为 1-2 句画面 + 对白；有对话时每句写 "
        "对白｜人物A（画外，语气）：“台词”，结尾留自然气口。\n"
        "3) 最后写「声音：…」与「【负面提示词】…」"
        "（无字幕、无水印、无贴纸、无平台文字、无竞品品牌字样、不换装、不畸变穿模、不截断对白或生硬收尾，"
        "以及该产品专属禁忌）。\n"
        "4) 产品自适应：先根据 brief 判断产品品类与形态；除非 brief 明确是内衣/贴身服饰，"
        "否则不要把产品写成内衣/文胸，也不要出现文胸、胸型等无关词；"
        "非内衣/贴身服饰产品时，视频提示词全文（包括【负面提示词】）都不得出现"
        "内衣、文胸、胸型、罩杯、聚拢、副乳等词。"
        "若为内衣/服饰类，保留产品结构展示、穿着/手持展示与身材气质描述（不低俗、不露点）；"
        "若为 3C、家居、食品、美妆、工具等其他品类，人物关系、场景、道具、动作与镜头主题都要替换成"
        "该品类合适的生活实拍内容。\n"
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
) -> tuple[dict[str, Any], str]:
    selection = select_models(require_image=False)
    deadline = time.monotonic() + 300
    parsed, _tokens = await _call_json_retry(
        selection.text,
        build_script_messages(
            item_title=item_title,
            result=result,
            product_name=product_name,
            points=points,
            audience=audience,
            extra=extra,
            duration_sec=duration_sec,
            insight_notes=insight_notes,
        ),
        max_tokens=4000,
        deadline=deadline,
        retry_hint="请只输出一个 JSON 对象，不要代码围栏或解释；分镜描述从简，确保 JSON 完整结束。",
    )
    fallback_title = product_name + " · " + (points[0] if points else "同款脚本")
    body = normalize_script(parsed, fallback_title=fallback_title, duration_sec=duration_sec)
    try:
        prompt_parsed, _prompt_tokens = await _call_json_retry(
            selection.text,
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
            ),
            max_tokens=6000,
            deadline=deadline,
            retry_hint=(
                "请只输出一个 JSON 对象，不要代码围栏或解释；把 videoPrompt 压缩到 1500 字以内，"
                "referenceSlots 的 note 用短句，确保 JSON 完整结束。"
            ),
        )
        prompt_part = normalize_video_prompt(prompt_parsed)
        body["video_prompt"] = prompt_part["video_prompt"]
        body["reference_slots"] = prompt_part["reference_slots"]
    except Exception as exc:  # noqa: BLE001 - 详细提示词是增强项，任何失败都保留脚本并回退
        logger.warning("同款脚本详细提示词生成失败: %s", exc)
    return body, selection.text
