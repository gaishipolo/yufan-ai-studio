"""相似片段近似扫描（Phase 3.5）。

tang-studio 源码包未包含相似片段扫描器（只读 element_index.json 的 matches 展示
「每秒 6 帧、约 1.5 秒以上连续相似候选」）；按用户确认，先用现有拆解镜头关键帧
（dHash 感知哈希）+ 口播 / 画面文字（字符二元组 Jaccard）做近似扫描，结果版本化。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import uuid
from typing import Any

from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.app_meta import set_json
from db.base import utcnow
from infra import get_storage
from modules.teardown.models import (
    TeardownItem,
    TeardownReport,
    TeardownSimilarityMatch,
)

SCAN_META_KEY = "teardown.performance.scan"
SAME_JOB_NAME = "teardown.similarity"

#: 关键帧 dHash（64 位）汉明距离上限：越小越严格
VISUAL_MAX_DISTANCE = 10
#: 口播 / 画面文字字符二元组 Jaccard 相似度下限
TEXT_MIN_SIMILARITY = 0.45
#: 连续相似区间的最短重叠秒数
MIN_MATCH_DURATION = 1.5

CURRENT_SCANNER_VERSION = "kf1-" + hashlib.sha256(
    f"{VISUAL_MAX_DISTANCE}|{TEXT_MIN_SIMILARITY}|{MIN_MATCH_DURATION}".encode()
).hexdigest()[:8]


def dhash_bytes(data: bytes, size: int = 8) -> int | None:
    """计算图片 64 位差值哈希；纯色 / 近纯色帧返回 None（避免空白帧互相命中）。"""

    try:
        image = Image.open(io.BytesIO(data)).convert("L").resize(
            (size + 1, size), Image.Resampling.LANCZOS
        )
    except Exception:  # noqa: BLE001 - 坏图跳过视觉比对
        return None
    pixels = list(image.getdata())
    bits = 0
    for row in range(size):
        base = row * (size + 1)
        for col in range(size):
            bits = (bits << 1) | (1 if pixels[base + col] > pixels[base + col + 1] else 0)
    ones = bits.bit_count()
    if ones < 8 or ones > 56:
        return None
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


_TEXT_PUNCT_RE = re.compile(r"[\s\W_]+", re.UNICODE)


def text_fingerprint(text: str) -> set[str]:
    cleaned = _TEXT_PUNCT_RE.sub("", (text or "").lower())
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def text_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def _shot_text(shot: dict[str, Any]) -> str:
    parts = [str(shot.get("transcript_zh") or shot.get("transcript_original") or "")]
    on_screen = shot.get("on_screen_text")
    if isinstance(on_screen, list):
        parts.extend(str(s) for s in on_screen if s)
    elif on_screen:
        parts.append(str(on_screen))
    return " ".join(p for p in parts if p).strip()


def _shot_duration(shot: dict[str, Any]) -> float:
    try:
        return max(0.0, float(shot.get("end_sec") or 0.0) - float(shot.get("start_sec") or 0.0))
    except (TypeError, ValueError):
        return 0.0


async def run_similarity_scan(session: AsyncSession) -> dict[str, Any]:
    """全量重算当前版本相似片段；返回统计。由 worker 或测试直接调用。"""

    reports = list(
        await session.scalars(
            select(TeardownReport)
            .where(TeardownReport.status == "succeeded")
            .order_by(TeardownReport.created_at.asc(), TeardownReport.id.asc())
        )
    )
    latest: dict[str, TeardownReport] = {}
    for rep in reports:
        if isinstance(rep.result, dict) and rep.result.get("shots"):
            latest[rep.item_id] = rep
    items = list(
        await session.scalars(
            select(TeardownItem).order_by(TeardownItem.created_at.asc(), TeardownItem.id.asc())
        )
    )

    entries: list[dict[str, Any]] = []
    keys: list[str] = []
    for item in items:
        report = latest.get(item.id)
        if report is None:
            continue
        result = report.result if isinstance(report.result, dict) else {}
        shots = []
        for pos, raw in enumerate(result.get("shots") or []):
            if not isinstance(raw, dict):
                continue
            key = str(raw.get("keyframe_key") or "")
            if key:
                keys.append(key)
            shots.append(
                {
                    "pos": pos,
                    "index": int(raw.get("index") or pos + 1),
                    "start": float(raw.get("start_sec") or 0.0),
                    "end": float(raw.get("end_sec") or 0.0),
                    "text": _shot_text(raw),
                    "fp": None,
                    "hash": None,
                    "_key": key,
                }
            )
        if not shots:
            continue
        entries.append({"item": item, "report": report, "shots": shots})

    unique_keys = list(dict.fromkeys(keys))
    hashes: dict[str, int | None] = {}
    if unique_keys:
        try:
            storage = get_storage()
        except Exception:  # noqa: BLE001 - 存储不可用则只做文本比对
            storage = None
        if storage is not None:
            semaphore = asyncio.Semaphore(8)

            async def load_one(key: str) -> tuple[str, int | None]:
                async with semaphore:
                    try:
                        data = await storage.get(key)
                        return key, await asyncio.to_thread(dhash_bytes, data)
                    except Exception:  # noqa: BLE001 - 单张关键帧失败不影响扫描
                        return key, None

            pairs = await asyncio.gather(*(load_one(k) for k in unique_keys))
            hashes = dict(pairs)

    for entry in entries:
        for shot in entry["shots"]:
            shot["hash"] = hashes.get(shot["_key"])
            shot["fp"] = text_fingerprint(shot["text"])

    rows: list[dict[str, Any]] = []
    for i in range(len(entries)):
        a = entries[i]
        for j in range(i + 1, len(entries)):
            b = entries[j]
            match_map: dict[tuple[int, int], dict[str, Any]] = {}
            for pa, sa in enumerate(a["shots"]):
                for pb, sb in enumerate(b["shots"]):
                    dist: int | None = None
                    visual_ok = False
                    visual_sim = 0.0
                    if sa["hash"] is not None and sb["hash"] is not None:
                        dist = hamming(sa["hash"], sb["hash"])
                        visual_ok = dist <= VISUAL_MAX_DISTANCE
                        visual_sim = max(0.0, 1.0 - dist / 64.0)
                    text_sim = text_similarity(sa["fp"], sb["fp"])
                    text_ok = text_sim >= TEXT_MIN_SIMILARITY
                    if not (visual_ok or text_ok):
                        continue
                    if visual_ok and text_ok:
                        score = 0.6 * visual_sim + 0.4 * text_sim
                    elif visual_ok:
                        score = visual_sim
                    else:
                        score = text_sim
                    match_map[(pa, pb)] = {
                        "score": round(score, 4),
                        "visualDistance": dist,
                        "textSimilarity": round(text_sim, 4),
                        "visual": visual_ok,
                        "text": text_ok,
                    }
            if not match_map:
                continue
            visited: set[tuple[int, int]] = set()
            for start in sorted(match_map):
                if start in visited:
                    continue
                if (start[0] - 1, start[1] - 1) in match_map:
                    continue
                run = [start]
                visited.add(start)
                cur = start
                while (cur[0] + 1, cur[1] + 1) in match_map:
                    cur = (cur[0] + 1, cur[1] + 1)
                    run.append(cur)
                    visited.add(cur)
                first_a = a["shots"][run[0][0]]
                last_a = a["shots"][run[-1][0]]
                first_b = b["shots"][run[0][1]]
                last_b = b["shots"][run[-1][1]]
                dur_a = max(0.0, last_a["end"] - first_a["start"])
                dur_b = max(0.0, last_b["end"] - first_b["start"])
                if min(dur_a, dur_b) < MIN_MATCH_DURATION:
                    continue
                scores = [match_map[key]["score"] for key in run]
                rows.append(
                    {
                        "id": uuid.uuid4().hex,
                        "item_a": a["item"].id,
                        "item_b": b["item"].id,
                        "shot_a": first_a["index"],
                        "shot_b": first_b["index"],
                        "start_a": first_a["start"],
                        "end_a": last_a["end"],
                        "start_b": first_b["start"],
                        "end_b": last_b["end"],
                        "score": round(sum(scores) / len(scores), 4),
                        "scanner_version": CURRENT_SCANNER_VERSION,
                        "scanned_at": utcnow(),
                        "evidence": {
                            "method": "keyframe_dhash+text_bigram",
                            "duration": round(min(dur_a, dur_b), 2),
                            "shots": [
                                {
                                    "a": a["shots"][pa]["index"],
                                    "b": b["shots"][pb]["index"],
                                    **match_map[(pa, pb)],
                                }
                                for pa, pb in run
                            ],
                        },
                    }
                )

    await session.execute(delete(TeardownSimilarityMatch))
    for row in rows:
        session.add(TeardownSimilarityMatch(**row))
    scanned_at = utcnow()
    meta = {
        "scannerVersion": CURRENT_SCANNER_VERSION,
        "scannedAt": scanned_at.isoformat().replace("+00:00", "Z"),
        "items": len(entries),
        "matches": len(rows),
    }
    await set_json(
        session,
        SCAN_META_KEY,
        meta,
        actor="system",
        detail="相似片段近似扫描",
    )
    await session.commit()
    return {
        "scanned": True,
        "items": len(entries),
        "matches": len(rows),
        "scanner_version": CURRENT_SCANNER_VERSION,
        "scanned_at": scanned_at,
    }


def scan_note() -> str:
    return json.dumps(
        {
            "visualMaxDistance": VISUAL_MAX_DISTANCE,
            "textMinSimilarity": TEXT_MIN_SIMILARITY,
            "minDurationSec": MIN_MATCH_DURATION,
        },
        ensure_ascii=False,
    )
