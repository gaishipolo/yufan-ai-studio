"""内容复盘的编排层：把成片级内容特征与柚柚兔投放指标对齐成「复盘池」。

纯计算在 `review_math.py`；这里只做「读特征表 + 经注入口读投放数据 + 组装」。
为什么不复用 `performance.py` 的数据集：那里是「镜头九维元素 × 区间快照」，
口径与粒度都不同 —— 元素词表失控（出镜主体 208 个取值）、ROI 达标率恒在 93%
没有区分度、投放数据只有一条区间快照。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest
from core.ports.yyt_metrics import (
    YytDailyPoint,
    YytVideoMetrics,
    YytVideoProfile,
    get_yyt_metrics_source,
)
from modules.teardown.models import TeardownItemFeature
from modules.teardown.review_math import (
    ReviewEntry,
    aggregate_daily,
    lifecycle_bucket,
    validate_range,
)

#: 最小消耗门槛（元）。实测：门槛后 194 条仍占池内消耗 91.1%；不设门槛时低消耗
#: 三档加权 ROI 6.70 vs 高消耗 5.43，结论会被小样本噪声主导。
DEFAULT_MIN_COST = 500.0

#: 允许的时间切片方式
SLICE_BY = ("week", "lifecycle")


def _as_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if str(item).strip())


def _segment_pairs(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    pairs: list[tuple[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        pairs.append((label, str(item.get("stage") or "").strip()))
    return tuple(pairs)


def _week_key(stat_date: str) -> str:
    """按自然周（周一为界）取片键，格式 YYYY-MM-DD。"""
    day = date.fromisoformat(stat_date)
    return (day - timedelta(days=day.weekday())).isoformat()


def _make_entry(
    row: TeardownItemFeature,
    metrics: YytVideoMetrics,
    profile: YytVideoProfile | None,
) -> ReviewEntry:
    return ReviewEntry(
        item_id=row.item_id,
        yyt_video_id=row.yyt_video_id,
        video_name=profile.file_name if profile else "",
        report_id=row.report_id,
        template_revision=int(row.template_revision or 0),
        duration_sec=float(row.duration_sec or 0.0),
        form_tags=_as_tuple(row.form_tags),
        open_tags=_as_tuple(row.open_tags),
        mid_tags=_as_tuple(row.mid_tags),
        end_tags=_as_tuple(row.end_tags),
        segments=_segment_pairs(row.segment_seq),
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
        core_selling_points=_as_tuple(row.core_selling_points),
    )


async def build_pool(
    session: AsyncSession,
    *,
    start_date: str,
    end_date: str,
    min_cost: float = DEFAULT_MIN_COST,
) -> list[ReviewEntry]:
    """建复盘池：区间内消耗 ≥ `min_cost` 的已拆解成片，按消耗降序。

    池子是「有内容特征 × 有投放数据」的交集：特征表里 `yyt_video_id` 为空的条目
    （未匹配投放数据）与区间内没有投放记录的成片都不进池。
    """
    validate_range(start_date, end_date)
    features = list(await session.scalars(select(TeardownItemFeature)))
    video_ids = [row.yyt_video_id for row in features if row.yyt_video_id]
    if not video_ids:
        return []

    source = get_yyt_metrics_source()
    metrics_map = await source.aggregate_videos(
        video_ids=video_ids, start_date=start_date, end_date=end_date
    )
    profiles = await source.get_profiles(video_ids=video_ids)

    entries: list[ReviewEntry] = []
    for row in features:
        metrics = metrics_map.get(row.yyt_video_id)
        if metrics is None or metrics.cost < min_cost:
            continue
        entries.append(_make_entry(row, metrics, profiles.get(row.yyt_video_id)))
    entries.sort(key=lambda entry: -entry.metrics.cost)
    return entries


@dataclass(frozen=True, slots=True)
class PoolBundle:
    """一次取数得到的「全区间池 + 时间片池」。"""

    pool: list[ReviewEntry]
    sliced: dict[str, list[ReviewEntry]]


async def build_pool_with_slices(
    session: AsyncSession,
    *,
    start_date: str,
    end_date: str,
    min_cost: float = DEFAULT_MIN_COST,
    slice_by: str = "week",
) -> PoolBundle:
    """一次取数同时建出全区间池与时间片池。

    特征表、区间聚合、成片档案、逐日序列各只读一次 —— 分开调 build_pool 与
    build_pool_sliced 会把聚合与档案查询各做两遍。

    - `week`：自然周（周一为界），用于分周一致性检验。
    - `lifecycle`：按投放第几天分桶（day1_3 / day4_7 / day8_plus），用于消除
      生命周期效应 —— ROI 第 1 天 7.13 → 第 10+ 天 4.55，比任何标签效应都大。

    池子成员用**全区间**消耗门槛判定（与 `build_pool` 一致），只是片内指标按片重算，
    这样各片成员集合相同、只有指标不同，片与片之间可比。

    生命周期的「第 1 天」按**区间内首次出现**算：对区间开始前就在投的成片，这个
    起点会被截断。补齐一年日明细后该偏差才消失（见技术方案 §8 补数清单）。
    """
    validate_range(start_date, end_date)
    if slice_by not in SLICE_BY:
        raise BadRequest(f"切片方式不支持：{slice_by}（允许：{'、'.join(SLICE_BY)}）")

    features = list(await session.scalars(select(TeardownItemFeature)))
    video_ids = [row.yyt_video_id for row in features if row.yyt_video_id]
    if not video_ids:
        return PoolBundle(pool=[], sliced={})

    source = get_yyt_metrics_source()
    totals = await source.aggregate_videos(
        video_ids=video_ids, start_date=start_date, end_date=end_date
    )
    profiles = await source.get_profiles(video_ids=video_ids)
    series = await source.get_daily_series(
        video_ids=video_ids, start_date=start_date, end_date=end_date
    )

    pool: list[ReviewEntry] = []
    sliced: dict[str, list[ReviewEntry]] = {}
    for row in features:
        total = totals.get(row.yyt_video_id)
        if total is None or total.cost < min_cost:
            continue
        profile = profiles.get(row.yyt_video_id)
        pool.append(_make_entry(row, total, profile))
        points: Sequence[YytDailyPoint] = series.get(row.yyt_video_id) or ()
        if not points:
            continue
        first_date = min(point.stat_date for point in points)
        buckets: dict[str, list[YytDailyPoint]] = {}
        for point in points:
            if slice_by == "week":
                key = _week_key(point.stat_date)
            else:
                day = (
                    date.fromisoformat(point.stat_date) - date.fromisoformat(first_date)
                ).days + 1
                key = lifecycle_bucket(day)
            buckets.setdefault(key, []).append(point)
        for key, bucket_points in buckets.items():
            metrics = aggregate_daily(row.yyt_video_id, bucket_points)
            if metrics is None:
                continue
            sliced.setdefault(key, []).append(_make_entry(row, metrics, profile))
    pool.sort(key=lambda entry: -entry.metrics.cost)
    for entries in sliced.values():
        entries.sort(key=lambda entry: -entry.metrics.cost)
    return PoolBundle(pool=pool, sliced=sliced)


async def build_pool_sliced(
    session: AsyncSession,
    *,
    start_date: str,
    end_date: str,
    min_cost: float = DEFAULT_MIN_COST,
    slice_by: str = "week",
) -> dict[str, list[ReviewEntry]]:
    """只要时间片池时的薄封装。"""
    bundle = await build_pool_with_slices(
        session,
        start_date=start_date,
        end_date=end_date,
        min_cost=min_cost,
        slice_by=slice_by,
    )
    return bundle.sliced
