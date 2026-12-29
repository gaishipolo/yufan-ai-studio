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
from modules.teardown.shot_identity import shot_id_or_legacy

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


def _script_shot_duration(shot: Mapping[str, Any]) -> float:
    """分镜时长：脚本内部写 duration_sec，接口回传与存储形状是 durationSec，两种都要认。

    只认一种会让时间块期望值整片算成 0（52 条生产脚本里 32 条因此被误报）。
    """
    raw = shot.get("duration_sec") or shot.get("durationSec") or 0
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return 0.0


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


def validate_shot_selection(
    result: Mapping[str, Any],
    *,
    shot_ids: Sequence[str] = (),
    shot_indices: Sequence[int] = (),
) -> tuple[list[int], list[str], float]:
    """按稳定编号（优先）或旧序号校验连续镜头选择，返回(序号列表, 编号列表, 总时长)。"""
    clean_ids = [str(sid).strip() for sid in shot_ids if str(sid).strip()]
    if clean_ids:
        by_id: dict[str, Mapping[str, Any]] = {}
        for shot in result.get("shots") or []:
            if isinstance(shot, Mapping):
                by_id[shot_id_or_legacy(shot)] = shot
        selected: list[Mapping[str, Any]] = []
        seen: set[str] = set()
        for sid in clean_ids:
            if sid in seen:
                continue
            seen.add(sid)
            shot = by_id.get(sid)
            if shot is None:
                raise ValueError("该镜头已重新拆解，请重新选择镜头")
            selected.append(shot)
        selected.sort(key=_shot_index)
        indices = [_shot_index(shot) for shot in selected]
        if not indices or indices[-1] - indices[0] + 1 != len(indices):
            raise ValueError("只能选择连续的一段镜头")
        total = sum(_shot_seconds(shot) for shot in selected)
        if round(total, 2) > MAX_REMAKE_DURATION_SEC:
            raise ValueError(
                f"所选镜头合计 {total:.1f} 秒，超过 {MAX_REMAKE_DURATION_SEC:g} 秒上限"
            )
        return indices, [shot_id_or_legacy(shot) for shot in selected], round(total, 2)
    indices, total = validate_shot_range(result, shot_indices)
    by_index = {
        _shot_index(shot): shot
        for shot in result.get("shots") or []
        if isinstance(shot, Mapping)
    }
    ids = [shot_id_or_legacy(by_index[index]) for index in indices if index in by_index]
    return indices, ids, total


