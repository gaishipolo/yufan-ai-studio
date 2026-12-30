"""内容复盘的接口编排：概览 / 维度 / 单片诊断。

计算在 `review_math.py`，建池在 `review.py`；这里把它们拼成接口出参，并给
概览加一层短时缓存 —— 概览要跑完所有「允许对齐」的维度 × 指标组合的 bootstrap，
单次几秒，缓存按「区间 + 门槛 + 池版本」作键。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from core.ports.yyt_metrics import YytVideoMetrics, get_yyt_metrics_source
from modules.teardown.models import TeardownItemFeature
from modules.teardown.review import DEFAULT_MIN_COST, build_pool_with_slices
from modules.teardown.review_math import (
    MIN_SAMPLE,
    REVIEW_DIMENSIONS,
    REVIEW_METRICS,
    ReviewEntry,
    aggregate_metric,
    bootstrap_lift_ci,
    consistency,
    group_by_dimension,
    is_significant,
    lift_of,
    lift_series,
    validate_alignment,
    validate_range,
)

#: 概览缓存：键含区间、门槛与池版本，池子变了自动失效。
OVERVIEW_CACHE_TTL_SEC = 300.0
_OVERVIEW_CACHE: dict[str, Any] = {"key": None, "expires": 0.0, "data": None}

#: 概览只跑前链路与 ROI 两类指标，其余指标由维度接口按需算（控制单次耗时）。
OVERVIEW_METRICS = ("rate_3s", "roi")


async def _features_stamp(session: AsyncSession) -> tuple[int, str]:
    """特征表版本戳（行数 + 最新更新时间），比先建一遍整池便宜得多。

    日明细变化靠 TTL 兜底：缓存 300 秒，到期自然重建。
    """
    row = (
        await session.execute(
            select(
                func.count(TeardownItemFeature.item_id),
                func.max(TeardownItemFeature.updated_at),
            )
        )
    ).one()
    count, latest = row
    return (int(count or 0), latest.isoformat() if latest else "")


def _metric_map(entries: list[ReviewEntry]) -> dict[str, float | None]:
    return {metric: aggregate_metric(entries, metric) for metric in REVIEW_METRICS}


def _empty_metrics(video_id: str) -> YytVideoMetrics:
    """区间内没有投放记录时给一个全零指标（不臆造比率）。"""
    return YytVideoMetrics(
        video_id=video_id,
        days=0,
        cost=0.0,
        pay=0.0,
        orders=0,
        shows=0,
        clicks=0,
        converts=0,
        plays=0,
        play_over=0,
        likes=0,
        comments=0,
        follows=0,
        rate_2s=None,
        rate_3s=None,
        rate_5s=None,
        rate_10s=None,
    )


def _funnel(entry: ReviewEntry) -> list[dict[str, Any]]:
    m = entry.metrics
    steps: list[tuple[str, str, float]] = [
        ("show", "展示", float(m.shows)),
        ("rate_2s", "前 2 秒", m.plays * (m.rate_2s or 0.0) / 100.0),
        ("rate_3s", "前 3 秒", m.plays * (m.rate_3s or 0.0) / 100.0),
        ("rate_5s", "前 5 秒", m.plays * (m.rate_5s or 0.0) / 100.0),
        ("rate_10s", "前 10 秒", m.plays * (m.rate_10s or 0.0) / 100.0),
        ("click", "点击", float(m.clicks)),
        ("convert", "成交", float(m.converts)),
    ]
    out: list[dict[str, Any]] = []
    previous: float | None = None
    for key, label, value in steps:
        keep = (value / previous) if previous and previous > 0 else None
        out.append({"key": key, "label": label, "value": round(value, 2), "keep_rate": keep})
        previous = value
    return out


async def _term_payload(
    *,
    term: str,
    group: list[ReviewEntry],
    pool: list[ReviewEntry],
    metric: str,
    sliced: dict[str, list[ReviewEntry]] | None,
    dimension: str,
) -> dict[str, Any]:
    # bootstrap 是纯 Python 的 1000 次重采样：放线程里跑，别把事件循环卡住。
    ci = await asyncio.to_thread(bootstrap_lift_ci, pool, group, metric)
    series = lift_series(sliced, dimension, term, metric) if sliced is not None else ()
    same, total = consistency(series)
    return {
        "term": term,
        "dimension": dimension,
        "dimension_name": REVIEW_DIMENSIONS[dimension][0],
        "metric": metric,
        "metric_name": REVIEW_METRICS[metric],
        "n": len(group),
        "cost": round(sum(entry.metrics.cost for entry in group), 2),
        "value": aggregate_metric(group, metric),
        "base": aggregate_metric(pool, metric),
        "lift": lift_of(pool, group, metric),
        "ci_low": ci[0] if ci else None,
        "ci_high": ci[1] if ci else None,
        "significant": is_significant(ci),
        "consistent_slices": same,
        "total_slices": total,
        "weekly_lift": [round(value, 4) for _key, value in series],
        "items": [
            {"id": entry.item_id, "name": entry.video_name or entry.item_id}
            for entry in group
        ],
    }


class ReviewService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def overview(
        self, *, start_date: str, end_date: str, min_cost: float = DEFAULT_MIN_COST
    ) -> dict[str, Any]:
        validate_range(start_date, end_date)
        cache_key = (
            start_date,
            end_date,
            min_cost,
            await _features_stamp(self.session),
        )
        now = time.monotonic()
        cached = _OVERVIEW_CACHE
        if cached["key"] == cache_key and now < cached["expires"]:
            return cached["data"]

        bundle = await build_pool_with_slices(
            self.session,
            start_date=start_date,
            end_date=end_date,
            min_cost=min_cost,
            slice_by="week",
        )
        pool = bundle.pool
        sliced = bundle.sliced
        findings: list[dict[str, Any]] = []
        finding_dimensions: list[str] = []
        for dimension, (_name, allowed) in REVIEW_DIMENSIONS.items():
            for metric in OVERVIEW_METRICS:
                if metric not in allowed:
                    continue
                for term, group in group_by_dimension(pool, dimension).items():
                    if len(group) < MIN_SAMPLE:
                        continue
                    payload = await _term_payload(
                        term=term,
                        group=group,
                        pool=pool,
                        metric=metric,
                        sliced=sliced,
                        dimension=dimension,
                    )
                    if payload["significant"]:
                        findings.append(payload)
                        if dimension not in finding_dimensions:
                            finding_dimensions.append(dimension)
        findings.sort(key=lambda row: -(row["lift"] or 0.0))

        data: dict[str, Any] = {
            "pool": {
                "start_date": start_date,
                "end_date": end_date,
                "min_cost": min_cost,
                "n": len(pool),
                "cost": round(sum(entry.metrics.cost for entry in pool), 2),
                "metrics": _metric_map(pool),
            },
            "findings": findings,
            "finding_dimensions": finding_dimensions,
            "alignment": [
                {
                    "key": key,
                    "name": spec[0],
                    "metrics": [
                        {"key": metric_key, "label": REVIEW_METRICS[metric_key]}
                        for metric_key in sorted(spec[1])
                    ],
                }
                for key, spec in REVIEW_DIMENSIONS.items()
            ],
            "notices": [
                "结论只保留置信区间不含 1.0 的组合；区间缺失说明样本不足。",
                "同一条成片会命中多个取值，格子之间重叠、不可相加。",
                "分周一致数不足全同向时，只能当方向参考，不能当结论。",
            ],
        }
        _OVERVIEW_CACHE.update(key=cache_key, expires=now + OVERVIEW_CACHE_TTL_SEC, data=data)
        return data

    async def dimension(
        self,
        *,
        dimension: str,
        metric: str,
        start_date: str,
        end_date: str,
        min_cost: float = DEFAULT_MIN_COST,
    ) -> dict[str, Any]:
        validate_alignment(dimension, metric)
        bundle = await build_pool_with_slices(
            self.session,
            start_date=start_date,
            end_date=end_date,
            min_cost=min_cost,
            slice_by="week",
        )
        pool = bundle.pool
        sliced = bundle.sliced
        terms = [
            await _term_payload(
                term=term,
                group=group,
                pool=pool,
                metric=metric,
                sliced=sliced,
                dimension=dimension,
            )
            for term, group in group_by_dimension(pool, dimension).items()
        ]
        terms.sort(key=lambda row: -row["n"])
        return {
            "dimension": dimension,
            "dimension_name": REVIEW_DIMENSIONS[dimension][0],
            "metric": metric,
            "metric_name": REVIEW_METRICS[metric],
            "start_date": start_date,
            "end_date": end_date,
            "min_cost": min_cost,
            "pool_n": len(pool),
            "pool_cost": round(sum(entry.metrics.cost for entry in pool), 2),
            "base": aggregate_metric(pool, metric),
            "terms": terms,
        }

    async def item(self, *, item_id: str, start_date: str, end_date: str) -> dict[str, Any]:
        validate_range(start_date, end_date)
        row = await self.session.get(TeardownItemFeature, item_id)
        if row is None:
            raise NotFound("这条创意还没有成片级内容特征")
        source = get_yyt_metrics_source()
        totals = await source.aggregate_videos(
            video_ids=[row.yyt_video_id], start_date=start_date, end_date=end_date
        )
        profiles = await source.get_profiles(video_ids=[row.yyt_video_id])
        series = await source.get_daily_series(
            video_ids=[row.yyt_video_id], start_date=start_date, end_date=end_date
        )
        metrics = totals.get(row.yyt_video_id) or _empty_metrics(row.yyt_video_id)
        profile = profiles.get(row.yyt_video_id)
        segments = [
            seg for seg in (row.segment_seq or []) if isinstance(seg, dict)
        ]
        entry = ReviewEntry(
            item_id=row.item_id,
            yyt_video_id=row.yyt_video_id,
            video_name=profile.file_name if profile else "",
            report_id=row.report_id,
            template_revision=int(row.template_revision or 0),
            duration_sec=float(row.duration_sec or 0.0),
            form_tags=tuple(row.form_tags or ()),
            open_tags=tuple(row.open_tags or ()),
            mid_tags=tuple(row.mid_tags or ()),
            end_tags=tuple(row.end_tags or ()),
            segments=tuple(
                (str(seg.get("label") or ""), str(seg.get("stage") or "")) for seg in segments
            ),
            shot_count=int(row.shot_count or 0),
            first3_shot_count=int(row.first3_shot_count or 0),
            avg_shot_sec=float(row.avg_shot_sec or 0.0),
            content_direction=row.content_direction or "",
            hook_5s=row.hook_5s or "",
            metrics=metrics,
            team_name=profile.team_name if profile else "",
            group_name=profile.group_name if profile else "",
            author_name=profile.author_name if profile else "",
            cate1=profile.cate1 if profile else "",
            cate2=profile.cate2 if profile else "",
            cate3=profile.cate3 if profile else "",
            launch_status_text=profile.launch_status_text if profile else "",
            tags=profile.tags if profile else (),
            core_selling_points=tuple(
                str(x) for x in (row.core_selling_points or ()) if str(x).strip()
            ),
        )
        daily = [
            {
                "stat_date": point.stat_date,
                "cost": round(point.cost, 2),
                "pay": round(point.pay, 2),
                "roi": (point.pay / point.cost) if point.cost > 0 else None,
                "plays": float(point.plays),
                "rate_3s": point.rate_3s,
            }
            for point in (series.get(row.yyt_video_id) or ())
        ]
        return {
            "item_id": entry.item_id,
            "yyt_video_id": entry.yyt_video_id,
            "video_name": entry.video_name,
            "report_id": entry.report_id,
            "template_revision": entry.template_revision,
            "duration_sec": entry.duration_sec,
            "team_name": entry.team_name,
            "group_name": entry.group_name,
            "author_name": entry.author_name,
            "cate2": entry.cate2,
            "cate3": entry.cate3,
            "launch_status_text": entry.launch_status_text,
            "tags": [[group, name] for group, name in entry.tags],
            "form_tags": list(entry.form_tags),
            "open_tags": list(entry.open_tags),
            "mid_tags": list(entry.mid_tags),
            "end_tags": list(entry.end_tags),
            "content_direction": entry.content_direction,
            "hook_5s": entry.hook_5s,
            "shot_count": entry.shot_count,
            "first3_shot_count": entry.first3_shot_count,
            "avg_shot_sec": entry.avg_shot_sec,
            "cost": round(entry.metrics.cost, 2),
            "pay": round(entry.metrics.pay, 2),
            "roi": (
                entry.metrics.pay / entry.metrics.cost if entry.metrics.cost > 0 else None
            ),
            "funnel": _funnel(entry),
            "segments": [
                {
                    "label": str(seg.get("label") or ""),
                    "stage": str(seg.get("stage") or ""),
                    "start_sec": float(seg.get("start_sec") or 0.0),
                    "end_sec": float(seg.get("end_sec") or 0.0),
                }
                for seg in segments
            ],
            "daily": daily,
        }
