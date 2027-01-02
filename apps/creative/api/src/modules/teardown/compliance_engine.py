"""卡审文案预检引擎（P0）：按段 + 字段匹配规则库 K 中的文案类规则。

只扫三个文本字段：口播（voiceover）、字幕（subtitle）、标题（title）；
`visual_prompt` 规则入库但本批不参与预检（画面审放后续批次）。
纯函数，不碰数据库/请求上下文，便于规则与测试复用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

_TEXT_FIELDS = ("voiceover", "subtitle", "title")
_RISK_ORDER = {"high": 0, "medium": 1, "low": 2}
_FIELD_ORDER = {"voiceover": 0, "subtitle": 1, "title": 2}
_SEGMENT_ORDER = {"A": 1, "B": 2, "C": 3, "D": 4}


@dataclass(frozen=True, slots=True)
class ScanTarget:
    segment_key: str
    field: str
    text: str


@dataclass(frozen=True, slots=True)
class HitDraft:
    rule_id: str
    rule_code: str
    violation_type: str
    risk_level: str
    segment_key: str
    field: str
    matched_text: str
    quote: str
    suggestion: str


def build_targets(title: str, segments: list[dict[str, Any]]) -> list[ScanTarget]:
    """把脚本标题 + 按段正文摊成待扫描文本（标题独立一条，段按 A/B/C/D 顺序）。"""
    targets: list[ScanTarget] = []
    title_text = (title or "").strip()
    if title_text:
        targets.append(ScanTarget(segment_key="", field="title", text=title_text))
    for item in segments:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()[:8]
        content = str(item.get("content") or "").strip()
        subtitle = str(item.get("subtitle") or "").strip()
        if content:
            targets.append(ScanTarget(segment_key=key, field="voiceover", text=content))
        if subtitle:
            targets.append(ScanTarget(segment_key=key, field="subtitle", text=subtitle))
    return targets


def _quote(text: str, start: int, end: int, radius: int = 24) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    snippet = text[left:right]
    if left > 0:
        snippet = "…" + snippet
    if right < len(text):
        snippet = snippet + "…"
    return snippet[:500]


def _rule_active(rule: Any, today: date) -> bool:
    if str(getattr(rule, "status", "") or "") != "active":
        return False
    start = getattr(rule, "effective_from", None)
    end = getattr(rule, "effective_to", None)
    if isinstance(start, date) and today < start:
        return False
    return not (isinstance(end, date) and today > end)


def _rule_fields(rule: Any) -> list[str]:
    raw = getattr(rule, "field_scope", None) or []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if str(item) in _TEXT_FIELDS]


def _rule_terms(rule: Any) -> list[str]:
    raw = getattr(rule, "terms", None) or []
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if isinstance(item, str) and item.strip()]


def _match_terms(
    rule: Any, targets: list[ScanTarget]
) -> list[tuple[ScanTarget, str, int, int]]:
    fields = set(_rule_fields(rule))
    if not fields:
        return []
    match_type = str(getattr(rule, "match_type", "") or "literal")
    terms = _rule_terms(rule)
    if not terms:
        return []
    matched: list[tuple[ScanTarget, str, int, int]] = []
    if match_type == "regex":
        compiled: list[re.Pattern[str]] = []
        for pattern in terms:
            try:
                compiled.append(re.compile(pattern, re.I))
            except re.error:
                continue
        for target in targets:
            if target.field not in fields or not target.text:
                continue
            for rx in compiled:
                found = None
                for candidate in rx.finditer(target.text):
                    if candidate.group(0):
                        found = candidate
                        break
                if found is not None:
                    matched.append((target, found.group(0)[:160], found.start(), found.end()))
                    break
        return matched
    # literal / variant：都按不区分大小写的原文子串匹配（variant 是词表里预列的写法变体）
    for target in targets:
        if target.field not in fields or not target.text:
            continue
        haystack = target.text.lower()
        seen: set[str] = set()
        for term in terms:
            needle = term.strip()
            if not needle:
                continue
            idx = haystack.find(needle.lower())
            if idx < 0:
                continue
            actual = target.text[idx : idx + len(needle)]
            key = actual.lower()
            if key in seen:
                continue
            seen.add(key)
            matched.append((target, actual[:160], idx, idx + len(actual)))
    return matched


def scan_scripts(
    rules: list[Any],
    targets: list[ScanTarget],
    *,
    today: date | None = None,
) -> list[HitDraft]:
    """按规则逐条扫描目标文本，返回按风险/段/字段排好序的命中列表。"""
    current = today or date.today()
    hits: list[HitDraft] = []
    for rule in rules:
        if not _rule_active(rule, current):
            continue
        rule_id = str(getattr(rule, "id", "") or "")
        rule_code = str(getattr(rule, "code", "") or "")
        violation_type = str(getattr(rule, "violation_type", "") or "")
        risk_level = str(getattr(rule, "risk_level", "") or "medium")
        suggestion = str(getattr(rule, "safe_replacement", "") or "")
        for target, matched_text, start, end in _match_terms(rule, targets):
            hits.append(
                HitDraft(
                    rule_id=rule_id,
                    rule_code=rule_code,
                    violation_type=violation_type,
                    risk_level=risk_level,
                    segment_key=target.segment_key,
                    field=target.field,
                    matched_text=matched_text,
                    quote=_quote(target.text, start, end),
                    suggestion=suggestion,
                )
            )
    hits.sort(
        key=lambda h: hit_sort_key(
            h.risk_level, h.segment_key, h.field, h.rule_code, h.matched_text
        )
    )
    return hits


def summarize_hits(hits: list[HitDraft]) -> dict[str, int | bool]:
    high = sum(1 for hit in hits if hit.risk_level == "high")
    medium = sum(1 for hit in hits if hit.risk_level == "medium")
    low = sum(1 for hit in hits if hit.risk_level == "low")
    return {"high": high, "medium": medium, "low": low, "passed": high == 0 and medium == 0}

def hit_sort_key(
    risk_level: str,
    segment_key: str,
    field: str,
    rule_code: str = "",
    matched_text: str = "",
) -> tuple[int, int, int, str, str]:
    """命中排序键：风险高→低、段 A→D（标题最后）、字段口播→字幕→标题。"""
    return (
        _RISK_ORDER.get(risk_level, 9),
        _SEGMENT_ORDER.get(segment_key, 9 if segment_key else 10),
        _FIELD_ORDER.get(field, 9),
        rule_code,
        matched_text,
    )


def count_applicable_rules(rules: list[Any], *, today: date | None = None) -> int:
    """本次预检实际参与扫描的规则数（生效、未过期、且作用于文案字段）。"""
    current = today or date.today()
    return sum(
        1 for rule in rules if _rule_active(rule, current) and _rule_fields(rule)
    )