def script_selection_state(
    result: Mapping[str, Any], brief: Mapping[str, Any]
) -> tuple[bool, str]:
    """旧脚本/拆分后的脚本选择是否已失效：失效时返回统一提示文案。"""
    raw_ids = brief.get("shot_ids")
    id_list = (
        [str(x).strip() for x in raw_ids if str(x).strip()]
        if isinstance(raw_ids, list)
        else []
    )
    if id_list:
        try:
            validate_shot_selection(result, shot_ids=id_list)
        except ValueError:
            return True, "该镜头已重新拆解，请重新选择镜头"
        return False, ""
    split_records = result.get("split_shots")
    if isinstance(split_records, list) and split_records:
        return True, "该镜头已重新拆解，请重新选择镜头"
    return False, ""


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
        raw_lines = sh.get("transcript_lines")
        if isinstance(raw_lines, list):
            dialogue: list[dict[str, str]] = []
            for line in raw_lines:
                if not isinstance(line, Mapping):
                    continue
                line_text = _clean(
                    str(line.get("zh") or line.get("original") or "")
                ).strip()[:200]
                if not line_text:
                    continue
                line_speaker = str(
                    line.get("speaker_label")
                    or line.get("voice")
                    or line.get("speaker")
                    or ""
                ).strip()[:40]
                dialogue.append({"speaker": line_speaker, "text": line_text})
            if dialogue and any(row["speaker"] for row in dialogue):
                shot_row["dialogue"] = dialogue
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
        dur = _script_shot_duration(shot)
        speaker = _as_text(shot.get("speaker") or shot.get("speaker_label"))[:40]
        dialogue_rows: list[dict[str, str]] = []
        raw_dialogue = shot.get("dialogue")
        if isinstance(raw_dialogue, list):
            for entry in raw_dialogue:
                if not isinstance(entry, Mapping):
                    continue
                entry_text = _as_text(entry.get("text"))
                if not entry_text:
                    continue
                dialogue_rows.append(
                    {
                        "speaker": _as_text(
                            entry.get("speaker") or entry.get("speaker_label")
                        )[:40],
                        "text": entry_text,
                    }
                )
        raw_rows.append(
            {
                "index": shot.get("index"),
                "dur": dur,
                "voiceover": _as_text(shot.get("voiceover")),
                "visualPrompt": _as_text(shot.get("visual_prompt", shot.get("visualPrompt"))),
                "speaker": speaker,
                "dialogue": dialogue_rows,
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
        shot_payload: dict[str, Any] = {
            "index": row["index"],
            "durationSec": dur,
            "startSec": round(cursor, 2),
            "endSec": round(cursor + dur, 2),
            "voiceover": row["voiceover"],
            "visualPrompt": row["visualPrompt"],
        }
        if row["speaker"]:
            shot_payload["speaker"] = row["speaker"]
        if row["dialogue"]:
            shot_payload["dialogue"] = row["dialogue"]
        shots.append(shot_payload)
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


_GENDER_TOKEN_RE = re.compile(
    r"(男性|男子|男生|男士|男青年|男孩|中年男|青年男|大叔|老公|丈夫|父亲|男声)"
    r"|(女性|女子|女生|女士|女青年|女孩|中年女|青年女|宝妈|婆婆|儿媳|姐姐|妹妹|老婆|妻子|母亲|妈妈|女声)"
)
_MODULE_TITLE_RE = re.compile(r"^【([^】]+)】\s*$")
_CHARACTER_NAME_RE = re.compile(r"人物[_\s]*([A-Za-z0-9]+)")
_RAW_SPEAKER_RE = re.compile(
    r"(?:^|[·_\s])S\d+(?:$|[·_\s])|\u00b7(?:男声|女声)|^(?:男声|女声|男|女)$"
)


def _gender_of_text(text: str) -> str:
    hit = _GENDER_TOKEN_RE.search(text or "")
    if not hit:
        return ""
    return "男" if hit.group(1) else "女"


def _character_genders(video_prompt: str) -> dict[str, str]:
    """从 videoPrompt 的【人物_X】模块正文判断每个出镜人物的性别（归一成 人物A）。"""
    genders: dict[str, str] = {}
    current = ""
    body: dict[str, list[str]] = {}
    for line in video_prompt.splitlines():
        stripped = line.strip()
        match = _MODULE_TITLE_RE.match(stripped)
        if match:
            title = match.group(1).strip()
            name_hit = _CHARACTER_NAME_RE.search(title)
            if name_hit:
                current = "人物" + name_hit.group(1).upper()
                body.setdefault(current, [])
            else:
                current = ""
            continue
        if current:
            body[current].append(stripped)
    for name, lines in body.items():
        gender = _gender_of_text(" ".join(lines))
        if gender:
            genders[name] = gender
    return genders


def _script_dialogue_hints(script: Mapping[str, Any]) -> dict[str, list[tuple[str, str]]]:
    """按台词文本记录 expected (speaker 标签, 性别)，同一文本多人时按出现顺序排队。"""
    hints: dict[str, list[tuple[str, str]]] = {}
    for shot in script.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        for entry in shot.get("dialogue") or []:
            if not isinstance(entry, Mapping):
                continue
            text = str(entry.get("text") or "").strip()
            label = str(entry.get("speaker") or "").strip()
            gender = "男" if "男声" in label else ("女" if "女声" in label else "")
            if text:
                hints.setdefault(text, []).append((label, gender))
    return hints


def _speaker_gender(label: str, character_genders: Mapping[str, str]) -> str:
    compact = re.sub(r"[\s_·]+", "", label)
    for name, gender in character_genders.items():
        if compact.upper() == name.upper():
            return gender
    if "·男声" in label or "男" in label:
        return "男" if "女" not in label else "女"
    if "女" in label or "女声" in label:
        return "女"
    return ""


def _is_raw_speaker(label: str) -> bool:
    compact = label.strip()
    return bool(_RAW_SPEAKER_RE.search(compact)) or "·男声" in compact or "·女声" in compact


def _norm_name(value: str) -> str:
    return re.sub(r"[\s_]+", "", value or "").upper()


def _offscreen(gender: str) -> str:
    return "画外男声" if gender == "男" else ("画外女声" if gender == "女" else "")


#: 画外声线的对白行必须标「画外」：模型或上游改写留下的「画外男声｜画内」自相矛盾。
_OFFSCREEN_TOKEN_RE = re.compile(r"^(\s*画外[男女]声)｜画内，")
#: 给自己看的括号批注/假设句（脚本 visualPrompt 里出现过，会被下游原样抄进成片提示词）。
_SELF_NOTE_RE = re.compile(r"（\s*(?:注|注意|沿用|若需|若参考|此处|说明)[：:）)]")


def _fix_offscreen_tokens(lines: list[str]) -> int:
    """把「画外男声｜画内，…」这类自相矛盾的对白行标记纠正为「画外」，返回改动行数。"""
    fixed = 0
    for idx, line in enumerate(lines):
        new_line, count = _OFFSCREEN_TOKEN_RE.subn(r"\1｜画外，", line, count=1)
        if count:
            lines[idx] = new_line
            fixed += 1
    return fixed


def enforce_dialogue_speakers(video_prompt: str, script: Mapping[str, Any]) -> tuple[str, int]:
    """对白行确定性校正：说话人归属（不猜同性别身份）+ 画外声线的画内/画外标记。

    画外标记纠正是纯格式修正、不依赖 dialogue 线索，所以放在外层统一执行；
    说话人归属的判定细节见 _enforce_dialogue_speaker_labels。
    """
    fixed_prompt, fixed_count = _enforce_dialogue_speaker_labels(video_prompt, script)
    if not fixed_prompt:
        return fixed_prompt, fixed_count
    lines = fixed_prompt.splitlines()
    if not _fix_offscreen_tokens(lines):
        return fixed_prompt, fixed_count
    return "\n".join(lines), fixed_count


def _enforce_dialogue_speaker_labels(
    video_prompt: str, script: Mapping[str, Any]
) -> tuple[str, int]:
    """对白行说话人确定性校正（不猜同性别身份）：

    - 行首不能是纯 ASR/声线标签（S1、S1·女声、女声、男声）：按该句应属性别映射到唯一
      同性别【人物_X】；同性别候选不唯一且没有同标签已有映射时落成画外男/女声，不取第一个；
    - 不同 speaker 标签（女声A/女声B、婆婆/儿媳等）必须对应不同角色：同标签全片一致，
      若模型把两个标签写进同一角色，第二个标签改到同性别未占用角色或画外，不合并；
    - 行首角色性别与 dialogue.speaker 的男声/女声线索冲突时同样改到对应性别的唯一角色/画外；
    - 人工/角色标签本身已是对白行说话人（女声A、婆婆等）时原样保留，不被归一成男声/女声。
    """
    if not video_prompt:
        return video_prompt, 0
    character_genders = _character_genders(video_prompt)
    expected_by_text = _script_dialogue_hints(script)
    if not expected_by_text:
        return video_prompt, 0
    raw_lines = video_prompt.splitlines()
    used: dict[str, int] = {}
    records: list[dict[str, Any]] = []
    for line_idx, line in enumerate(raw_lines):
        pipe_idx = line.find("｜")
        if pipe_idx <= 0:
            continue
        prefix = line[:pipe_idx]
        cut = max(prefix.rfind("。"), prefix.rfind("！"), prefix.rfind("？")) + 1
        head, speaker = prefix[:cut], prefix[cut:].strip()
        if not speaker or len(speaker) > 24:
            continue
        quote_match = re.search(r"“([^”]*)”", line[pipe_idx:])
        quote = quote_match.group(1).strip() if quote_match else ""
        matched_key = ""
        if quote and quote in expected_by_text:
            matched_key = quote
        else:
            for text in expected_by_text:
                if text and text in line:
                    matched_key = text
                    break
        if not matched_key:
            continue
        values = expected_by_text[matched_key]
        position = used.get(matched_key, 0)
        if position >= len(values):
            continue
        used[matched_key] = position + 1
        expected_label, expected_gender = values[position]
        records.append(
            {
                "line_idx": line_idx,
                "pipe_idx": pipe_idx,
                "head": head,
                "speaker": speaker,
                "expected_label": expected_label,
                "expected_gender": expected_gender
                or _speaker_gender(expected_label, character_genders),
            }
        )
    if not records:
        return video_prompt, 0

    # 1) 从已写成人物/称呼的行里学习「speaker 标签 → 输出称呼」映射；冲突时给后来的标签
    #    分配同性别未占用角色（或画外），不把不同标签合并到同一角色。
    label_mapping: dict[str, str] = {}
    label_gender: dict[str, str] = {}
    label_order: list[str] = []
    for rec in records:
        label = str(rec["expected_label"] or "")
        if not label:
            continue
        if rec["expected_gender"] and label not in label_gender:
            label_gender[label] = str(rec["expected_gender"])
        if label in label_mapping:
            continue
        current = str(rec["speaker"])
        if _is_raw_speaker(current):
            continue
        current_gender = _speaker_gender(current, character_genders)
        expected_gender = str(rec["expected_gender"] or "")
        if expected_gender and current_gender and current_gender != expected_gender:
            continue
        label_mapping[label] = current
        label_order.append(label)

    claimed: dict[str, str] = {}
    collision_labels: set[str] = set()
    for label in label_order:
        target = label_mapping[label]
        gender = label_gender.get(label, "") or _speaker_gender(target, character_genders)
        key = _norm_name(target)
        if key in claimed and claimed[key] != label:
            candidates = [
                name for name, value in character_genders.items() if not gender or value == gender
            ]
            free = [name for name in candidates if _norm_name(name) not in claimed]
            new_target = free[0] if free else _offscreen(gender)
            if new_target and _norm_name(new_target) != key:
                label_mapping[label] = new_target
                collision_labels.add(label)
                target = new_target
                key = _norm_name(target)
        claimed.setdefault(key, label)

    # 2) 逐行校正：纯标签 / 性别错配 / 被冲突重映射的标签才改；人工标签原样保留。
    out_lines = list(raw_lines)
    fixed_count = 0
    for rec in records:
        current = str(rec["speaker"])
        label = str(rec["expected_label"] or "")
        expected_gender = str(rec["expected_gender"] or "")
        current_gender = _speaker_gender(current, character_genders)
        raw_label = _is_raw_speaker(current)
        mismatch = bool(current_gender and expected_gender and current_gender != expected_gender)
        collision = bool(
            label in collision_labels
            and label_mapping.get(label)
            and _norm_name(current) != _norm_name(label_mapping[label])
        )
        if not raw_label and not mismatch and not collision:
            continue
        target = label_mapping.get(label, "") if label else ""
        if not target and expected_gender:
            candidates = [
                name for name, value in character_genders.items() if value == expected_gender
            ]
            # 同性别候选 0 个或多个：不猜第一个，落成画外声线
            target = candidates[0] if len(candidates) == 1 else _offscreen(expected_gender)
        if not target or _norm_name(target) == _norm_name(current):
            continue
        out_lines[rec["line_idx"]] = (
            rec["head"] + target + raw_lines[rec["line_idx"]][rec["pipe_idx"] :]
        )
        fixed_count += 1
    return "\n".join(out_lines), fixed_count


#: 口播语速上限（去标点后的字数 / 秒）：超过真人正常语速，脚本与成片提示词都不合格。
MAX_SPEECH_RATE = 5.0
_PRODUCT_FIXED_SENTENCE = (
    "参考图1（产品正面图）为产品正面主参考，锁定目标产品的真实款式、配色与结构，"
    "仅按参考图实际可见内容呈现，不自行增加或改造"
)
_BANNED_PROMPT_WORDS = ("高级感", "氛围感", "绝美", "惊艳", "质感拉满", "电影感", "大片感")
_PRODUCT_COLOR_WORDS = (
    "肤色", "米色", "粉色", "白色", "黑色", "浅紫", "紫色", "深棕", "棕色", "卡其",
    "酒红", "红色", "杏色", "裸色", "浅蓝", "蓝色", "灰色", "绿色", "黄色", "驼色",
)
_CORE_MODULE_ORDER = ("总体描述", "产品", "场景", "镜头", "负面提示词")
_MODULE_LINE_RE = re.compile(r"^【([^】]+)】\s*$")
_TIME_BLOCK_RE = re.compile(
    r"^\[\s*(\d+(?:\.\d+)?)\s*[–—-]\s*(\d+(?:\.\d+)?)\s*秒\s*\]$"
)
_REF_INDEX_RE = re.compile(r"参考图\s*(\d+)")
_DIALOGUE_PIPE_RE = re.compile(r"｜(画内|画外)，")
_SPEECH_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:…\"'“”‘’（）()【】\[\]—\-–·]+")
_DIALOGUE_NORM_RE = re.compile(r"[\s，。！？、；：,.!?;:…\"'“”‘’]+")

#: 负面提示词里品类词后跟这些词时是「禁止外露/走光」的合理禁令，不是把产品本身列为禁词。
#: 负面提示词里品类词后跟这些词时是「禁止外露/走光」的合理禁令，不是把产品本身列为禁词。
_NEGATIVE_LEGIT_SUFFIX_RE = re.compile(
    r"^(?:外露|走光|裸露|露出|低俗|透明|变形|穿模|勒痕|痕迹|印痕)"
)
#: 品类词前是这些词时说的是「改变/涉及产品结构」，同样不是把产品列为禁词。
_NEGATIVE_LEGIT_PREFIX_RE = re.compile(r"(?:改变|修改|不符合|涉及|相关|与)$")
#: 负面提示词把品类词本身列为禁止出现：品类词必须是禁止的直接对象（与正文要展示该产品矛盾）。
_NEGATIVE_CATEGORY_RE = re.compile(
    r"(?:禁止|不得)出现[^。\n]{0,8}?(内衣|文胸|胸型|罩杯|聚拢|副乳)"
)


def spoken_char_count(text: str) -> int:
    """口播字数口径：去掉空白与标点后的字符数。"""
    return len(_SPEECH_PUNCT_RE.sub("", text or ""))


def script_speech_violations(
    script: Mapping[str, Any], *, max_rate: float = MAX_SPEECH_RATE
) -> list[str]:
    """分镜口播语速校验：每个分镜的 voiceover（有 dialogue 时为其 text 合计）按去标点字数计，
    超过 duration_sec × max_rate 的返回问题描述；用于生成后重试，避免 TTS/口播靠吞字硬塞。"""
    issues: list[str] = []
    for idx, shot in enumerate(script.get("shots") or [], start=1):
        if not isinstance(shot, Mapping):
            continue
        dur = _script_shot_duration(shot)
        if dur <= 0:
            continue
        dialogue = shot.get("dialogue")
        texts = (
            [str(e.get("text") or "") for e in dialogue if isinstance(e, Mapping)]
            if isinstance(dialogue, list)
            else []
        )
        text = "".join(t.strip() for t in texts if t.strip()) or str(shot.get("voiceover") or "")
        count = spoken_char_count(text)
        limit = max(4, int(dur * max_rate + 1e-6))
        if count > limit:
            label = shot.get("index") or idx
            issues.append(f"第{label}镜 {count}字/{dur:g}秒（上限{limit}字）")
    return issues


def _prompt_sections(video_prompt: str) -> tuple[list[str], dict[str, list[str]], list[str]]:
    lines = video_prompt.splitlines()
    sections: dict[str, list[str]] = {}
    order: list[str] = []
    current = ""
    for line in lines:
        match = _MODULE_LINE_RE.match(line.strip())
        if match:
            current = match.group(1).strip()
            sections.setdefault(current, [])
            order.append(current)
        elif current:
            sections[current].append(line)
    return lines, sections, order


def expected_time_blocks(
    script: Mapping[str, Any], duration_sec: float
) -> list[tuple[float, float]]:
    """与 build_prompt_messages 相同的整数秒换算口径，返回每个时间块应有的起止秒。"""
    durs: list[float] = []
    for shot in script.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        durs.append(_script_shot_duration(shot))
    total_raw = sum(durs)
    total_int = _round_half_up(duration_sec) if duration_sec > 0 else 0
    if total_raw > 0 and total_int > 0:
        scaled = [max(0.1, round(d * total_int / total_raw, 1)) for d in durs]
        diff = round(total_int - sum(scaled), 1)
        scaled[-1] = round(max(0.1, scaled[-1] + diff), 1)
    else:
        scaled = durs
    blocks: list[tuple[float, float]] = []
    cursor = 0.0
    for dur in scaled:
        blocks.append((round(cursor, 2), round(cursor + dur, 2)))
        cursor += dur
    if blocks and total_int > 0:
        blocks[-1] = (blocks[-1][0], round(float(total_int), 2))
    return blocks


_PRODUCT_NOUNS = (
    "内衣|文胸|胸罩|抹胸|内裤|裤袜|连裤袜|长袜|丝袜|紧身袜|袜口|袜子|胸贴|"
    "塑身背心|提拉背心|保暖背心|贴身背心|杯面|杯垫|产品|样品"
)
_COLOR_ALT = "|".join(_PRODUCT_COLOR_WORDS)
_PRODUCT_MODIFIERS = (
    "蕾丝|无肩带|无痕|宽肩带|细肩带|提拉|聚拢|塑身|运动|软支撑|轻薄|纯棉|高腰|加绒|"
    "羊毛|蚕丝|保暖|光面|冰丝|无钢圈|背心式|紧身|修身|抹胸|内搭|外穿|防凸点|兔耳杯|"
    "无尺码|一片式|美背|收腹|裸感|软糯|加厚|薄款|厚款|短款|长款|高弹|弹力|绒面"
)
_PRODUCT_COLOR_RE = re.compile(
    rf"(?:{_COLOR_ALT})(?:[、/](?:{_COLOR_ALT}))?的?"
    rf"(?:(?:{_PRODUCT_MODIFIERS})的?){{0,3}}(?:{_PRODUCT_NOUNS})"
    rf"|(?:{_PRODUCT_NOUNS})(?:为|是|呈)(?:{_COLOR_ALT})"
    rf"|(?:{_PRODUCT_NOUNS})[（(][^）)\n]{{0,20}}?(?:{_COLOR_ALT})[^）)\n]{{0,10}}?[）)]"
)
_META_LEAK_HINTS = (
    "整数总时长", "首块从0起", "不写具体色名", "以参考图为准", "以产品图为准",
    "此处指代", "此处", "若参考图", "同款深色", "末块结束", "连续无缝",
    "一镜到底或硬切", "无需描述全身服装",
)
#: 成片提示词直接交给视频模型，模型看不到参考视频/报告；出现这类指代即自相矛盾。
_DANGLING_VIDEO_REF_RE = re.compile(
    r"参考视频|原视频|原片|参考片|源视频|原始视频|视频原片|参考素材|原素材|参考报告|拆解报告"
    r"|沿用参考(?:视频|原视频|原片|视频原片|素材)?(?!图)"
)


def _product_color_mentions(lines: Sequence[str]) -> list[str]:
    """画面描述（非对白、非负面提示词）里把颜色词写到产品/品类词附近的命中。"""
    hits: list[str] = []
    in_negative = False
    for line in lines:
        stripped = line.strip()
        if _MODULE_LINE_RE.match(stripped):
            in_negative = stripped == "【负面提示词】"
            continue
        if in_negative or "｜" in line:
            continue
        # 「内衣式上装」是出镜服装，不是目标产品。
        line = line.replace("内衣式上装", "上衣")
        match = _PRODUCT_COLOR_RE.search(line)
        if match:
            color = next((c for c in _PRODUCT_COLOR_WORDS if c in match.group(0)), "")
            hits.append(color or match.group(0)[:12])
    return hits


def video_prompt_violations(
    video_prompt: str,
    script: Mapping[str, Any],
    reference_slots: Sequence[Mapping[str, Any]],
    duration_sec: float,
    *,
    check_length: bool = True,
) -> list[str]:
    """成片提示词硬性规则校验（只查可确定判定的项）：模块骨架、产品固定句与颜色词、空词、
    参考槽位一致、时间块对齐、对白逐字覆盖且无脚本外台词、每块有「声音：」行、长度上限。"""
    prompt = (video_prompt or "").strip()
    if not prompt:
        return ["提示词为空"]
    issues: list[str] = []
    lines, sections, order = _prompt_sections(prompt)
    if lines[0].strip() != "【总体描述】":
        issues.append("第一行不是【总体描述】")
    unknown = [
        t for t in order
        if t not in _CORE_MODULE_ORDER and not t.startswith("人物_") and not t.startswith("服装_")
    ]
    if unknown:
        issues.append("模块标题不符合固定模块式：" + "、".join(unknown[:6]))
    core = [t for t in order if t in _CORE_MODULE_ORDER]
    if core != list(_CORE_MODULE_ORDER):
        issues.append("五个核心模块不全或顺序不对")
    if order and order[-1] != "负面提示词":
        issues.append("最后一个模块不是【负面提示词】")
    people = [t for t in order if t.startswith("人物_")]
    outfits = [t for t in order if t.startswith("服装_")]
    if len(people) != len(outfits) or sorted(t[-1] for t in people) != sorted(
        t[-1] for t in outfits
    ):
        issues.append("人物与服装模块不配对")
    product_text = "\n".join(sections.get("产品", []))
    if _PRODUCT_FIXED_SENTENCE not in product_text:
        issues.append("【产品】首句没使用固定句式")
    product_colors = [word for word in _PRODUCT_COLOR_WORDS if word in product_text]
    if product_colors:
        issues.append("【产品】写了具体颜色/色名：" + "、".join(product_colors))
    plain = re.sub(r"“[^”]*”", "“”", prompt)
    banned = [word for word in _BANNED_PROMPT_WORDS if word in plain]
    if banned:
        issues.append("出现禁用空词：" + "、".join(banned))
    dangling = list(dict.fromkeys(m.group(0) for m in _DANGLING_VIDEO_REF_RE.finditer(plain)))
    if dangling:
        issues.append(
            "提示词引用了视频模型看不到的内容来源（"
            + "、".join(dangling[:6])
            + "）；模板只有参考图槽位，请改写成具体画面描述"
        )
    color_hits = _product_color_mentions(lines)
    if color_hits:
        issues.append(
            "画面描述写了产品颜色/色名（" + "、".join(list(dict.fromkeys(color_hits))[:6]) + "）"
        )
    meta_hits = [hint for hint in _META_LEAK_HINTS if hint in prompt]
    if meta_hits:
        issues.append("提示词里漏出模板说明/元指令：" + "、".join(meta_hits[:6]))
    note_hits = list(dict.fromkeys(m.group(0) for m in _SELF_NOTE_RE.finditer(plain)))
    if note_hits:
        issues.append("提示词里残留括号批注/假设句：" + "、".join(note_hits[:6]))
    offscreen_hits = [line.strip()[:24] for line in lines if _OFFSCREEN_TOKEN_RE.match(line)]
    if offscreen_hits:
        issues.append("画外声线的对白行标成了「画内」：" + "；".join(offscreen_hits[:3]))
    negative_text = "\n".join(sections.get("负面提示词", []))
    for hit in _NEGATIVE_CATEGORY_RE.finditer(negative_text):
        word = hit.group(1)
        head = negative_text[hit.start() : hit.end() - len(word)]
        # 「禁止出现内衣外露」「禁止改变内衣结构」是合理禁令，只有把品类词本身列为禁词才矛盾
        if _NEGATIVE_LEGIT_SUFFIX_RE.match(negative_text[hit.end() :]):
            continue
        if _NEGATIVE_LEGIT_PREFIX_RE.search(head):
            continue
        issues.append("【负面提示词】把产品/品类词列为禁止出现（与正文矛盾）")
        break
    refs = {int(n) for n in _REF_INDEX_RE.findall(prompt)}
    slot_indexes: set[int] = set()
    for idx, slot in enumerate(reference_slots or [], start=1):
        if isinstance(slot, Mapping):
            try:
                number = int(slot.get("index") or idx)
            except (TypeError, ValueError):
                number = idx
            slot_indexes.add(number)
    if refs != slot_indexes:
        issues.append(
            f"参考图引用与槽位不一致（正文 {sorted(refs)} / 槽位 {sorted(slot_indexes)}）"
        )
    blocks: list[tuple[int, float, float]] = []
    module_lines: list[int] = []
    for line_idx, line in enumerate(lines):
        stripped = line.strip()
        if _MODULE_LINE_RE.match(stripped):
            module_lines.append(line_idx)
        match = _TIME_BLOCK_RE.match(stripped)
        if match:
            blocks.append((line_idx, float(match.group(1)), float(match.group(2))))
    shots = [s for s in (script.get("shots") or []) if isinstance(s, Mapping)]
    expected = expected_time_blocks(script, float(duration_sec or 0))
    if len(blocks) != len(shots):
        issues.append(f"时间块数量 {len(blocks)} ≠ 分镜数 {len(shots)}")
    else:
        for k, ((_, start, end), (exp_start, exp_end)) in enumerate(
            zip(blocks, expected, strict=True), start=1
        ):
            if abs(start - exp_start) > 0.06 or abs(end - exp_end) > 0.06:
                issues.append(
                    f"第{k}个时间块 [{start:g}–{end:g}秒] 应为 [{exp_start:g}–{exp_end:g}秒]"
                )
    for k, (line_idx, _start, _end) in enumerate(blocks):
        end_idx = blocks[k + 1][0] if k + 1 < len(blocks) else len(lines)
        # 末块不能吞进后面的模块（【负面提示词】），否则正文/声音判定会被模块正文干扰
        next_module = next((i for i in module_lines if i > line_idx), len(lines))
        end_idx = min(end_idx, next_module)
        block_lines = lines[line_idx + 1 : end_idx]
        if not any(line.strip().startswith("声音：") for line in block_lines):
            issues.append(f"第{k + 1}个时间块缺少「声音：」行")
        body_lines = [
            line
            for line in block_lines
            if "｜" not in line and not line.strip().startswith("声音：") and line.strip()
        ]
        body_chars = len(re.sub(r"\s+", "", "\n".join(body_lines)))
        if body_chars < 40:
            issues.append(f"第{k + 1}个时间块正文只有 {body_chars} 字，缺少可拍的动作描述")
        quotes: list[str] = []
        bad_format = False
        for line in block_lines:
            if "｜" in line:
                if not _DIALOGUE_PIPE_RE.search(line):
                    bad_format = True
                quotes.extend(re.findall(r"“([^”]*)”", line))
        if bad_format:
            issues.append(f"第{k + 1}个时间块对白行格式不对")
        if k < len(shots):
            shot = shots[k]
            entries = [
                e for e in (shot.get("dialogue") or [])
                if isinstance(e, Mapping) and str(e.get("text") or "").strip()
            ]
            want_parts = (
                [str(e.get("text") or "") for e in entries]
                if entries
                else [str(shot.get("voiceover") or "")]
            )
            want = _DIALOGUE_NORM_RE.sub("", "".join(want_parts))
            got = _DIALOGUE_NORM_RE.sub("", "".join(quotes))
            if want and want not in got:
                issues.append(f"第{k + 1}个时间块对白未逐字覆盖分镜台词")
            extra = got.replace(want, "") if want else got
            if extra:
                issues.append(f"第{k + 1}个时间块出现脚本外对白")
    if check_length and len(prompt) > 2200:
        issues.append(f"提示词总长 {len(prompt)} 字超过 2200 字硬上限")
    if check_length and len(prompt) < 600:
        issues.append(f"提示词总长 {len(prompt)} 字过短（不足 600 字），内容不完整")
    return issues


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


def script_quality_issues(script: Mapping[str, Any], duration_sec: float) -> list[str]:
    """生成或保存后仍未通过的硬性校验项：落库并回显给审核人。

    口径与生成期一致（口播语速 + 成片提示词硬性规则），空列表 = 全部通过。
    """
    issues = ["口播语速：" + item for item in script_speech_violations(script)]
    prompt = str(script.get("video_prompt") or "").strip()
    if not prompt:
        issues.append("成片提示词未生成")
        return issues
    if len(prompt) >= 400:
        issues += [
            "成片提示词：" + item
            for item in video_prompt_violations(
                prompt, script, script.get("reference_slots") or [], duration_sec
            )
        ]
    return issues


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
            speaker = _as_text(
                item.get("speaker") or item.get("speaker_label") or item.get("说话人")
            )[:40]
            dialogue_rows: list[dict[str, str]] = []
            raw_dialogue = item.get("dialogue") or item.get("lines")
            if isinstance(raw_dialogue, list):
                for entry in raw_dialogue[:12]:
                    if not isinstance(entry, Mapping):
                        continue
                    entry_text = _as_text(entry.get("text") or entry.get("台词"))[:500]
                    if not entry_text:
                        continue
                    dialogue_rows.append(
                        {
                            "speaker": _as_text(
                                entry.get("speaker")
                                or entry.get("speaker_label")
                                or entry.get("说话人")
                            )[:40],
                            "text": entry_text,
                        }
                    )
            if dialogue_rows:
                squashed_voice = re.sub(r"[\s，。！？、；：,.!?;:…\"'“”‘’]+", "", voiceover)
                if not all(
                    re.sub(r"[\s，。！？、；：,.!?;:…\"'“”‘’]+", "", row["text"])
                    in squashed_voice
                    for row in dialogue_rows
                ):
                    voiceover = "\n".join(row["text"] for row in dialogue_rows)
                if not speaker:
                    speakers = {row["speaker"] for row in dialogue_rows if row["speaker"]}
                    if len(speakers) == 1:
                        speaker = next(iter(speakers))
            if not voiceover and not visual:
                continue
            shot_row: dict[str, Any] = {
                "index": len(shots) + 1,
                "duration_sec": dur if dur > 0 else 3.0,
                "voiceover": voiceover,
                "visual_prompt": visual,
            }
            if speaker:
                shot_row["speaker"] = speaker
            if dialogue_rows:
                shot_row["dialogue"] = dialogue_rows
            shots.append(shot_row)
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
    script_messages = build_script_messages(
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
    )
    script_retry_hint = (
        "请只输出一个 JSON 对象，不要代码围栏或解释；分镜描述从简，确保 JSON 完整结束。"
    )
    parsed, _tokens = await _call_json_retry(
        script_cfg.model,
        script_messages,
        max_tokens=script_cfg.max_tokens,
        deadline=deadline,
        retry_hint=script_retry_hint,
        temperature=script_cfg.temperature,
        fallback_models=script_cfg.fallbacks,
        backup_model=script_cfg.fallback_model,
    )
    fallback_title = product_name + " · " + (points[0] if points else "同款脚本")
    body = normalize_script(parsed, fallback_title=fallback_title, duration_sec=duration_sec)
    speech_issues = script_speech_violations(body)
    if speech_issues and time.monotonic() < deadline - 20:
        speech_hint = (
            "上一版分镜口播超出正常语速："
            + "；".join(speech_issues[:8])
            + "。请重出完整 JSON：每个分镜的 voiceover（有 dialogue 时为各条 text 合计）按去标点"
            "字数计不得超过该分镜时长(秒)×5；超出的句子要精简或把后半句拆到相邻分镜，不能吞字、"
            "加速或留下半句；其余要求不变，只输出一个 JSON 对象。"
        )
        try:
            retry_parsed, _ = await _call_json_retry(
                script_cfg.model,
                [*script_messages, LlmMessage(role="user", content=speech_hint)],
                max_tokens=script_cfg.max_tokens,
                deadline=deadline,
                retry_hint=script_retry_hint,
                temperature=script_cfg.temperature,
                fallback_models=script_cfg.fallbacks,
                backup_model=script_cfg.fallback_model,
            )
            retry_body = normalize_script(
                retry_parsed, fallback_title=fallback_title, duration_sec=duration_sec
            )
            retry_issues = script_speech_violations(retry_body)
            if len(retry_issues) < len(speech_issues):
                body = retry_body
            logger.info(
                "同款脚本语速校验重试完成（问题 %d → %d）",
                len(speech_issues),
                len(retry_issues),
            )
        except Exception as exc:  # noqa: BLE001 - 语速重试失败沿用首版
            logger.warning("同款脚本语速校验重试失败，沿用首版：%s", exc)
    try:
        prompt_messages = build_prompt_messages(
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
        )
        prompt_retry_hint = (
            "请只输出一个 JSON 对象，不要代码围栏或解释；确保 JSON 完整闭合，videoPrompt 总长"
            "不超过 2200 字（一般 900–1800 字），每个时间块写清起始→动作→终态三拍，"
            "不得省略【负面提示词】或任何模块；referenceSlots 的 note 用短句。"
        )
        prompt_parsed, _prompt_tokens = await _call_json_retry(
            prompt_cfg.model,
            prompt_messages,
            max_tokens=prompt_cfg.max_tokens,
            deadline=deadline,
            retry_hint=prompt_retry_hint,
            temperature=prompt_cfg.temperature,
            fallback_models=prompt_cfg.fallbacks,
            backup_model=prompt_cfg.fallback_model,
        )
        prompt_part = normalize_video_prompt(prompt_parsed)
        fixed_prompt, fixed_count = enforce_dialogue_speakers(
            prompt_part["video_prompt"], body
        )
        if fixed_count:
            logger.info("对白说话人确定性校正 %d 处", fixed_count)
        body["video_prompt"] = fixed_prompt
        body["reference_slots"] = prompt_part["reference_slots"]
        # 极短输出（测试桩/回退占位）不做结构校验；成片量级提示词才跑硬性规则并给一次重试。
        prompt_issues = (
            video_prompt_violations(
                fixed_prompt, body, prompt_part["reference_slots"], duration_sec
            )
            if len(fixed_prompt) >= 400
            else []
        )
        if prompt_issues and time.monotonic() < deadline - 12:
            fix_hint = (
                "上一版 videoPrompt 未通过硬性校验："
                + "；".join(prompt_issues[:6])
                + "。请重出完整 JSON，逐项修正：对白引号内只用该时间块 script.shots 的 voiceover "
                "或 dialogue 原文（没有口播的时间块不写对白行，不添加、不重复台词）；不写空词；"
                "【产品】不写颜色/色名（含面料、肩带、扣件、包装）；每个时间块标题独占一行，正文、"
                "对白行与「声音：…」各自另起一行，不得写在同一行；模块齐全且顺序固定、时间块与 "
                "payload.script.shots 对齐、参考图与 referenceSlots 一致；总长不超过 2200 字。"
                "只输出一个 JSON 对象。"
            )
            try:
                retry_parsed, _ = await _call_json_retry(
                    prompt_cfg.model,
                    [*prompt_messages, LlmMessage(role="user", content=fix_hint)],
                    max_tokens=prompt_cfg.max_tokens,
                    deadline=deadline,
                    retry_hint=prompt_retry_hint,
                    temperature=prompt_cfg.temperature,
                    fallback_models=prompt_cfg.fallbacks,
                    backup_model=prompt_cfg.fallback_model,
                )
                retry_part = normalize_video_prompt(retry_parsed)
                retry_fixed, _ = enforce_dialogue_speakers(
                    retry_part["video_prompt"], body
                )
                retry_issues = video_prompt_violations(
                    retry_fixed, body, retry_part["reference_slots"], duration_sec
                )
                if len(retry_issues) < len(prompt_issues):
                    body["video_prompt"] = retry_fixed
                    body["reference_slots"] = retry_part["reference_slots"]
                logger.info(
                    "同款提示词硬性校验重试完成（问题 %d → %d）",
                    len(prompt_issues),
                    len(retry_issues),
                )
            except Exception as exc:  # noqa: BLE001 - 重试失败沿用首版提示词
                logger.warning("同款提示词硬性校验重试失败，沿用首版：%s", exc)
    except Exception as exc:  # noqa: BLE001 - 详细提示词是增强项，任何失败都保留脚本并回退
        logger.warning("同款脚本详细提示词生成失败: %s", exc)
    body["quality_issues"] = script_quality_issues(body, duration_sec)
    return body, script_cfg.model
