"""实时查重（任务 12）：写脚本时提示与库内已有脚本、拆解报告句子撞车。

口径与现有相似片段扫描一致（similarity.py）：
- 文本指纹 = 去标点小写后的字符二元组集合，相似度 = Jaccard；
- 阈值 = TEXT_MIN_SIMILARITY（0.45，与片段扫描同一个常量）；
- 候选集先裁剪：字数（去标点）相差超过 2 倍（或不足一半）的不比，SQL 先用 length 框住范围，
  剩余候选再算 Jaccard；每条台词最多返回 3 条最相似候选。
输入台词去标点后少于 4 字不查（太短只会噪声撞车）。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.teardown.models import (
    TeardownCreativeScript,
    TeardownItem,
    TeardownScriptSentence,
)
from modules.teardown.script_library_schema import (
    DuplicateCheckIn,
    DuplicateCheckOut,
    DuplicateLineResultOut,
    DuplicateMatchOut,
)
from modules.teardown.similarity import (
    TEXT_MIN_SIMILARITY,
    text_fingerprint,
    text_similarity,
)

MIN_CHECK_CHARS = 4
MAX_MATCHES_PER_LINE = 3
LENGTH_RATIO_LOW = 0.5
LENGTH_RATIO_HIGH = 2.0
_PUNCT_RE = re.compile(r"[^\w]+", re.UNICODE)
_FP_CACHE: dict[str, set[str]] = {}
_FP_CACHE_MAX = 20000


def _cleaned_len(text: str) -> int:
    return len(_PUNCT_RE.sub("", text or ""))


def _fp(text: str) -> set[str]:
    cached = _FP_CACHE.get(text)
    if cached is None:
        cached = set(text_fingerprint(text))
        if len(_FP_CACHE) >= _FP_CACHE_MAX:
            _FP_CACHE.clear()
        _FP_CACHE[text] = cached
    return cached


def _length_ok(left_len: int, right_len: int) -> bool:
    """候选集裁剪：字数相差超过一倍的不比。"""
    if left_len <= 0 or right_len <= 0:
        return False
    return right_len * LENGTH_RATIO_HIGH >= left_len and right_len >= left_len * LENGTH_RATIO_LOW


def _matches_line(
    text: str, fp: set[str], cleaned_len: int, candidate: Mapping[str, Any]
) -> float | None:
    if not _length_ok(cleaned_len, int(candidate["len"])):
        return None
    fp_other = candidate["fp"]
    sim = text_similarity(fp, fp_other)
    if sim < TEXT_MIN_SIMILARITY:
        return None
    return round(sim, 4)


def _match_candidates(
    line_inputs: Sequence[tuple[int, str]],
    sentence_rows: Sequence[Any],
    script_rows: Sequence[Any],
) -> list[DuplicateLineResultOut]:
    """候选构建 + 逐行比对（纯 CPU，调用方放线程里跑，避免卡事件循环）。"""
    sentence_candidates: list[dict[str, Any]] = []
    for report_id, item_id, segment_label, sentence_index, text in sentence_rows:
        text_str = str(text or "")
        n = _cleaned_len(text_str)
        if n < MIN_CHECK_CHARS:
            continue
        sentence_candidates.append(
            {
                "len": n,
                "fp": _fp(text_str),
                "text": text_str,
                "report_id": str(report_id),
                "item_id": str(item_id),
                "segment_label": str(segment_label or ""),
                "sentence_index": int(sentence_index or 0),
            }
        )

    script_candidates: list[dict[str, Any]] = []
    for script_id, title, body in script_rows:
        shots = body.get("shots") if isinstance(body, Mapping) else None
        if not isinstance(shots, list):
            continue
        for pos, shot in enumerate(shots, start=1):
            if not isinstance(shot, Mapping):
                continue
            text = str(shot.get("voiceover") or "").strip()
            n = _cleaned_len(text)
            if n < MIN_CHECK_CHARS:
                continue
            script_candidates.append(
                {
                    "len": n,
                    "fp": _fp(text),
                    "text": text,
                    "script_id": str(script_id),
                    "script_title": str(title or ""),
                    "shot_index": int(shot.get("index") or pos),
                    "segment": str(shot.get("segment") or ""),
                }
            )

    results: list[DuplicateLineResultOut] = []
    for shot_index, raw_voiceover in line_inputs:
        text = str(raw_voiceover or "").strip()
        n = _cleaned_len(text)
        if n < MIN_CHECK_CHARS:
            results.append(DuplicateLineResultOut(shot_index=shot_index, matches=[]))
            continue
        fp = _fp(text)
        matches: list[DuplicateMatchOut] = []
        for row in script_candidates:
            sim = _matches_line(text, fp, n, row)
            if sim is None:
                continue
            matches.append(
                DuplicateMatchOut(
                    kind="script",
                    similarity=sim,
                    text=row["text"],
                    script_id=row["script_id"],
                    script_title=row["script_title"],
                    shot_index=row["shot_index"],
                    segment=row["segment"],
                )
            )
        for row in sentence_candidates:
            sim = _matches_line(text, fp, n, row)
            if sim is None:
                continue
            matches.append(
                DuplicateMatchOut(
                    kind="sentence",
                    similarity=sim,
                    text=row["text"],
                    report_id=row["report_id"],
                    item_id=row["item_id"],
                    segment_label=row["segment_label"],
                    sentence_index=row["sentence_index"],
                )
            )
        matches.sort(key=lambda m: (-m.similarity, m.kind, m.text))
        deduped: dict[tuple[str, str], DuplicateMatchOut] = {}
        for match in matches:
            key = (match.kind, match.text)
            if key not in deduped:
                deduped[key] = match
        results.append(
            DuplicateLineResultOut(
                shot_index=shot_index,
                matches=list(deduped.values())[:MAX_MATCHES_PER_LINE],
            )
        )
    return results


async def check_duplicates(
    session: AsyncSession, payload: DuplicateCheckIn
) -> DuplicateCheckOut:
    lines = list(payload.lines or [])
    if not lines:
        return DuplicateCheckOut()
    valid = [
        (line, _cleaned_len(line.voiceover))
        for line in lines
        if _cleaned_len(line.voiceover) >= MIN_CHECK_CHARS
    ]
    if not valid:
        return DuplicateCheckOut(
            items=[
                DuplicateLineResultOut(shot_index=line.shot_index, matches=[]) for line in lines
            ]
        )
    min_len = min(n for _, n in valid)
    max_len = max(n for _, n in valid)
    sql_low = max(0, int(min_len * LENGTH_RATIO_LOW))
    sql_high = int(max_len * LENGTH_RATIO_HIGH) + 1

    # 候选：拆解报告句子（SQL length 先裁剪，再按单行字数二次裁剪）
    sentence_rows = (
        await session.execute(
            select(
                TeardownScriptSentence.report_id,
                TeardownScriptSentence.item_id,
                TeardownScriptSentence.segment_label,
                TeardownScriptSentence.sentence_index,
                TeardownScriptSentence.text,
            ).where(
                func.length(TeardownScriptSentence.text) >= sql_low,
                func.length(TeardownScriptSentence.text) <= sql_high,
            )
        )
    ).all()
    # 候选：库内其他脚本的分镜台词（排除自己）
    own_id = (payload.script_id or "").strip()
    script_rows = (
        await session.execute(
            select(
                TeardownCreativeScript.id,
                TeardownCreativeScript.title,
                TeardownCreativeScript.body,
            ).where(TeardownCreativeScript.id != own_id)
        )
    ).all()
    line_inputs = [(line.shot_index, line.voiceover or "") for line in lines]
    # 构建候选 + Jaccard 比对是纯 CPU：放线程里跑，500ms 防抖触发时不阻塞事件循环。
    results = await asyncio.to_thread(
        _match_candidates, line_inputs, sentence_rows, script_rows
    )

    item_ids = {
        m.item_id
        for r in results
        for m in r.matches
        if m.kind == "sentence" and m.item_id
    }
    if item_ids:
        titles = dict(
            (
                await session.execute(
                    select(TeardownItem.id, TeardownItem.title).where(
                        TeardownItem.id.in_(list(item_ids))
                    )
                )
            ).all()
        )
        for r in results:
            for m in r.matches:
                if m.kind == "sentence":
                    m.item_title = str(titles.get(m.item_id, "") or "")
    return DuplicateCheckOut(items=results)


__all__: Sequence[str] = ("check_duplicates", "MIN_CHECK_CHARS", "MAX_MATCHES_PER_LINE")
