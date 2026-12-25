"""结论回指证据（拆细 Phase 3）：校验大模型给出的证据引用，并汇总「拆准」的客观指标。

视觉阶段模型可选输出 evidenceRefs（逐镜头）：
  [{"claim": "结论（字段 / 卖点）", "source": "ocr|transcript|frame",
    "quote": "证据原文", "frameIndex": 0}]
程序逐条校验（normalize_evidence_refs）：
- ocr：quote 去掉空白后必须是该镜头 OCR 文本（去空白）的子串 → verified=True，否则丢弃；
- transcript：quote 去空白后必须是该镜头口播（去空白）的子串 → verified=True，否则丢弃；
- frame：画面类引用无法自动核对原文，保留但 verified=False；frameIndex 夹到有效帧范围；
- 去重（claim + source + quote）、条数上限（8）、长度上限；返回 (保留列表, 丢弃条数)。

综合阶段模型可选输出 fieldEvidence：{"hook_5s": [1, 2], ...}
normalize_field_evidence 只保留 1..镜头数 范围内的整数镜头号，去重升序、每字段最多 12 个。

evaluate_grounding 汇总客观指标（不依赖懂内容）：
- 镜头覆盖率：有证据引用的镜头数 / 总镜头数；
- 引用命中率：verified 引用 / 全部保留引用；被程序丢弃的引用数；
- 字段带证据率：带依据镜头的整条字段数 / 总字段数；
- 占位率：vision_failed 镜头数；不确定字段数（含 未体现/无法判断/无法识别/未显示 等措辞）。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

MAX_EVIDENCE_REFS = 8
MAX_FIELD_EVIDENCE_SHOTS = 12
MAX_CLAIM_CHARS = 120
MAX_QUOTE_CHARS = 200
REF_SOURCES = ("ocr", "transcript", "frame")
UNCERTAIN_MARKERS = ("未体现", "无法判断", "无法识别", "未显示", "无法确认", "看不清")
_WS_RE = re.compile(r"\s+")


def _squash(text: Any) -> str:
    return _WS_RE.sub("", str(text or ""))


def normalize_evidence_refs(
    raw: Any,
    *,
    ocr_texts: Sequence[str] = (),
    transcript: str = "",
    transcript_zh: str = "",
    frame_count: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """校验模型给出的逐镜头证据引用；返回 (保留的引用, 被丢弃条数)。"""
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return [], 0
    ocr_blob = "".join(_squash(t) for t in ocr_texts if str(t or "").strip())
    speech_blob = _squash(transcript) + "|" + _squash(transcript_zh)
    kept: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    dropped = 0
    for item in raw:
        if not isinstance(item, Mapping):
            dropped += 1
            continue
        source = str(item.get("source") or "").strip().lower()
        quote = str(item.get("quote") or "").strip()[:MAX_QUOTE_CHARS]
        if source not in REF_SOURCES or not quote:
            dropped += 1
            continue
        claim = str(item.get("claim") or "").strip()[:MAX_CLAIM_CHARS]
        norm_quote = _squash(quote)
        if source == "ocr":
            if not norm_quote or not ocr_blob or norm_quote not in ocr_blob:
                dropped += 1
                continue
            verified = True
        elif source == "transcript":
            if not norm_quote or norm_quote not in speech_blob:
                dropped += 1
                continue
            verified = True
        else:
            try:
                raw_frame = int(item.get("frameIndex") or 0)
            except (TypeError, ValueError):
                raw_frame = 0
            frame_index = max(0, raw_frame)
            if frame_count > 0:
                frame_index = min(frame_index, frame_count - 1)
            verified = False
        key = (claim, source, norm_quote)
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        if len(kept) >= MAX_EVIDENCE_REFS:
            dropped += 1
            continue
        kept.append(
            {
                "claim": claim,
                "source": source,
                "quote": quote,
                "frameIndex": frame_index if source == "frame" else 0,
                "verified": verified,
            }
        )
    return kept, dropped


def normalize_field_evidence(
    raw: Any, *, shot_count: int, max_shots: int = MAX_FIELD_EVIDENCE_SHOTS
) -> dict[str, list[int]]:
    """校验综合阶段 fieldEvidence：只保留 1..shot_count 内的整数镜头号，去重升序。"""
    if not isinstance(raw, Mapping) or shot_count <= 0:
        return {}
    out: dict[str, list[int]] = {}
    for key, value in raw.items():
        name = str(key or "").strip()
        if not name or not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            continue
        picked: list[int] = []
        for entry in value:
            if isinstance(entry, bool):
                continue
            try:
                index = int(entry)
            except (TypeError, ValueError):
                continue
            if 1 <= index <= shot_count and index not in picked:
                picked.append(index)
        if picked:
            out[name] = sorted(picked)[:max_shots]
    return out


def _text_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    return "" if value is None else str(value)


def evaluate_grounding(result: Mapping[str, Any] | None) -> dict[str, Any]:
    """汇总一条报告结果的回指覆盖与引用命中指标（读 snake_case 原始 result）。"""
    data = result if isinstance(result, Mapping) else {}
    raw_shots = data.get("shots")
    shots: list[Any] = raw_shots if isinstance(raw_shots, list) else []
    raw_fields = data.get("video_fields")
    fields: list[Any] = raw_fields if isinstance(raw_fields, list) else []
    shots_total = len(shots)
    shots_with_refs = 0
    vision_failed = 0
    refs_total = 0
    refs_verified = 0
    refs_frame = 0
    refs_dropped = 0
    for shot in shots:
        if not isinstance(shot, Mapping):
            continue
        if shot.get("vision_failed"):
            vision_failed += 1
        raw_refs = shot.get("evidence_refs")
        refs: list[Any] = raw_refs if isinstance(raw_refs, list) else []
        if refs:
            shots_with_refs += 1
        for ref in refs:
            if not isinstance(ref, Mapping):
                continue
            refs_total += 1
            if ref.get("verified"):
                refs_verified += 1
            if ref.get("source") == "frame":
                refs_frame += 1
        try:
            refs_dropped += int(shot.get("evidence_refs_dropped") or 0)
        except (TypeError, ValueError):
            continue
    fields_total = len(fields)
    fields_with_evidence = 0
    field_links = 0
    uncertain_fields = 0
    for field in fields:
        if not isinstance(field, Mapping):
            continue
        raw_links = field.get("evidence_shots")
        links: list[Any] = raw_links if isinstance(raw_links, list) else []
        if links:
            fields_with_evidence += 1
            field_links += len(links)
        text = _text_of(field.get("value"))
        if any(marker in text for marker in UNCERTAIN_MARKERS):
            uncertain_fields += 1
    return {
        "shotsTotal": shots_total,
        "shotsWithRefs": shots_with_refs,
        "shotsWithRefsRatio": round(shots_with_refs / shots_total, 3) if shots_total else None,
        "visionFailedShots": vision_failed,
        "refsTotal": refs_total,
        "refsVerified": refs_verified,
        "refsFrame": refs_frame,
        "refsDropped": refs_dropped,
        "refsVerifiedRatio": round(refs_verified / refs_total, 3) if refs_total else None,
        "fieldsTotal": fields_total,
        "fieldsWithEvidence": fields_with_evidence,
        "fieldsWithEvidenceRatio": round(fields_with_evidence / fields_total, 3)
        if fields_total
        else None,
        "fieldLinks": field_links,
        "uncertainFields": uncertain_fields,
    }


__all__ = [
    "MAX_EVIDENCE_REFS",
    "MAX_FIELD_EVIDENCE_SHOTS",
    "REF_SOURCES",
    "evaluate_grounding",
    "normalize_evidence_refs",
    "normalize_field_evidence",
]
