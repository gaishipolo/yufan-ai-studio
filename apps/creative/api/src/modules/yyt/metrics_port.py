"""`core.ports.yyt_metrics` 的实现：按成片聚合日明细、读成片档案、取逐日序列。

读本地落库表（`yyt_video_daily` / `yyt_video_dims`），不调 yyt-cli。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import case, func, select

from core.ports.yyt_metrics import YytDailyPoint, YytVideoMetrics, YytVideoProfile
from db.session import get_session_factory
from modules.yyt import models as m

#: 可加指标：日表列名 → 出参字段名
SUM_COLUMNS: dict[str, str] = {
    "stat_cost": "cost",
    "pay_order_amount": "pay",
    "pay_order_count": "orders",
    "show_cnt": "shows",
    "click_cnt": "clicks",
    "convert_cnt": "converts",
    "total_play": "plays",
    "play_over": "play_over",
    "dy_like": "likes",
    "dy_comment": "comments",
    "video_follow_count_for_roi2": "follows",
}

#: 分段播放率：日表列名 → 出参字段名
RATE_COLUMNS: dict[str, str] = {
    "play_duration_2s_rate": "rate_2s",
    "play_duration_3s_rate": "rate_3s",
    "play_duration_5s_rate": "rate_5s",
    "play_duration_10s_rate": "rate_10s",
}


def _weighted_rate_expr(column: Any) -> Any:
    """比率按播放量加权：`SUM(rate * total_play) / SUM(total_play)`。

    分母是 `total_play` 而不是 `show_cnt`（实测判据：分母 <5000 且两个候选分母
    差异 >150 的 72 行里，`rate * total_play` 全为整数解、`rate * show_cnt` 无一为
    整数解）。所以这是**精确还原** `SUM(分子)/SUM(分母)`，不是近似。

    比率缺失的行从分子分母里一起剔除：只把它从分子剔掉会让分母虚高、比率偏低。
    """
    daily = m.YytVideoDaily
    present = column.is_not(None)
    numerator = func.sum(case((present, column * daily.total_play), else_=0))
    denominator = func.sum(case((present, daily.total_play), else_=0))
    return numerator / func.nullif(denominator, 0)


def _to_float(value: Any) -> float:
    if value is None:
        return 0.0
    return float(value)


def _to_int(value: Any) -> int:
    if value is None:
        return 0
    return int(value)


def _to_rate(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _tag_pairs(raw: Any) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    pairs: list[tuple[str, str]] = []
    for tag in raw:
        if not isinstance(tag, Mapping):
            continue
        group_name = str(tag.get("groupName") or tag.get("group_name") or "").strip()
        name = str(tag.get("name") or "").strip()
        if name:
            pairs.append((group_name, name))
    return tuple(pairs)


class YytMetricsSourceImpl:
    """把日明细聚合与成片档案转成跨模块只读注入口的数据类。"""

    async def aggregate_videos(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, YytVideoMetrics]:
        ids = [vid for vid in dict.fromkeys(video_ids) if vid]
        if not ids:
            return {}
        daily = m.YytVideoDaily
        columns: list[Any] = [
            func.coalesce(func.sum(getattr(daily, col)), 0).label(name)
            for col, name in SUM_COLUMNS.items()
        ]
        columns.append(func.count().label("days"))
        columns.extend(
            _weighted_rate_expr(getattr(daily, col)).label(name)
            for col, name in RATE_COLUMNS.items()
        )
        stmt = (
            select(daily.video_id, *columns)
            .where(
                daily.stat_date >= start_date,
                daily.stat_date <= end_date,
                daily.video_id.in_(ids),
            )
            .group_by(daily.video_id)
        )
        async with get_session_factory()() as session:
            records = (await session.execute(stmt)).mappings().all()
        out: dict[str, YytVideoMetrics] = {}
        for record in records:
            video_id = str(record["video_id"])
            out[video_id] = YytVideoMetrics(
                video_id=video_id,
                days=_to_int(record["days"]),
                cost=_to_float(record["cost"]),
                pay=_to_float(record["pay"]),
                orders=_to_int(record["orders"]),
                shows=_to_int(record["shows"]),
                clicks=_to_int(record["clicks"]),
                converts=_to_int(record["converts"]),
                plays=_to_int(record["plays"]),
                play_over=_to_int(record["play_over"]),
                likes=_to_int(record["likes"]),
                comments=_to_int(record["comments"]),
                follows=_to_int(record["follows"]),
                rate_2s=_to_rate(record["rate_2s"]),
                rate_3s=_to_rate(record["rate_3s"]),
                rate_5s=_to_rate(record["rate_5s"]),
                rate_10s=_to_rate(record["rate_10s"]),
            )
        return out

    async def get_profiles(
        self, *, video_ids: Sequence[str]
    ) -> Mapping[str, YytVideoProfile]:
        ids = [vid for vid in dict.fromkeys(video_ids) if vid]
        if not ids:
            return {}
        stmt = select(m.YytVideoDim).where(m.YytVideoDim.video_id.in_(ids))
        async with get_session_factory()() as session:
            rows = (await session.execute(stmt)).scalars().all()
        return {
            row.video_id: YytVideoProfile(
                video_id=row.video_id,
                file_name=row.file_name or "",
                team_id=row.team_id or "",
                team_name=row.team_name or "",
                group_id=row.group_id or "",
                group_name=row.group_name or "",
                author_id=row.author_id or "",
                author_name=row.author_name or "",
                cate1=row.cate1 or "",
                cate2=row.cate2 or "",
                cate3=row.cate3 or "",
                launch_status_text=row.launch_status_text or "",
                first_seen_date=row.first_seen_date or "",
                last_seen_date=row.last_seen_date or "",
                tags=_tag_pairs(row.tags),
            )
            for row in rows
        }

    async def get_daily_series(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, Sequence[YytDailyPoint]]:
        ids = [vid for vid in dict.fromkeys(video_ids) if vid]
        if not ids:
            return {}
        daily = m.YytVideoDaily
        stmt = (
            select(daily)
            .where(
                daily.stat_date >= start_date,
                daily.stat_date <= end_date,
                daily.video_id.in_(ids),
            )
            .order_by(daily.video_id.asc(), daily.stat_date.asc())
        )
        async with get_session_factory()() as session:
            rows = (await session.execute(stmt)).scalars().all()
        out: dict[str, list[YytDailyPoint]] = {}
        for row in rows:
            out.setdefault(row.video_id, []).append(
                YytDailyPoint(
                    stat_date=row.stat_date,
                    cost=_to_float(row.stat_cost),
                    pay=_to_float(row.pay_order_amount),
                    shows=_to_int(row.show_cnt),
                    clicks=_to_int(row.click_cnt),
                    converts=_to_int(row.convert_cnt),
                    plays=_to_int(row.total_play),
                    play_over=_to_int(row.play_over),
                    rate_2s=_to_rate(row.play_duration_2s_rate),
                    rate_3s=_to_rate(row.play_duration_3s_rate),
                    rate_5s=_to_rate(row.play_duration_5s_rate),
                    rate_10s=_to_rate(row.play_duration_10s_rate),
                )
            )
        return out
