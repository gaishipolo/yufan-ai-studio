"""表现分析看板服务（Phase 3）：数据集、口径聚合、元素透视、复核、复用对照与词表配置。

数据来源全部来自现有拆解报告（最新成功报告）与投放快照（Phase 1），
不复制 tang 的 SQLite / 归档路径；旧报告没有结构化 elements 时按自由文本 + 关键词兜底。
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, NotFound
from db.app_meta import AppMeta, get_json, set_json
from db.base import utcnow
from infra import get_storage
from infra.storage.media_url import browser_media_url
from modules.teardown import performance_math as pm
from modules.teardown.models import (
    TeardownCompetitor,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownPerformanceReview,
    TeardownProduct,
    TeardownReport,
    TeardownSimilarityMatch,
)
from modules.teardown.schema import (
    TeardownPerformanceCurvePointOut,
    TeardownPerformanceDataOut,
    TeardownPerformanceFacetsOut,
    TeardownPerformanceGroupDetailOut,
    TeardownPerformanceGroupOut,
    TeardownPerformanceItemOut,
    TeardownPerformanceMethodologyOut,
    TeardownPerformanceOutlookOut,
    TeardownPerformancePivotCellOut,
    TeardownPerformancePivotDetailOut,
    TeardownPerformancePivotHitOut,
    TeardownPerformancePivotOut,
    TeardownPerformanceReuseListOut,
    TeardownPerformanceReuseOut,
    TeardownPerformanceReuseSideOut,
    TeardownPerformanceReviewIn,
    TeardownPerformanceReviewListOut,
    TeardownPerformanceReviewOut,
    TeardownPerformanceShotOut,
    TeardownPerformanceStatsOut,
    TeardownPerformanceVocabIn,
    TeardownPerformanceVocabOut,
)

PERFORMANCE_VERSION = "2026-12-24"
VOCAB_KEY = "teardown.performance.vocab"
SCAN_META_KEY = "teardown.performance.scan"
PRESIGN_TTL_SEC = 6 * 3600
#: 默认 ROI 底线。实测 350 条可算 ROI 的成片里，2.5 让 326 条（93.1%）都达标、
#: 各元素格的达标率全落在 89–99%，没有任何区分度；5.0 对应 58.9%，接近分布中位
#: （5.37），才分得出好坏。
DEFAULT_THRESHOLD = 5.0

#: 净成交口径没有数据来源（`yyt_metrics` / `excel_metrics` 都不产出 `net`，净成交 ROI
#: 在 `DEFERRED_METRICS` 暂缓清单里）。给它一个明确答复，而不是静默返回 null ——
#: 界面上曾经能选这个口径，选中后所有 ROI 都是空的。
_BASIS_UNAVAILABLE = (
    "净成交口径暂未提供：净成交 ROI 在暂缓清单里，当前只有支付口径可用"
)
#: 数据集短时缓存：透视/筛选多次请求共享同一份重计算结果，写入表变化会改版本键
DATASET_CACHE_TTL_SEC = 20.0
_DATASET_CACHE: dict[str, Any] = {"stamp": None, "expires": 0.0, "data": None}

#: 透视指标键（对齐 tang pivot.js metrics）
PIVOT_METRICS = (
    "qualified",
    "hit",
    "count",
    "all",
    "trim",
    "median",
    "ratio",
    "events",
    "length",
    "ctr",
)
#: 透视派生维度的展示顺序
_DERIVED_ORDER: dict[int, list[str]] = {
    9: ["开头", "中段", "结尾", "待分段"],
    11: ["首镜", "内部镜头", "末镜"],
    13: ["有相似片段", "未匹配"],
}


@dataclass(slots=True)
class DataFilters:
    duration: str = "all"
    scope: str = "normal"
    product_id: str = ""
    owner: str = ""
    brand: str = ""
    first_tag: str = ""
    mid_tag: str = ""
    last_tag: str = ""


@dataclass(slots=True)
class PivotOptions:
    row_dim: int = 2
    col_dim: int = 0
    mode: str = "shot"
    metric: str = "qualified"
    threshold: float = DEFAULT_THRESHOLD
    min_count: int = 1
    reviewed_only: bool = False
    where_dim: int = -1
    where_term: str = ""
    period_range: str = "all"
    from_sec: float = 0.0
    to_sec: float = 5.0
    basis: str = "pay"


def _iso_dt(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _internal_number(item_id: str) -> int:
    return 100000 + int(hashlib.sha256(item_id.encode("utf-8")).hexdigest()[:8], 16) % 900000000


def _period_text(start: str, end: str) -> str:
    if start and end:
        return start if start == end else f"{start} ~ {end}"
    return start or end or ""


async def _presign_many(keys: list[str]) -> dict[str, str]:
    unique = list(dict.fromkeys(k for k in keys if k))
    if not unique:
        return {}
    try:
        storage = get_storage()
    except Exception:  # noqa: BLE001 - 存储未配置时降级为空地址
        return {}
    semaphore = asyncio.Semaphore(16)

    async def one(key: str) -> tuple[str, str]:
        async with semaphore:
            try:
                url = await browser_media_url(key, expires_in=PRESIGN_TTL_SEC, storage=storage)
                return key, url
            except Exception:  # noqa: BLE001 - 单个签名失败不影响看板
                return key, ""

    pairs = await asyncio.gather(*(one(k) for k in unique))
    return dict(pairs)


async def _load_vocab(session: AsyncSession) -> dict[str, Any]:
    raw = await get_json(session, VOCAB_KEY)
    return pm.normalize_vocab(raw, strict=False)


def _vocab_out(vocab: dict[str, Any]) -> TeardownPerformanceVocabOut:
    return TeardownPerformanceVocabOut(
        dimensions=list(pm.DIMENSIONS),
        derived_dimensions=list(pm.DERIVED_DIMENSIONS),
        options=[list(v) for v in vocab["options"]],
        terms=pm.base_terms(vocab),
        points=list(vocab["points"]),
        speech=list(vocab["speech"]),
        version=pm.vocab_version(vocab),
        is_default=pm.is_default_vocab(vocab),
    )


def _validate_filters(filters: DataFilters) -> None:
    if filters.duration not in ("all", "short", "mid", "long"):
        raise BadRequest("时长筛选不合法")
    if filters.scope not in ("normal", "strict"):
        raise BadRequest("样本口径不合法")
    if filters.owner and filters.owner not in ("self", "competitor", "unknown"):
        raise BadRequest("素材归属筛选不合法")


def _validate_pivot(opts: PivotOptions) -> None:
    total_dims = len(pm.ALL_DIMENSIONS)
    if not 0 <= opts.row_dim < total_dims or not 0 <= opts.col_dim < total_dims:
        raise BadRequest("透视维度不合法")
    if opts.mode not in ("shot", "video"):
        raise BadRequest("透视关系不合法")
    if opts.basis != "pay":
        raise BadRequest(_BASIS_UNAVAILABLE)
    if opts.metric not in PIVOT_METRICS:
        raise BadRequest("透视指标不合法")
    if opts.min_count < 1:
        raise BadRequest("每格样本下限不能小于 1")
    ranges = ("all", "first", "last", "opening", "middle", "ending", "head3", "custom")
    if opts.period_range not in ranges:
        raise BadRequest("镜头范围不合法")
    if opts.where_dim != -1 and not 0 <= opts.where_dim < total_dims:
        raise BadRequest("限定元素维度不合法")


class TeardownPerformanceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------ 词表
    async def get_vocab(self) -> TeardownPerformanceVocabOut:
        return _vocab_out(await _load_vocab(self.session))

    async def set_vocab(
        self, actor: CurrentUser, payload: TeardownPerformanceVocabIn
    ) -> TeardownPerformanceVocabOut:
        if payload.reset:
            vocab = pm.default_vocab()
        else:
            current = await _load_vocab(self.session)
            candidate = {
                "options": payload.options if payload.options is not None else current["options"],
                "points": (
                    [p.model_dump() for p in payload.points]
                    if payload.points is not None
                    else current["points"]
                ),
                "speech": (
                    [p.model_dump() for p in payload.speech]
                    if payload.speech is not None
                    else current["speech"]
                ),
            }
            try:
                vocab = pm.normalize_vocab(candidate, strict=True)
            except ValueError as exc:
                raise BadRequest(str(exc)) from exc
        written = await set_json(
            self.session,
            VOCAB_KEY,
            vocab,
            actor=actor.id,
            detail="更新表现分析元素词表",
        )
        if not written:
            raise Conflict("词表正在被其他成员更新，请刷新重试")
        await self.session.commit()
        return _vocab_out(vocab)

    # ------------------------------------------------------------------ 数据集
    async def _dataset(self) -> dict[str, Any]:
        stamp = await _dataset_stamp(self.session)
        now = time.monotonic()
        cached = _DATASET_CACHE
        if cached["data"] is not None and cached["stamp"] == stamp and now < cached["expires"]:
            return cached["data"]
        data = await self._build_dataset()
        _DATASET_CACHE.update(stamp=stamp, expires=now + DATASET_CACHE_TTL_SEC, data=data)
        return data

    async def _build_dataset(self) -> dict[str, Any]:
        vocab = await _load_vocab(self.session)
        vocab_digest = pm.vocab_version(vocab)
        terms = pm.base_terms(vocab)
        raw_scan_meta = await get_json(self.session, SCAN_META_KEY)
        scan_meta: dict[str, Any] = raw_scan_meta if isinstance(raw_scan_meta, dict) else {}

        reports = list(
            await self.session.scalars(
                select(TeardownReport)
                .where(TeardownReport.status == "succeeded")
                .order_by(TeardownReport.created_at.asc(), TeardownReport.id.asc())
            )
        )
        latest_report: dict[str, TeardownReport] = {}
        for rep in reports:
            if isinstance(rep.result, dict) and rep.result.get("shots"):
                latest_report[rep.item_id] = rep

        items = list(
            await self.session.scalars(
                select(TeardownItem).order_by(TeardownItem.created_at.asc(), TeardownItem.id.asc())
            )
        )
        product_names = {p.id: p.name for p in await self.session.scalars(select(TeardownProduct))}
        competitor_names = {
            c.id: c.name for c in await self.session.scalars(select(TeardownCompetitor))
        }

        snapshots = list(
            await self.session.scalars(
                select(TeardownMetricSnapshot).where(TeardownMetricSnapshot.excluded == "")
            )
        )

        def snap_rank(s: TeardownMetricSnapshot) -> tuple[Any, ...]:
            return (
                s.period_end or "",
                s.period_start or "",
                _iso_dt(s.fetched_at),
                s.row_no or 0,
                s.id,
            )

        best_snapshot: dict[str, TeardownMetricSnapshot] = {}
        for snap_row in snapshots:
            prev = best_snapshot.get(snap_row.video_id)
            if prev is None or snap_rank(snap_row) > snap_rank(prev):
                best_snapshot[snap_row.video_id] = snap_row

        report_ids = [rep.id for rep in latest_report.values()]
        review_rows: list[TeardownPerformanceReview] = []
        if report_ids:
            review_rows = list(
                await self.session.scalars(
                    select(TeardownPerformanceReview)
                    .where(TeardownPerformanceReview.report_id.in_(report_ids))
                    .order_by(
                        TeardownPerformanceReview.rev.asc(),
                        TeardownPerformanceReview.created_at.asc(),
                    )
                )
            )
        review_map: dict[tuple[str, int, str], list[TeardownPerformanceReview]] = {}
        for row in review_rows:
            review_map.setdefault(
                (row.report_id, row.shot_index, row.element_version or ""), []
            ).append(row)

        entries: list[dict[str, Any]] = []
        seen_vid: set[str] = set()
        seen_file: set[str] = set()
        used_numbers: set[int] = set()
        keyframe_keys: list[str] = []
        item_playback_keys: list[str] = []
        item_by_id: dict[str, dict[str, Any]] = {}

        for item in items:
            report = latest_report.get(item.id)
            if report is None:
                continue
            result = report.result if isinstance(report.result, dict) else {}
            raw_shots = [s for s in (result.get("shots") or []) if isinstance(s, dict)]
            if not raw_shots:
                continue
            vid = (item.yyt_video_id or "").strip()
            snap = best_snapshot.get(vid) if vid else None
            metric_map = (
                snap.metrics if snap is not None and isinstance(snap.metrics, dict) else {}
            )
            cost = pm._num(metric_map.get("cost"))
            pay = pm._num(metric_map.get("pay"))
            net = pm._num(metric_map.get("net"))
            orders = pm._num(metric_map.get("orders"))
            shows = pm._num(metric_map.get("shows"))
            clicks = pm._num(metric_map.get("clicks"))
            source_label = {
                "yyt": "柚柚兔区间快照",
                "excel": "原表",
                "page": "页面快照",
            }.get(snap.source if snap is not None else "", "待匹配")
            period = ""
            if snap is not None:
                period = _period_text(snap.period_start or "", snap.period_end or "")
            if not period:
                period = item.period or ""

            duplicate = False
            if vid and vid in seen_vid:
                duplicate = True
            file_key = (item.storage_key or "").strip()
            if file_key and file_key in seen_file:
                duplicate = True
            if vid:
                seen_vid.add(vid)
            if file_key:
                seen_file.add(file_key)

            segments = [s for s in (result.get("structure_segments") or []) if isinstance(s, dict)]
            raw_segments = [
                seg
                for seg in (result.get("transcript_segments") or [])
                if isinstance(seg, dict) and str(seg.get("zh") or seg.get("original") or "").strip()
            ]

            shots: list[dict[str, Any]] = []
            for pos, raw in enumerate(raw_shots):
                tagged = pm.tag_shot(raw, vocab)
                base_values = tagged["v"]
                pm.add_terms(terms, base_values)
                try:
                    shot_index = int(raw.get("index") or pos + 1)
                except (TypeError, ValueError):
                    shot_index = pos + 1
                version = pm.element_version(
                    report_id=report.id, shot=raw, vocab_digest=vocab_digest
                )
                history_rows = review_map.get((report.id, shot_index, version), [])
                history = [
                    {
                        "rev": row.rev,
                        "values": row.values,
                        "at": _iso_dt(row.created_at),
                        "note": row.note or "",
                        "by": row.created_by or "",
                    }
                    for row in history_rows
                ]
                current_values = history_rows[-1].values if history_rows else base_values
                seg_label, seg_stage = _segment_of(raw, segments)
                names = [
                    str(tag.get("name") or tag.get("tag_id") or "")
                    for tag in (raw.get("function_tags") or [])
                    if isinstance(tag, dict)
                ]
                names = [n for n in names if n]
                keyframe_key = str(raw.get("keyframe_key") or "")
                if keyframe_key:
                    keyframe_keys.append(keyframe_key)
                shot_start = pm._num(raw.get("start_sec")) or 0.0
                shot_end = pm._num(raw.get("end_sec")) or shot_start
                speech_segments: list[dict[str, Any]] = []
                for seg in raw_segments:
                    seg_start = pm._num(seg.get("start_sec")) or 0.0
                    seg_end = max(seg_start, pm._num(seg.get("end_sec")) or seg_start)
                    mid = (seg_start + seg_end) / 2
                    if shot_start <= mid <= shot_end:
                        speech_segments.append(
                            {
                                "start_sec": seg_start,
                                "end_sec": seg_end,
                                "text": str(seg.get("zh") or seg.get("original") or "").strip(),
                            }
                        )
                shots.append(
                    {
                        "index": shot_index,
                        "start_sec": shot_start,
                        "end_sec": shot_end,
                        "segment": seg_label,
                        "function_tags": names,
                        "selling_point": str(raw.get("proven_selling_points") or ""),
                        "line": str(
                            raw.get("transcript_zh") or raw.get("transcript_original") or ""
                        ),
                        "caption": tagged["caption"],
                        "values": current_values,
                        "base": base_values,
                        "version": version,
                        "reviewed": bool(history_rows),
                        "history": history,
                        "keyframe_url": "",
                        "_keyframe_key": keyframe_key,
                        "_stage": seg_stage,
                        "_speech_segments": speech_segments,
                    }
                )

            def is_demo_shot(shot: dict[str, Any]) -> bool:
                return "实测演示" in (shot["function_tags"] or []) or "实测演示" in str(
                    shot.get("segment") or ""
                )

            mid_indices = [
                i
                for i, shot in enumerate(shots)
                if shot["_stage"] == "middle"
                or shot["segment"] == "中段"
                or "实测演示" in str(shot.get("segment") or "")
            ]

            demo = [is_demo_shot(shot) for shot in shots]
            mid_index = next(
                (i for i in mid_indices if demo[i]), mid_indices[0] if mid_indices else None
            )
            first_name = shots[0]["function_tags"][0] if shots[0]["function_tags"] else "待标注"
            last_name = shots[-1]["function_tags"][0] if shots[-1]["function_tags"] else "待标注"
            frame = [
                first_name,
                "含实测" if any(demo[i] for i in mid_indices) else "未标实测",
                last_name,
            ]

            number = _internal_number(item.id)
            while number in used_numbers:
                number += 1
            used_numbers.add(number)

            owner = (
                item.ownership_kind
                if item.ownership_kind in ("self", "competitor")
                else "unknown"
            )
            entry: dict[str, Any] = {
                "id": item.id,
                "report_id": report.id,
                "task": report.id,
                "n": number,
                "title": item.title or "",
                "vid": vid,
                "product_id": item.product_id or "",
                "product": product_names.get(item.product_id or "", ""),
                "owner": owner,
                "brand": competitor_names.get(item.competitor_id or "", ""),
                "period": period,
                "source": source_label,
                "duplicate": duplicate,
                "dur": float(item.duration_sec or 0.0),
                "cost": cost,
                "pay": pay,
                "net": net,
                "orders": orders,
                "shows": shows,
                "clicks": clicks,
                "roi": pm.roi_of({"cost": cost, "pay": pay}),
                "status": pm.status_of({"cost": cost, "pay": pay}, DEFAULT_THRESHOLD),
                "frame": frame,
                "images": [],
                "playback_url": "",
                "shots": shots,
                "report_updated_at": report.finished_at or report.updated_at,
                "_mid_index": mid_index,
                "_playback_key": item.playback_key or item.storage_key or "",
                "_cover_key": f"teardown/covers/{item.id}.jpg",
            }
            entries.append(entry)
            item_by_id[item.id] = entry
            if entry["_playback_key"]:
                item_playback_keys.append(entry["_playback_key"])

        # 相似片段对：较晚入库的一方记为重复（D-7 第三类）
        matches = list(
            await self.session.scalars(
                select(TeardownSimilarityMatch)
                .where(TeardownSimilarityMatch.scanner_version == _scanner_version())
                .order_by(
                    TeardownSimilarityMatch.score.desc(),
                    TeardownSimilarityMatch.scanned_at.desc(),
                )
            )
        )
        order_index = {entry["id"]: i for i, entry in enumerate(entries)}
        for match in matches:
            left = order_index.get(match.item_a)
            right = order_index.get(match.item_b)
            if left is None or right is None:
                continue
            later = match.item_b if left < right else match.item_a
            item_by_id[later]["duplicate"] = True

        urls = await _presign_many(keyframe_keys + item_playback_keys)
        for entry in entries:
            for shot in entry["shots"]:
                shot["keyframe_url"] = urls.get(shot.get("_keyframe_key", ""), "")
            entry["playback_url"] = urls.get(entry.get("_playback_key", ""), "")
            shots = entry["shots"]
            mid_pos = entry.get("_mid_index")
            idxs = [0, mid_pos if isinstance(mid_pos, int) else None, len(shots) - 1]
            images = []
            for idx in idxs:
                if idx is None or idx < 0 or idx >= len(shots):
                    images.append("")
                else:
                    images.append(shots[idx].get("keyframe_url") or "")
            entry["images"] = images

        reuse_entries = [
            {
                "id": match.id,
                "item_a": match.item_a,
                "item_b": match.item_b,
                "n_a": item_by_id[match.item_a]["n"],
                "n_b": item_by_id[match.item_b]["n"],
                "shot_a": match.shot_a,
                "shot_b": match.shot_b,
                "start_a": match.start_a,
                "end_a": match.end_a,
                "start_b": match.start_b,
                "end_b": match.end_b,
                "score": match.score,
            }
            for match in matches
            if match.item_a in item_by_id and match.item_b in item_by_id
        ]
        scan_info = _scan_info(scan_meta)
        return {
            "items": entries,
            "terms": terms,
            "vocab": vocab,
            "vocab_version": vocab_digest,
            "scan": scan_info,
            "reuse": reuse_entries,
        }

    # ------------------------------------------------------------------ 数据集接口
    async def get_data(
        self,
        *,
        filters: DataFilters,
        threshold: float = DEFAULT_THRESHOLD,
        basis: str = "pay",
        q: str = "",
        status: str = "all",
        by: str = "frame",
        min_sample: int = 1,
        page: int = 1,
        page_size: int = 100,
    ) -> TeardownPerformanceDataOut:
        _validate_filters(filters)
        if by not in ("frame", "start", "mid", "end"):
            raise BadRequest("排行分组方式不合法")
        if status not in ("all", "pass", "fail", "pending"):
            raise BadRequest("达标筛选不合法")
        if basis != "pay":
            raise BadRequest(_BASIS_UNAVAILABLE)
        if min_sample < 1:
            raise BadRequest("分组样本下限不能小于 1")
        dataset = await self._dataset()
        all_items: list[dict[str, Any]] = dataset["items"]
        visible = [dict(item) for item in _visible(all_items, filters)]
        for item in visible:
            item["status"] = pm.status_of(item, threshold, basis)
            item["roi"] = pm.roi_of(item, basis)

        stats = pm.aggregate(visible, threshold=threshold, basis=basis)
        groups_map: dict[str, list[dict[str, Any]]] = {}
        for item in visible:
            for key in pm.group_keys(item, by):
                groups_map.setdefault(key, []).append(item)
        groups: list[dict[str, Any]] = []
        for key, rows in groups_map.items():
            if len(rows) < min_sample:
                continue
            agg = pm.aggregate(rows, threshold=threshold, basis=basis)
            frame = key.split("|") if by == "frame" else [key]
            big_item = next((x for x in rows if x["id"] == agg.get("big_id")), None)
            groups.append(
                {
                    "key": key,
                    "frame": frame,
                    **agg,
                    "big_images": list(big_item["images"]) if big_item is not None else [],
                }
            )
        groups.sort(
            key=lambda g: (
                -(g["qualified"] if g["qualified"] is not None else -1.0),
                -(g["cost"] if g["cost"] is not None else -1.0),
                g["key"],
            )
        )

        needle = q.strip().lower()
        filtered: list[dict[str, Any]] = []
        for item in visible:
            if status != "all" and item["status"] != status:
                continue
            if needle and needle not in _search_text(item):
                continue
            filtered.append(item)
        filtered.sort(
            key=lambda x: (
                0 if x["cost"] is not None else 1,
                -(x["cost"] if x["cost"] is not None else 0.0),
                x["n"],
            )
        )
        total = len(filtered)
        start = (page - 1) * page_size
        page_items = filtered[start : start + page_size]

        # 底线-达标消耗曲线（围绕当前阈值 ±1.5，步进 0.05）与底线 +0.1 预览，
        # 供总览图与阈值复盘使用。窗口跟着阈值走：阈值调高后曲线不会把当前值甩在外面。
        curve_points: list[dict[str, Any]] = []
        curve_seen: set[float] = set()
        low_step = max(1, int(round((threshold - 1.5) / 0.05)))
        high_step = int(round((threshold + 1.5) / 0.05))
        for raw_step in range(low_step, high_step + 1):
            point = round(raw_step * 0.05, 2)
            curve_seen.add(point)
            qualified_point = sum(
                float(x["cost"])
                for x in visible
                if x["cost"] is not None and pm.pass_of(x, point, basis) is True
            )
            curve_points.append({"threshold": point, "qualified": qualified_point})
        if threshold not in curve_seen:
            qualified_now = sum(
                float(x["cost"])
                for x in visible
                if x["cost"] is not None and pm.pass_of(x, threshold, basis) is True
            )
            curve_points.append({"threshold": threshold, "qualified": qualified_now})
            curve_points.sort(key=lambda p: p["threshold"])
        next_threshold = round(threshold + 0.1, 2)
        next_qualified = sum(
            float(x["cost"])
            for x in visible
            if x["cost"] is not None and pm.pass_of(x, next_threshold, basis) is True
        )
        lost = [
            x
            for x in visible
            if pm.pass_of(x, threshold, basis) is True
            and pm.pass_of(x, next_threshold, basis) is not True
        ]
        lost.sort(key=lambda x: -(x["cost"] if x["cost"] is not None else 0.0))
        outlook = {
            "threshold": next_threshold,
            "qualified": next_qualified,
            "loss": max(0.0, (stats["qualified"] or 0.0) - next_qualified),
            "count": len(lost),
            "items": [
                {
                    "item_id": x["id"],
                    "report_id": x["report_id"],
                    "n": x["n"],
                    "title": x["title"],
                    "vid": x["vid"],
                    "product": x["product"],
                    "owner": x["owner"],
                    "brand": x["brand"],
                    "dur": x["dur"],
                    "cost": x["cost"],
                    "pay": x["pay"],
                    "net": x["net"],
                    "shows": x["shows"],
                    "clicks": x["clicks"],
                    "roi": x["roi"],
                    "status": x["status"],
                    "frame": list(x["frame"]),
                    "images": list(x["images"]),
                    "shot_count": len(x["shots"]),
                }
                for x in lost[:100]
            ],
        }

        facets = _facets(all_items)
        scan = dataset["scan"]
        return TeardownPerformanceDataOut(
            version=PERFORMANCE_VERSION,
            generated_at=utcnow(),
            vocab_version=dataset["vocab_version"],
            dimensions=list(pm.DIMENSIONS),
            terms=dataset["terms"],
            threshold=threshold,
            basis=basis,
            stats=TeardownPerformanceStatsOut.model_validate(stats),
            groups=[TeardownPerformanceGroupOut.model_validate(g) for g in groups],
            curve=[TeardownPerformanceCurvePointOut.model_validate(p) for p in curve_points],
            outlook=TeardownPerformanceOutlookOut.model_validate(outlook),
            items=[TeardownPerformanceItemOut.model_validate(x) for x in page_items],
            total=total,
            page=page,
            page_size=page_size,
            facets=TeardownPerformanceFacetsOut.model_validate(facets),
            scanned=bool(scan.get("scanned")),
            scanner_version=str(scan.get("scanner_version") or ""),
            scanned_at=scan.get("scanned_at"),
            notices=[
                "历史消耗按单片 ROI 筛选，不能用于预测新增预算的回报。",
                "未匹配投放数据的素材不计入达标率分母；格间可能重叠，勿相加。",
            ],
        )

    # ------------------------------------------------------------------ 元素透视
    async def get_pivot(
        self,
        *,
        filters: DataFilters,
        opts: PivotOptions,
    ) -> TeardownPerformancePivotOut:
        _validate_filters(filters)
        _validate_pivot(opts)
        dataset = await self._dataset()
        result = _build_pivot(dataset, filters, opts, with_refs=False)
        return TeardownPerformancePivotOut(
            dimensions=list(pm.ALL_DIMENSIONS),
            row_dim=opts.row_dim,
            col_dim=opts.col_dim,
            row_name=pm.ALL_DIMENSIONS[opts.row_dim],
            col_name=pm.ALL_DIMENSIONS[opts.col_dim],
            threshold=opts.threshold,
            basis=opts.basis,
            mode=opts.mode,
            metric=opts.metric,
            min_count=opts.min_count,
            period_range=opts.period_range,
            rows=result["rows"],
            cols=result["cols"],
            cells=[TeardownPerformancePivotCellOut.model_validate(c) for c in result["cells"]],
            row_totals=[
                TeardownPerformancePivotCellOut.model_validate(c) for c in result["row_totals"]
            ],
            dim_terms=result["dim_terms"],
            total_shots=result["total_shots"],
            seen=result["seen"],
            review_count=result["review_count"],
        )

    async def get_pivot_detail(
        self,
        *,
        filters: DataFilters,
        opts: PivotOptions,
        row_value: str,
        col_value: str,
        limit: int = 0,
    ) -> TeardownPerformancePivotDetailOut:
        _validate_filters(filters)
        _validate_pivot(opts)
        dataset = await self._dataset()
        result = _build_pivot(dataset, filters, opts, with_refs=True)
        cell = next(
            (c for c in result["cells"] if c["r"] == row_value and c["c"] == col_value),
            None,
        )
        if cell is None:
            cell = next(
                (
                    c
                    for c in result["row_totals"]
                    if c["r"] == row_value and c["c"] == col_value
                ),
                None,
            )
        if cell is None:
            raise NotFound("该组合当前没有样本")
        hits: list[TeardownPerformancePivotHitOut] = []
        for ref in cell["refs"].values():
            item = ref["item"]
            matched_shots: list[dict[str, Any]] = []
            for pos in sorted(ref["shots"].keys()):
                if 0 <= pos < len(item["shots"]):
                    matched_shots.append(item["shots"][pos])
            hits.append(
                TeardownPerformancePivotHitOut(
                    item_id=item["id"],
                    report_id=item["report_id"],
                    n=item["n"],
                    title=item["title"],
                    vid=item["vid"],
                    product=item["product"],
                    owner=item["owner"],
                    brand=item["brand"],
                    dur=item["dur"],
                    cost=item["cost"],
                    pay=item["pay"],
                    roi=pm.roi_of(item, opts.basis),
                    status=pm.status_of(item, opts.threshold, opts.basis),
                    playback_url=item["playback_url"],
                    images=list(item["images"]),
                    shots=[TeardownPerformanceShotOut.model_validate(s) for s in matched_shots],
                )
            )
        hits.sort(
            key=lambda h: (
                0 if h.cost is not None else 1,
                -(h.cost if h.cost is not None else 0.0),
                h.n,
            )
        )
        if limit > 0:
            hits = hits[:limit]
        return TeardownPerformancePivotDetailOut(
            r=row_value,
            c=col_value,
            metrics=TeardownPerformanceStatsOut.model_validate(cell["metrics"]),
            events=cell["events"],
            length=cell["length"],
            items=hits,
        )

    # ------------------------------------------------------------------ 复用对照
    async def get_reuse(
        self, *, filters: DataFilters | None = None, basis: str = "pay"
    ) -> TeardownPerformanceReuseListOut:
        if basis != "pay":
            raise BadRequest(_BASIS_UNAVAILABLE)
        dataset = await self._dataset()
        scan = dataset["scan"]
        entries = {entry["id"]: entry for entry in dataset["items"]}
        if filters is not None:
            visible_ids = {entry["id"] for entry in _visible(dataset["items"], filters)}
            entries = {
                item_id: entry
                for item_id, entry in entries.items()
                if item_id in visible_ids
            }
        rows = list(
            await self.session.scalars(
                select(TeardownSimilarityMatch)
                .where(TeardownSimilarityMatch.scanner_version == _scanner_version())
                .order_by(
                    TeardownSimilarityMatch.score.desc(),
                    TeardownSimilarityMatch.scanned_at.desc(),
                )
                .limit(500)
            )
        )

        def side(entry: dict[str, Any]) -> TeardownPerformanceReuseSideOut:
            return TeardownPerformanceReuseSideOut(
                item_id=entry["id"],
                report_id=entry["report_id"],
                n=entry["n"],
                title=entry["title"],
                vid=entry["vid"],
                dur=entry["dur"],
                cost=entry["cost"],
                pay=entry["pay"],
                roi=pm.roi_of(entry, basis),
                playback_url=entry["playback_url"],
                cover=entry["images"][0] if entry["images"] else "",
            )

        out: list[TeardownPerformanceReuseOut] = []
        for row in rows:
            a = entries.get(row.item_a)
            b = entries.get(row.item_b)
            if a is None or b is None:
                continue
            out.append(
                TeardownPerformanceReuseOut(
                    id=row.id,
                    a=side(a),
                    b=side(b),
                    shot_a=row.shot_a,
                    shot_b=row.shot_b,
                    start_a=row.start_a,
                    end_a=row.end_a,
                    start_b=row.start_b,
                    end_b=row.end_b,
                    score=row.score,
                    scanner_version=row.scanner_version,
                    scanned_at=row.scanned_at,
                    evidence=dict(row.evidence or {}),
                )
            )
        return TeardownPerformanceReuseListOut(
            scanned=bool(scan.get("scanned")),
            scanner_version=str(scan.get("scanner_version") or _scanner_version()),
            scanned_at=scan.get("scanned_at"),
            items=out,
            total=len(out),
        )

    async def get_group_detail(
        self,
        *,
        filters: DataFilters,
        by: str,
        key: str,
        threshold: float = DEFAULT_THRESHOLD,
        basis: str = "pay",
    ) -> TeardownPerformanceGroupDetailOut:
        _validate_filters(filters)
        if by not in ("frame", "start", "mid", "end"):
            raise BadRequest("排行分组方式不合法")
        if basis != "pay":
            raise BadRequest(_BASIS_UNAVAILABLE)
        dataset = await self._dataset()
        visible = [dict(item) for item in _visible(dataset["items"], filters)]
        for item in visible:
            item["status"] = pm.status_of(item, threshold, basis)
            item["roi"] = pm.roi_of(item, basis)
        rows = [item for item in visible if key in pm.group_keys(item, by)]
        rows.sort(
            key=lambda x: (
                0 if x["cost"] is not None else 1,
                -(x["cost"] if x["cost"] is not None else 0.0),
                x["n"],
            )
        )
        agg = pm.aggregate(rows, threshold=threshold, basis=basis)
        frame = key.split("|") if by == "frame" else [key]
        return TeardownPerformanceGroupDetailOut(
            key=key,
            frame=frame,
            stats=TeardownPerformanceStatsOut.model_validate(agg),
            items=[TeardownPerformanceItemOut.model_validate(x) for x in rows[:200]],
        )

    async def get_item(
        self,
        *,
        item_id: str,
        threshold: float = DEFAULT_THRESHOLD,
        basis: str = "pay",
    ) -> TeardownPerformanceItemOut:
        if basis != "pay":
            raise BadRequest(_BASIS_UNAVAILABLE)
        dataset = await self._dataset()
        item = next((x for x in dataset["items"] if x["id"] == item_id), None)
        if item is None:
            raise NotFound("素材不存在或拆解尚未完成")
        row = dict(item)
        row["status"] = pm.status_of(row, threshold, basis)
        row["roi"] = pm.roi_of(row, basis)
        return TeardownPerformanceItemOut.model_validate(row)

    # ------------------------------------------------------------------ 元素复核
    async def create_review(
        self, actor: CurrentUser, payload: TeardownPerformanceReviewIn
    ) -> TeardownPerformanceReviewOut:
        dataset = await self._dataset()
        item = next(
            (x for x in dataset["items"] if x["report_id"] == payload.report_id), None
        )
        if item is None:
            raise NotFound("报告不存在或尚未完成拆解")
        shot = next((s for s in item["shots"] if s["index"] == payload.shot_index), None)
        if shot is None:
            raise BadRequest("素材或镜头不匹配")
        if payload.version != shot["version"]:
            raise BadRequest("镜头版本已变化，请刷新")
        try:
            validated = pm.validate_review_values(payload.values, dataset["terms"])
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        conditions = (
            TeardownPerformanceReview.report_id == payload.report_id,
            TeardownPerformanceReview.shot_index == payload.shot_index,
            TeardownPerformanceReview.element_version == shot["version"],
        )
        latest = int(
            await self.session.scalar(
                select(func.max(TeardownPerformanceReview.rev)).where(*conditions)
            )
            or 0
        )
        if latest != payload.rev:
            raise Conflict("其他成员已更新此镜头，请刷新后再复核")
        row = TeardownPerformanceReview(
            id=uuid.uuid4().hex,
            report_id=payload.report_id,
            shot_index=payload.shot_index,
            element_version=shot["version"],
            rev=payload.rev + 1,
            values=validated,
            note=payload.note.strip(),
            created_by=actor.id,
        )
        self.session.add(row)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise Conflict("其他成员已更新此镜头，请刷新后再复核") from exc
        await self.session.refresh(row)
        return TeardownPerformanceReviewOut(
            id=row.id,
            report_id=row.report_id,
            shot_index=row.shot_index,
            element_version=row.element_version,
            rev=row.rev,
            values=list(row.values or []),
            note=row.note or "",
            created_by=row.created_by or "",
            created_at=row.created_at,
        )

    async def list_reviews(
        self, *, report_id: str, shot_index: int, version: str = ""
    ) -> TeardownPerformanceReviewListOut:
        report = await self.session.get(TeardownReport, report_id)
        if report is None:
            raise NotFound("报告不存在")
        conditions = [
            TeardownPerformanceReview.report_id == report_id,
            TeardownPerformanceReview.shot_index == shot_index,
        ]
        if version.strip():
            conditions.append(TeardownPerformanceReview.element_version == version.strip())
        rows = list(
            await self.session.scalars(
                select(TeardownPerformanceReview)
                .where(*conditions)
                .order_by(TeardownPerformanceReview.rev.asc())
                .limit(200)
            )
        )
        return TeardownPerformanceReviewListOut(
            items=[
                TeardownPerformanceReviewOut(
                    id=row.id,
                    report_id=row.report_id,
                    shot_index=row.shot_index,
                    element_version=row.element_version,
                    rev=row.rev,
                    values=list(row.values or []),
                    note=row.note or "",
                    created_by=row.created_by or "",
                    created_at=row.created_at,
                )
                for row in rows
            ],
            latest_rev=max((row.rev for row in rows), default=0),
        )

    # ------------------------------------------------------------------ 数据口径
    @staticmethod
    def methodology() -> TeardownPerformanceMethodologyOut:
        from modules.teardown import similarity
        from modules.teardown.metrics import DEFERRED_METRICS
        from modules.teardown.schema import TeardownDeferredMetricOut

        sections = [
            {
                "key": "pass",
                "title": "达标口径",
                "body": (
                    "ROI = 成交金额 ÷ 消耗（消耗 > 0 且金额存在才算有效）；"
                    "达标 = 成交金额 ≥ ROI 底线 × 消耗。单片达标率 = 达标数 ÷ 有效片数；"
                    "达标消耗只合计过线单片；整组 ROI 含未达标素材；"
                    "去头部 ROI 剔除组内消耗最高的一条后重算；"
                    "最大达标单片占比 = 最大达标片消耗 ÷ 达标消耗。"
                ),
            },
            {
                "key": "denominator",
                "title": "分母与样本",
                "body": (
                    "未匹配投放数据的素材不进达标率分母；有消耗且 ROI 可算的素材进入分母。"
                    "按最新成功拆解报告去重（同一条创意多份报告只算一次）。"
                ),
            },
            {
                "key": "filter",
                "title": "筛选与排行",
                "body": (
                    "时长三档：25 秒以下 / 25–40 秒 / 40 秒以上；"
                    "结构条件按首镜、中段是否含「实测演示」、末镜功能标签固定；"
                    "排行按框架组合或首镜/中段/末镜分组，样本量下限可调；"
                    "格间可能重叠，不能相加。"
                ),
            },
            {
                "key": "duplicate",
                "title": "严格样本与重复",
                "body": (
                    "重复判定三类合并：同一投放 video_id 多次入库、同一文件对象、"
                    "相似片段对中较晚入库的一方；标准样本保留，严格样本剔除重复。"
                ),
            },
            {
                "key": "elements",
                "title": "元素抽取与复核",
                "body": (
                    "九维元素：出镜主体 / 拍摄场景 / 展示动作 / 卖点 / 口播讲法 / "
                    "景别 / 运镜 / 画面文字 / 人物细分。新报告优先使用视觉模型输出的结构化 "
                    "elements（主体 / 场景 / 动作 / 人物细分），其余维度与旧报告由镜头字段、"
                    "卖点举证、口播与画面文字按关键词规则映射；无法判断记「待确认」。"
                    "元素词表（选项与关键词）可配置，默认值对齐 tang-studio 雨范实例。"
                    "复核单独存版本（不改报告正文），按镜头证据摘要 + 词表版本隔离；"
                    "卖点与口播可多选，未知 / 其他只能单选。"
                ),
            },
            {
                "key": "similarity",
                "title": "相似片段（近似扫描）",
                "body": (
                    "tang-studio 源码包未包含相似片段扫描器（仅读取 element_index.json 的 "
                    "matches 展示「每秒 6 帧、约 1.5 秒以上连续相似」），本工作台先用现有"
                    "镜头关键帧（dHash 感知哈希）+ 口播文本 / 画面文字（二元组 Jaccard）"
                    "做近似扫描，连续相似镜头合并为区间；阈值与版本写入结果，"
                    "未扫描不推断。"
                ),
            },
            {
                "key": "sources",
                "title": "投放数据来源与统计区间",
                "body": (
                    "主路为柚柚兔素材接口拉取的快照，Excel 导入为兜底；同一视频多条观察行"
                    "分别保留不累加，看板取区间最新一条。统计区间随导入 / 拉取时填写。"
                    "Excel 导入模板可在「投放数据」入口下载。"
                ),
            },
        ]
        formulas = [
            {"key": "roi", "label": "ROI", "formula": "成交金额 ÷ 消耗（消耗 > 0）"},
            {"key": "pass", "label": "达标", "formula": "成交金额 ≥ 底线 × 消耗"},
            {"key": "hit", "label": "单片达标率", "formula": "达标数 ÷ 有效片数"},
            {
                "key": "weighted",
                "label": "达标组 ROI",
                "formula": "达标片成交金额合计 ÷ 达标片消耗合计",
            },
            {"key": "all", "label": "整组 ROI", "formula": "全组成交金额 ÷ 全组消耗"},
            {
                "key": "trim",
                "label": "去头部 ROI",
                "formula": "剔除消耗最高一条后的成交金额 ÷ 消耗",
            },
            {
            "key": "ratio",
            "label": "最大达标单片占比",
            "formula": "最大达标片消耗 ÷ 达标消耗",
        },
            {"key": "median", "label": "单片消耗中位数", "formula": "组内各片消耗的中位数"},
        ]
        return TeardownPerformanceMethodologyOut(
            version=PERFORMANCE_VERSION,
            title="表现分析口径",
            sections=sections,
            formulas=formulas,
            disclaimer=(
                "历史消耗按单片 ROI 筛选，不能用于预测新增预算的回报；"
                "格间可能重叠不可相加，数据仅供复盘参考。"
            ),
            deferred=[
                TeardownDeferredMetricOut.model_validate(item) for item in DEFERRED_METRICS
            ],
            params={
                "default_threshold": DEFAULT_THRESHOLD,
                "threshold_step": 0.05,
                "durations": {"short": "<25s", "mid": "25–40s", "long": ">40s"},
                "scan": {
                    "visual_max_distance": similarity.VISUAL_MAX_DISTANCE,
                    "text_min_similarity": similarity.TEXT_MIN_SIMILARITY,
                    "min_duration_sec": similarity.MIN_MATCH_DURATION,
                    "scanner_version": similarity.CURRENT_SCANNER_VERSION,
                    "method": "keyframe_dhash + transcript_bigram",
                },
            },
        )


# --------------------------------------------------------------------------- #
# 过滤 / 分面 / 透视
# --------------------------------------------------------------------------- #
def _visible(items: list[dict[str, Any]], filters: DataFilters) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    product_id = filters.product_id.strip()
    for item in items:
        if product_id:
            if product_id == "__none__":
                if item["product_id"]:
                    continue
            elif (item["product_id"] or "") != product_id:
                continue
        if filters.owner and item["owner"] != filters.owner:
            continue
        if filters.brand and item["brand"] != filters.brand:
            continue
        if filters.scope == "strict" and item["duplicate"]:
            continue
        dur = float(item["dur"] or 0.0)
        if filters.duration == "short" and not dur < 25:
            continue
        if filters.duration == "mid" and not 25 <= dur <= 40:
            continue
        if filters.duration == "long" and not dur > 40:
            continue
        frame = item.get("frame") or ["待标注", "未标实测", "待标注"]
        if filters.first_tag and frame[0] != filters.first_tag:
            continue
        if filters.mid_tag and frame[1] != filters.mid_tag:
            continue
        if filters.last_tag and frame[2] != filters.last_tag:
            continue
        out.append(item)
    return out


def _search_text(item: dict[str, Any]) -> str:
    parts: list[str] = [
        str(item.get("title") or ""),
        str(item.get("vid") or ""),
        *[str(v) for v in (item.get("frame") or [])],
        str(item.get("product") or ""),
        str(item.get("brand") or ""),
        str(item.get("period") or ""),
    ]
    for shot in item.get("shots") or []:
        parts.append(str(shot.get("selling_point") or ""))
        parts.append(str(shot.get("line") or ""))
        parts.append(str(shot.get("segment") or ""))
        parts.extend(str(v) for v in (shot.get("function_tags") or []))
    return " ".join(p for p in parts if p).lower()


def _facets(items: list[dict[str, Any]]) -> dict[str, Any]:
    products: dict[str, str] = {}
    brands: set[str] = set()
    owners: set[str] = set()
    first: set[str] = set()
    mid: set[str] = set()
    last: set[str] = set()
    periods: set[str] = set()
    sources: set[str] = set()
    for item in items:
        pid = item.get("product_id") or ""
        products[pid] = item.get("product") or "未关联产品"
        if item.get("brand"):
            brands.add(str(item["brand"]))
        owners.add(str(item.get("owner") or "unknown"))
        frame = item.get("frame") or ["", "", ""]
        if len(frame) >= 3:
            first.add(str(frame[0]))
            mid.add(str(frame[1]))
            last.add(str(frame[2]))
        if item.get("period"):
            periods.add(str(item["period"]))
        if item.get("source") and item.get("source") != "待匹配":
            sources.add(str(item["source"]))
    product_list = [
        {"id": pid, "name": name} for pid, name in sorted(products.items(), key=lambda kv: kv[1])
    ]
    return {
        "products": product_list,
        "brands": sorted(brands),
        "owners": sorted(owners),
        "first_tags": sorted(first),
        "mid_tags": sorted(mid),
        "last_tags": sorted(last),
        "periods": sorted(periods),
        "sources": sorted(sources),
    }


def _shot_values(
    shot: dict[str, Any],
    pos: int,
    total: int,
    *,
    vocab: Mapping[str, Any] | None = None,
    window: tuple[float, float] | None = None,
) -> list[list[str]]:
    raw_values = shot.get("values") or []
    dims: list[list[str]] = []
    for i in range(9):
        value = raw_values[i] if i < len(raw_values) else ""
        if isinstance(value, list):
            dims.append([str(v) for v in value if isinstance(v, str) and v])
        elif isinstance(value, str) and value:
            dims.append([value])
        else:
            dims.append([])
    segment = str(shot.get("segment") or "待分段")
    tags = [str(t) for t in (shot.get("function_tags") or []) if t] or ["待标注"]
    if total == 1:
        position = ["首镜", "末镜"]
    elif pos == 0:
        position = ["首镜"]
    elif pos == total - 1:
        position = ["末镜"]
    else:
        position = ["内部镜头"]
    line = str(shot.get("line") or "").strip()
    start = float(shot.get("start_sec") or 0.0)
    end = float(shot.get("end_sec") or start)
    speaking = line
    if window is not None and (window[0] > start + 0.001 or window[1] < end - 0.001):
        pieces = [
            str(seg.get("text") or "").strip()
            for seg in (shot.get("_speech_segments") or [])
            if isinstance(seg, Mapping)
            and float(seg.get("end_sec") or 0.0) > window[0]
            and float(seg.get("start_sec") or 0.0) < window[1]
            and str(seg.get("text") or "").strip()
        ]
        if pieces:
            speaking = " ".join(pieces)
        if vocab is not None:
            dims[4] = pm.match_speech(vocab, speaking)
    subject = dims[0][0] if dims[0] else ""
    action = dims[2][0] if dims[2] else ""
    text_dim = dims[7][0] if dims[7] else ""
    if speaking:
        form = "真人出镜有口播" if subject == "成人出镜" and action == "真人讲述" else "画面配口播"
    else:
        form = "画面文字为主" if text_dim == "有画面文字" else "无口播记录"
    return dims + [[segment], tags, position, [form]]


def _window(
    shot: dict[str, Any], pos: int, total: int, opts: PivotOptions
) -> tuple[float, float] | None:
    start = float(shot.get("start_sec") or 0.0)
    end = float(shot.get("end_sec") or 0.0)
    pr = opts.period_range
    if pr == "first" and pos != 0:
        return None
    if pr == "last" and pos != total - 1:
        return None
    if pr in ("opening", "middle", "ending"):
        want = {"opening": "开头", "middle": "中段", "ending": "结尾"}[pr]
        stage = {"opening": "opening", "middle": "middle", "ending": "ending"}[pr]
        if shot.get("segment") != want and shot.get("_stage") != stage:
            return None
    if pr == "head3":
        end = min(end, 3.0)
    elif pr == "custom":
        start = max(start, float(opts.from_sec))
        end = min(end, float(opts.to_sec))
    if end <= start:
        return None
    return start, end


def _build_pivot(
    dataset: dict[str, Any],
    filters: DataFilters,
    opts: PivotOptions,
    *,
    with_refs: bool,
) -> dict[str, Any]:
    visible = _visible(dataset["items"], filters)
    item_by_id = {x["id"]: x for x in visible}
    visible_ids = set(item_by_id)
    reuse_all = [
        row
        for row in (dataset.get("reuse") or [])
        if row.get("item_a") in visible_ids and row.get("item_b") in visible_ids
    ]
    pair_labels = {
        idx: f"{idx + 1:02d} · {row['n_a']} ↔ {row['n_b']}"
        for idx, row in enumerate(reuse_all)
    }
    timed_matches: dict[tuple[str, int], list[int]] = {}
    for idx, row in enumerate(reuse_all):
        for item_id, start_key, end_key in (
            (row["item_a"], "start_a", "end_a"),
            (row["item_b"], "start_b", "end_b"),
        ):
            item = item_by_id.get(item_id)
            if item is None:
                continue
            m_start = float(row.get(start_key) or 0.0)
            m_end = float(row.get(end_key) or 0.0)
            for pos, shot in enumerate(item.get("shots") or []):
                s_start = float(shot.get("start_sec") or 0.0)
                s_end = float(shot.get("end_sec") or s_start)
                if min(s_end, m_end) - max(s_start, m_start) >= 0.25:
                    timed_matches.setdefault((item_id, pos), []).append(idx)
    cells: dict[tuple[str, str], dict[str, Any]] = {}
    selected_by_item: dict[str, list[tuple[int, dict[str, Any], list[list[str]]]]] = {}
    row_refs: dict[str, dict[str, dict[str, Any]]] = {}
    total_shots = 0
    review_count = 0

    def shot_entry(
        pos: int, window: tuple[float, float], values: list[list[str]]
    ) -> dict[str, Any]:
        return {
            "pos": pos,
            "time": [window[0], window[1]],
            "len": window[1] - window[0],
            "values": values,
        }

    for item in visible:
        shots = item.get("shots") or []
        total = len(shots)
        selected: list[tuple[int, dict[str, Any], list[list[str]]]] = []
        row_map: dict[str, dict[int, dict[str, Any]]] = {}
        col_map: dict[str, dict[int, dict[str, Any]]] = {}
        for pos, shot in enumerate(shots):
            window = _window(shot, pos, total, opts)
            if window is None:
                continue
            if opts.reviewed_only and not shot.get("history"):
                continue
            values = _shot_values(
                shot, pos, total, vocab=dataset["vocab"], window=window
            )
            pairs = timed_matches.get((item["id"], pos), [])
            values.append(["有相似片段"] if pairs else ["未匹配"])
            values.append([pair_labels[idx] for idx in pairs])
            if not values[opts.row_dim] or not values[opts.col_dim]:
                continue
            if (
                opts.where_dim >= 0
                and opts.where_term
                and opts.where_term not in values[opts.where_dim]
            ):
                continue
            entry = shot_entry(pos, window, values)
            selected.append((pos, entry, values))
            total_shots += 1
            if shot.get("history"):
                review_count += 1
            for r in values[opts.row_dim]:
                row_ref = row_refs.setdefault(r, {}).setdefault(
                    item["id"], {"item": item, "shots": {}}
                )
                row_ref["shots"][pos] = entry
                if opts.mode == "video":
                    row_map.setdefault(r, {})[pos] = entry
            if opts.mode == "video":
                for c in values[opts.col_dim]:
                    col_map.setdefault(c, {})[pos] = entry
            if opts.mode == "shot":
                for r in values[opts.row_dim]:
                    for c in values[opts.col_dim]:
                        cell = cells.setdefault((r, c), {"r": r, "c": c, "refs": {}})
                        ref = cell["refs"].setdefault(item["id"], {"item": item, "shots": {}})
                        ref["shots"][pos] = entry
        if not selected:
            continue
        selected_by_item[item["id"]] = selected
        if opts.mode == "video":
            for r, r_shots in row_map.items():
                for c, c_shots in col_map.items():
                    cell = cells.setdefault((r, c), {"r": r, "c": c, "refs": {}})
                    merged = {**c_shots, **r_shots}
                    ref = cell["refs"].setdefault(item["id"], {"item": item, "shots": {}})
                    ref["shots"].update(merged)

    # 过滤样本量下限并完成聚合
    finished: dict[tuple[str, str], dict[str, Any]] = {}
    for key, cell in cells.items():
        refs: dict[str, dict[str, Any]] = cell["refs"]
        if len(refs) < opts.min_count:
            continue
        items_rows = [ref["item"] for ref in refs.values()]
        agg = pm.aggregate(items_rows, threshold=opts.threshold, basis=opts.basis)
        shot_records = [entry for ref in refs.values() for entry in ref["shots"].values()]
        finished[key] = {
            "r": cell["r"],
            "c": cell["c"],
            "events": len(shot_records),
            "length": sum(float(e["len"]) for e in shot_records),
            "item_ids": [ref["item"]["id"] for ref in refs.values()],
            "metrics": agg,
            "refs": refs,
        }

    def metric_value(cell: dict[str, Any]) -> float:
        metric = opts.metric
        if metric == "events":
            return float(cell["events"])
        if metric == "length":
            return float(cell["length"])
        value = cell["metrics"].get(metric)
        return float(value) if value is not None else -1.0

    ordered_cells = sorted(
        finished.values(),
        key=lambda c: (
            -metric_value(c),
            -(c["metrics"].get("qualified") if c["metrics"].get("qualified") is not None else -1.0),
            -(c["metrics"].get("count") or 0),
            c["r"],
            c["c"],
        ),
    )
    rows = list(dict.fromkeys(c["r"] for c in ordered_cells))
    cols = list(dict.fromkeys(c["c"] for c in ordered_cells))
    canonical: list[str] = []
    if opts.col_dim < 9:
        canonical = list(dataset["terms"][opts.col_dim])
    elif opts.col_dim in _DERIVED_ORDER:
        canonical = list(_DERIVED_ORDER[opts.col_dim])
    if canonical:
        order = {value: idx for idx, value in enumerate(canonical)}
        col_position = {value: idx for idx, value in enumerate(cols)}
        cols.sort(key=lambda value: (order.get(value, len(order)), col_position.get(value, 0)))

    row_totals: list[dict[str, Any]] = []
    for r in rows:
        total_refs = row_refs.get(r) or {}
        if not total_refs:
            continue
        agg = pm.aggregate(
            [ref["item"] for ref in total_refs.values()],
            threshold=opts.threshold,
            basis=opts.basis,
        )
        shot_records = [entry for ref in total_refs.values() for entry in ref["shots"].values()]
        row_totals.append(
            {
                "r": r,
                "c": "全部" + pm.ALL_DIMENSIONS[opts.col_dim],
                "events": len(shot_records),
                "length": sum(float(e["len"]) for e in shot_records),
                "item_ids": [ref["item"]["id"] for ref in total_refs.values()],
                "metrics": agg,
                "refs": total_refs,
            }
        )

    dim_terms: list[list[str]] = [
        list(dataset["terms"][i]) if i < len(dataset["terms"]) else []
        for i in range(len(pm.ALL_DIMENSIONS))
    ]
    dim_seen = [set(values) for values in dim_terms]
    for selected in selected_by_item.values():
        for _pos, _entry, values in selected:
            for dim, vals in enumerate(values):
                if dim >= len(dim_terms):
                    continue
                for val in vals:
                    if val and val not in dim_seen[dim]:
                        dim_seen[dim].add(val)
                        dim_terms[dim].append(val)
    return {
        "rows": rows,
        "cols": cols,
        "cells": ordered_cells,
        "row_totals": row_totals,
        "dim_terms": dim_terms,
        "total_shots": total_shots,
        "seen": len(selected_by_item),
        "review_count": review_count,
    }


async def _dataset_stamp(session: AsyncSession) -> tuple[Any, ...]:
    """数据集缓存版本键：各来源表行数 + 最新更新时间 + 词表/扫描元信息版本。"""

    parts: list[Any] = []
    for model in (
        TeardownItem,
        TeardownReport,
        TeardownProduct,
        TeardownCompetitor,
        TeardownMetricSnapshot,
        TeardownPerformanceReview,
        TeardownSimilarityMatch,
    ):
        count, latest = (
            await session.execute(select(func.count(), func.max(model.updated_at)))
        ).one()
        parts.append((int(count or 0), latest.isoformat() if latest else ""))
    meta_rows = (
        await session.execute(
            select(AppMeta.key, AppMeta.version).where(
                AppMeta.key.in_((VOCAB_KEY, SCAN_META_KEY))
            )
        )
    ).all()
    parts.append(tuple(sorted((str(key), int(version)) for key, version in meta_rows)))
    return tuple(parts)


def _segment_of(shot: dict[str, Any], segments: list[dict[str, Any]]) -> tuple[str, str]:
    """按镜头中点落在哪个结构段落取段落名与阶段；旧结果按 segment_index 兜底。"""

    if not segments:
        return "", ""
    start = pm._num(shot.get("start_sec")) or 0.0
    end = pm._num(shot.get("end_sec")) or start
    mid = (start + end) / 2
    for seg in segments:
        s_start = pm._num(seg.get("start_sec")) or 0.0
        s_end = pm._num(seg.get("end_sec")) or 0.0
        if s_start <= mid < s_end or (s_end == s_start and s_start == mid):
            return str(seg.get("label") or ""), str(seg.get("stage") or "")
    idx = shot.get("segment_index")
    if isinstance(idx, int) and 0 <= idx < len(segments):
        seg = segments[idx]
        return str(seg.get("label") or ""), str(seg.get("stage") or "")
    return "", ""


def _scanner_version() -> str:
    from modules.teardown import similarity

    return similarity.CURRENT_SCANNER_VERSION


def _scan_info(meta: dict[str, Any]) -> dict[str, Any]:
    current = _scanner_version()
    version = str(meta.get("scannerVersion") or meta.get("scanner_version") or "")
    scanned_at = _parse_dt(meta.get("scannedAt") or meta.get("scanned_at"))
    scanned = bool(scanned_at is not None and version == current)
    return {
        "scanner_version": version or current,
        "scanned_at": scanned_at if scanned else None,
        "scanned": scanned,
        "items": int(meta.get("items") or 0),
        "matches": int(meta.get("matches") or 0),
    }
