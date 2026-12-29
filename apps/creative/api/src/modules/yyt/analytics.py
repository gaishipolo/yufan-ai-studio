"""柚柚兔投放日明细透视查询：行列维度聚合、指标重算、明细下钻与筛选项。

全部读本地落库表（yyt_video_daily / yyt_video_dims），不再调 yyt-cli：
- 可加指标（消耗/成交订单数/成交金额/展示/点击/转化数/播放/完播/点赞/评论/新增关注）直接 SUM；
- 派生指标（ROI、点击率、转化率、转化成本、完播率）用聚合后的分子/分母重算，
  不能把每行 ROI 相加；
- 公共标签是多值，只作为筛选条件，不作为行列维度（避免一行成片重复计入多行）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Numeric, Select, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest
from core.ports.teardown_reports import TeardownReportRef, lookup_teardown_reports
from modules.yyt import models as m
from modules.yyt import schema as s

#: 单次透视/明细允许的最大日期跨度（天）。
MAX_RANGE_DAYS = 366

DIMENSIONS: tuple[str, ...] = (
    "date",
    "team",
    "group",
    "author",
    "cate1",
    "cate2",
    "cate3",
    "status",
    "video",
)

#: 可加指标：key -> (展示名, 类型 money/count)
ADDITIVE_METRICS: dict[str, tuple[str, str]] = {
    "stat_cost": ("消耗", "money"),
    "pay_order_amount": ("成交金额", "money"),
    "pay_order_count": ("成交订单数", "count"),
    "show_cnt": ("展示", "count"),
    "click_cnt": ("点击", "count"),
    "convert_cnt": ("转化数", "count"),
    "total_play": ("播放量", "count"),
    "play_over": ("完播数", "count"),
    "dy_like": ("点赞", "count"),
    "dy_comment": ("评论", "count"),
    "video_follow_count_for_roi2": ("新增关注", "count"),
}

#: 派生指标：key -> (展示名, 类型 ratio/percent/money, 分子可加指标, 分母可加指标)
DERIVED_METRICS: dict[str, tuple[str, str, str, str]] = {
    "roi": ("ROI", "ratio", "pay_order_amount", "stat_cost"),
    "ctr": ("点击率", "percent", "click_cnt", "show_cnt"),
    "cvr": ("转化率", "percent", "convert_cnt", "click_cnt"),
    "convert_cost": ("转化成本", "money", "stat_cost", "convert_cnt"),
    "play_over_rate": ("完播率", "percent", "play_over", "total_play"),
}

METRIC_KEYS: tuple[str, ...] = (*ADDITIVE_METRICS, *DERIVED_METRICS)
DEFAULT_METRICS: tuple[str, ...] = ("stat_cost", "pay_order_count", "pay_order_amount", "roi")
DEFAULT_SORT_METRIC = "stat_cost"


@dataclass(slots=True)
class AnalyticsFilters:
    team_id: str = ""
    group_id: str = ""
    author_id: str = ""
    cate1: str = ""
    cate2: str = ""
    cate3: str = ""
    status: str = ""
    tag_id: str = ""
    q: str = ""


def _parse_ymd(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"{field} 需为 YYYY-MM-DD 格式") from exc


def _validate_range(start_date: str, end_date: str) -> None:
    start = _parse_ymd(start_date, "开始日期")
    end = _parse_ymd(end_date, "结束日期")
    if end < start:
        raise BadRequest("结束日期不能早于开始日期")
    if (end - start).days > MAX_RANGE_DAYS:
        raise BadRequest(f"时间范围最多 {MAX_RANGE_DAYS} 天")


def _validate_dim(dim: str, field: str = "维度") -> None:
    if dim not in DIMENSIONS:
        raise BadRequest(f"{field}不支持：{dim}")


def _dim_key(dim: str) -> Any:
    d = m.YytVideoDaily
    if dim == "date":
        return d.stat_date
    if dim == "team":
        return d.team_id
    if dim == "group":
        return d.group_id
    if dim == "author":
        return d.author_id
    if dim == "cate1":
        return func.coalesce(func.nullif(d.cate1, ""), "未分类")
    if dim == "cate2":
        return func.coalesce(func.nullif(d.cate2, ""), "未分类")
    if dim == "cate3":
        return func.coalesce(func.nullif(d.cate3, ""), "未分类")
    if dim == "status":
        return func.coalesce(func.nullif(d.launch_status_text, ""), "未知")
    if dim == "video":
        return d.video_id
    raise BadRequest(f"维度不支持：{dim}")


def _dim_label(dim: str) -> Any:
    d = m.YytVideoDaily
    if dim == "team":
        return d.team_name
    if dim == "group":
        return d.group_name
    if dim == "author":
        return d.author_name
    if dim == "video":
        return d.video_name
    return _dim_key(dim)


def _fallback_label(dim: str, key: str) -> str:
    if not key:
        return "未填写"
    return key


def _to_dec(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001 - 汇总值只来自数据库数值列，兜底为 0
        return Decimal("0")


def _zero_sums() -> dict[str, Decimal]:
    return {key: Decimal("0") for key in ADDITIVE_METRICS}


def _metric_value(key: str, sums: dict[str, Decimal]) -> float | int | None:
    if key in ADDITIVE_METRICS:
        kind = ADDITIVE_METRICS[key][1]
        raw = sums.get(key, Decimal("0"))
        if kind == "count":
            return int(raw)
        return float(raw.quantize(Decimal("0.01")))
    _, kind, num, den = DERIVED_METRICS[key]
    numerator = sums.get(num, Decimal("0"))
    denominator = sums.get(den, Decimal("0"))
    if denominator == 0:
        return None
    value = numerator / denominator
    if kind == "percent":
        value *= 100
    return float(value.quantize(Decimal("0.01")))


def _build_metrics(sums: dict[str, Decimal], keys: Sequence[str]) -> dict[str, float | int | None]:
    return {key: _metric_value(key, sums) for key in keys}


def parse_metrics(raw: str | Sequence[str] | None) -> list[str]:
    """把逗号分隔字符串 / 序列规整成去重的合法指标键；空则用默认四件套。"""
    if raw is None:
        return list(DEFAULT_METRICS)
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in raw if str(part).strip()]
    if not items:
        return list(DEFAULT_METRICS)
    ordered: list[str] = []
    for item in items:
        if item not in METRIC_KEYS:
            raise BadRequest(f"指标不支持：{item}")
        if item not in ordered:
            ordered.append(item)
    return ordered


def _range_conditions(start_date: str, end_date: str) -> list[Any]:
    d = m.YytVideoDaily
    return [d.stat_date >= start_date, d.stat_date <= end_date]


def _filter_conditions(filters: AnalyticsFilters) -> list[Any]:
    d = m.YytVideoDaily
    conditions: list[Any] = []
    if filters.team_id:
        conditions.append(d.team_id == filters.team_id)
    if filters.group_id:
        conditions.append(d.group_id == filters.group_id)
    if filters.author_id:
        conditions.append(d.author_id == filters.author_id)
    if filters.cate1:
        conditions.append(_dim_key("cate1") == filters.cate1)
    if filters.cate2:
        conditions.append(_dim_key("cate2") == filters.cate2)
    if filters.cate3:
        conditions.append(_dim_key("cate3") == filters.cate3)
    if filters.status:
        conditions.append(_dim_key("status") == filters.status)
    if filters.tag_id:
        tag_id = filters.tag_id.strip()
        if not tag_id.isdigit():
            raise BadRequest("标签 ID 不合法")
        conditions.append(d.tag_ids.like(f"%,{tag_id},%"))
    if filters.q:
        conditions.append(d.video_name.contains(filters.q.strip(), autoescape=True))
    return conditions


def _sum_columns() -> list[Any]:
    d = m.YytVideoDaily
    return [func.coalesce(func.sum(getattr(d, key)), 0).label(key) for key in ADDITIVE_METRICS]


def _sums_from_record(record: Any) -> dict[str, Decimal]:
    return {key: _to_dec(record[key]) for key in ADDITIVE_METRICS}


def _add_sums(target: dict[str, Decimal], source: dict[str, Decimal]) -> None:
    for key in ADDITIVE_METRICS:
        target[key] += source.get(key, Decimal("0"))


async def get_pivot(
    session: AsyncSession,
    *,
    start_date: str,
    end_date: str,
    row_dim: str,
    col_dim: str,
    metrics: str | Sequence[str] | None,
    filters: AnalyticsFilters,
    sort_metric: str = "",
    sort_order: str = "desc",
) -> s.AnalyticsPivotOut:
    """行列交叉透视：按行维度/列维度聚合，返回单元格、行合计、列合计与总计。"""
    _validate_range(start_date, end_date)
    _validate_dim(row_dim, "行维度")
    if col_dim:
        _validate_dim(col_dim, "列维度")
        if col_dim == row_dim:
            raise BadRequest("行维度和列维度不能相同")
    keys = parse_metrics(metrics)
    sort_key = sort_metric.strip() or keys[0]
    if sort_key not in METRIC_KEYS:
        raise BadRequest(f"排序指标不支持：{sort_key}")
    if sort_order not in ("asc", "desc"):
        raise BadRequest("排序方向只能是 asc 或 desc")

    conditions = [*_range_conditions(start_date, end_date), *_filter_conditions(filters)]
    row_key_expr = _dim_key(row_dim)
    row_label_expr = func.max(_dim_label(row_dim)).label("row_label")
    col_key_expr = _dim_key(col_dim) if col_dim else None
    select_cols: list[Any] = [row_key_expr.label("row_key"), row_label_expr]
    if col_key_expr is not None:
        select_cols.append(col_key_expr.label("col_key"))
    select_cols.extend(_sum_columns())
    stmt = select(*select_cols).where(*conditions)
    if col_key_expr is not None:
        stmt = stmt.group_by(row_key_expr, col_key_expr)
    else:
        stmt = stmt.group_by(row_key_expr)
    records = (await session.execute(stmt)).mappings().all()

    row_entries: dict[str, dict[str, Any]] = {}
    row_labels: dict[str, str] = {}
    col_sums: dict[str, dict[str, Decimal]] = {}
    grand = _zero_sums()
    for record in records:
        row_key = "" if record["row_key"] is None else str(record["row_key"])
        col_key = (
            "" if col_key_expr is None or record.get("col_key") is None else str(record["col_key"])
        )
        label = str(record["row_label"] or "")
        sums = _sums_from_record(record)
        entry = row_entries.setdefault(row_key, {})
        entry[col_key] = sums
        if label and not row_labels.get(row_key):
            row_labels[row_key] = label
        _add_sums(col_sums.setdefault(col_key, _zero_sums()), sums)
        _add_sums(grand, sums)

    col_labels: dict[str, str] = {}
    if col_dim and col_key_expr is not None:
        col_label_stmt = (
            select(col_key_expr.label("col_key"), func.max(_dim_label(col_dim)).label("col_label"))
            .where(*conditions)
            .group_by(col_key_expr)
        )
        for record in (await session.execute(col_label_stmt)).mappings().all():
            key = "" if record["col_key"] is None else str(record["col_key"])
            col_labels[key] = str(record["col_label"] or "")
        col_keys = list(col_sums)
        if col_dim == "date":
            col_keys.sort()
        else:
            col_keys.sort(
                key=lambda k: _sort_number(
                    _build_metrics(col_sums.get(k, _zero_sums()), keys[:1])[keys[0]]
                ),
                reverse=True,
            )
    else:
        col_keys = [""] if row_entries else []

    columns = [
        s.AnalyticsAxisOut(
            key=key,
            label=col_labels.get(key) or _fallback_label(col_dim, key) if col_dim else "",
        )
        for key in col_keys
    ]

    rows_out: list[s.AnalyticsPivotRowOut] = []
    for row_key, cell_map in row_entries.items():
        row_sums = _zero_sums()
        cells: list[s.AnalyticsPivotCellOut] = []
        for col_key in col_keys:
            if col_key not in cell_map:
                continue
            cell_sums = cell_map[col_key]
            _add_sums(row_sums, cell_sums)
            cells.append(
                s.AnalyticsPivotCellOut(column_key=col_key, metrics=_build_metrics(cell_sums, keys))
            )
        rows_out.append(
            s.AnalyticsPivotRowOut(
                key=row_key,
                label=row_labels.get(row_key) or _fallback_label(row_dim, row_key),
                metrics=_build_metrics(row_sums, keys),
                cells=cells,
            )
        )
    reverse = sort_order == "desc"
    rows_out.sort(key=lambda row: _sort_tuple(row.metrics.get(sort_key), reverse=reverse))

    column_totals = [
        s.AnalyticsPivotCellOut(
            column_key=key, metrics=_build_metrics(col_sums.get(key, _zero_sums()), keys)
        )
        for key in col_keys
    ]
    return s.AnalyticsPivotOut(
        start_date=start_date,
        end_date=end_date,
        row_dim=row_dim,
        col_dim=col_dim,
        metrics=keys,
        columns=columns,
        rows=rows_out,
        grand_total=_build_metrics(grand, keys),
        column_totals=column_totals,
        has_data=bool(rows_out),
    )


def _sort_number(value: float | int | None) -> float:
    return float(value) if value is not None else float("-inf")


def _sort_tuple(value: float | int | None, *, reverse: bool) -> tuple[int, float]:
    if value is None:
        return (1, 0.0)
    return (0, -float(value) if reverse else float(value))


def _daily_metric_expr(key: str) -> Any:
    """单行成片上的指标 SQL 表达式（用于明细排序）。"""
    d = m.YytVideoDaily
    if key in ADDITIVE_METRICS:
        return getattr(d, key)
    _, kind, num, den = DERIVED_METRICS[key]
    ratio = cast(getattr(d, num), Numeric(18, 4)) / func.nullif(
        cast(getattr(d, den), Numeric(18, 4)), 0
    )
    if kind == "percent":
        ratio = ratio * 100
    return ratio


def _daily_sums(row: m.YytVideoDaily) -> dict[str, Decimal]:
    return {key: _to_dec(getattr(row, key)) for key in ADDITIVE_METRICS}


#: 明细抽屉额外展示的上游字段（不在透视可加指标里，但属于该成片当日的完整事实）。
_DETAIL_EXTRA_COLUMNS: tuple[str, ...] = (
    "create_order_count",
    "pay_order_coupon_amount",
    "real_pay_order_amount_for_roi2",
    "total_pay_order_gmv_for_roi2",
    "total_ecpm_for_roi2",
    "total_order_settle_amount_roi",
    "total_order_settle_amount_for_roi2_1h",
    "total_order_settle_count_for_roi2_1h",
    "total_order_settle_amount_for_roi2_14d",
    "total_order_settle_count_for_roi2_14d",
    "total_order_settle_count_for_roi2_14d_rate",
    "total_refund_order_gmv_for_roi2_1h_all",
    "total_refund_order_gmv_for_roi2_1h_rate",
    "total_refund_order_count_for_roi2_1h",
    "play_duration_2s_rate",
    "play_duration_3s_rate",
    "play_duration_5s_rate",
    "play_duration_10s_rate",
)


def _optional_number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01")))
    except Exception:  # noqa: BLE001 - 原始字段可能为非数值文本，视为无值
        return None


def _detail_metrics(row: m.YytVideoDaily) -> dict[str, float | int | None]:
    metrics: dict[str, float | int | None] = _build_metrics(_daily_sums(row), METRIC_KEYS)
    for key in _DETAIL_EXTRA_COLUMNS:
        value = getattr(row, key)
        if isinstance(value, int):
            metrics[key] = value
        elif isinstance(value, Decimal):
            metrics[key] = float(value.quantize(Decimal("0.01")))
        else:
            metrics[key] = None
    raw = row.raw if isinstance(row.raw, dict) else {}
    for key, value in raw.items():
        if isinstance(key, str) and key.startswith("add_delivery_"):
            metrics[key] = _optional_number(value)
    return metrics


def _detail_row(
    row: m.YytVideoDaily,
    *,
    video_cached: bool = False,
    cover_cached: bool = False,
    teardown: TeardownReportRef | None = None,
) -> s.AnalyticsDetailRowOut:
    tags = [
        s.AnalyticsTagOut(
            id=str(tag.get("id") or ""),
            name=str(tag.get("name") or ""),
            group_id=str(tag.get("groupId") or ""),
            group_name=str(tag.get("groupName") or ""),
        )
        for tag in (row.tags or [])
        if isinstance(tag, dict) and tag.get("id")
    ]
    material_ids = [part.strip() for part in (row.material_ids or "").split(",") if part.strip()]
    return s.AnalyticsDetailRowOut(
        stat_date=row.stat_date,
        video_id=row.video_id,
        video_name=row.video_name,
        cover_path=row.cover_path,
        video_path=row.video_path,
        link_url=row.link_url,
        team_name=row.team_name,
        group_name=row.group_name,
        author_name=row.author_name,
        cate1=row.cate1,
        cate2=row.cate2,
        cate3=row.cate3,
        tags=tags,
        launch_status_text=row.launch_status_text,
        material_ids=material_ids,
        video_cached=video_cached,
        cover_cached=cover_cached,
        teardown_item_id=teardown.item_id if teardown else "",
        teardown_report_id=teardown.report_id if teardown else "",
        teardown_report_status=teardown.status if teardown else "",
        metrics=_detail_metrics(row),
    )


async def get_detail(
    session: AsyncSession,
    *,
    start_date: str,
    end_date: str,
    filters: AnalyticsFilters,
    row_dim: str = "",
    row_value: str = "",
    col_dim: str = "",
    col_value: str = "",
    page: int = 1,
    page_size: int = 20,
    sort_metric: str = DEFAULT_SORT_METRIC,
    sort_order: str = "desc",
) -> s.AnalyticsDetailOut:
    """下钻明细：最底一条 = 某成片 × 某统计日，按行/列维度把透视格子固定为筛选条件。"""
    _validate_range(start_date, end_date)
    if page < 1 or page_size < 1 or page_size > 100:
        raise BadRequest("分页参数不合法")
    if sort_metric not in METRIC_KEYS:
        raise BadRequest(f"排序指标不支持：{sort_metric}")
    if sort_order not in ("asc", "desc"):
        raise BadRequest("排序方向只能是 asc 或 desc")
    conditions = [*_range_conditions(start_date, end_date), *_filter_conditions(filters)]
    if row_dim:
        _validate_dim(row_dim, "行维度")
        conditions.append(_dim_key(row_dim) == row_value)
    if col_dim:
        _validate_dim(col_dim, "列维度")
        conditions.append(_dim_key(col_dim) == col_value)

    d = m.YytVideoDaily
    total = int(
        (await session.execute(select(func.count()).select_from(d).where(*conditions))).scalar_one()
    )
    order_expr = _daily_metric_expr(sort_metric)
    ordered = (
        order_expr.asc().nulls_last() if sort_order == "asc" else order_expr.desc().nulls_last()
    )
    stmt: Select[Any] = (
        select(d)
        .where(*conditions)
        .order_by(ordered, d.video_id.asc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    rows = (await session.execute(stmt)).scalars().all()
    asset_map: dict[str, m.YytVideoAsset] = {}
    video_ids = list({row.video_id for row in rows})
    if video_ids:
        asset_rows = (
            await session.execute(
                select(m.YytVideoAsset).where(m.YytVideoAsset.video_id.in_(video_ids))
            )
        ).scalars().all()
        asset_map = {asset.video_id: asset for asset in asset_rows}
    teardown_links = await lookup_teardown_reports(video_ids)
    items: list[s.AnalyticsDetailRowOut] = []
    for row in rows:
        asset = asset_map.get(row.video_id)
        teardown = teardown_links.get(row.video_id)
        own_cached = bool(
            asset
            and asset.video_key
            and row.video_path
            and asset.video_source_path == row.video_path
        )
        # 拆解库已存有该成片的原片/播放副本，也算「已有素材」：打开即显示封面
        video_cached = own_cached or bool(
            teardown and (teardown.playback_key or teardown.storage_key)
        )
        cover_cached = bool(
            asset
            and asset.cover_key
            and row.cover_path
            and asset.cover_source_path == row.cover_path
        )
        items.append(
            _detail_row(
                row,
                video_cached=video_cached,
                cover_cached=cover_cached,
                teardown=teardown,
            )
        )
    return s.AnalyticsDetailOut(
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
        total=total,
        items=items,
    )


async def get_video_trend(
    session: AsyncSession,
    *,
    video_id: str,
    start_date: str,
    end_date: str,
) -> s.AnalyticsVideoTrendOut:
    """单个成片在日期区间内的逐日趋势（时间×指标），供素材详情抽屉趋势图。"""
    _validate_range(start_date, end_date)
    vid = video_id.strip()
    if not vid:
        raise BadRequest("缺少成片 ID")
    d = m.YytVideoDaily
    rows = (
        (
            await session.execute(
                select(d)
                .where(d.video_id == vid, d.stat_date >= start_date, d.stat_date <= end_date)
                .order_by(d.stat_date.asc())
            )
        )
        .scalars()
        .all()
    )
    points = [
        s.AnalyticsTrendPointOut(stat_date=row.stat_date, metrics=_detail_metrics(row))
        for row in rows
    ]
    return s.AnalyticsVideoTrendOut(
        video_id=vid, start_date=start_date, end_date=end_date, points=points
    )


async def get_facets(session: AsyncSession) -> s.AnalyticsFacetsOut:
    """筛选项：团队/小组/成员/分类/投放状态/公共标签（来自成片档案）与数据日期范围。"""
    dim = m.YytVideoDim

    async def _options(id_col: Any, name_col: Any) -> list[s.AnalyticsAxisOut]:
        result = await session.execute(
            select(id_col, func.max(name_col)).where(id_col != "").group_by(id_col)
        )
        items = [
            s.AnalyticsAxisOut(key=str(key), label=str(label or key)) for key, label in result.all()
        ]
        items.sort(key=lambda item: item.label)
        return items

    teams = await _options(dim.team_id, dim.team_name)
    groups = await _options(dim.group_id, dim.group_name)
    authors = await _options(dim.author_id, dim.author_name)

    async def _distinct(col: Any) -> list[str]:
        values = (
            (await session.execute(select(col).where(col != "").distinct().order_by(col)))
            .scalars()
            .all()
        )
        return [str(value) for value in values if value]

    cate1 = await _distinct(dim.cate1)
    cate2 = await _distinct(dim.cate2)
    cate3 = await _distinct(dim.cate3)
    statuses = await _distinct(dim.launch_status_text)

    tag_rows = (await session.execute(select(dim.tags))).scalars().all()
    tags: dict[str, s.AnalyticsTagOut] = {}
    for row_tags in tag_rows:
        if not isinstance(row_tags, list):
            continue
        for tag in row_tags:
            if not isinstance(tag, dict):
                continue
            tag_id = str(tag.get("id") or "")
            if not tag_id or tag_id in tags:
                continue
            tags[tag_id] = s.AnalyticsTagOut(
                id=tag_id,
                name=str(tag.get("name") or ""),
                group_id=str(tag.get("groupId") or ""),
                group_name=str(tag.get("groupName") or ""),
            )
    daily = m.YytVideoDaily
    bounds = (
        await session.execute(select(func.min(daily.stat_date), func.max(daily.stat_date)))
    ).one()
    return s.AnalyticsFacetsOut(
        teams=teams,
        groups=groups,
        authors=authors,
        cate1=cate1,
        cate2=cate2,
        cate3=cate3,
        statuses=statuses,
        tags=sorted(tags.values(), key=lambda tag: (tag.group_name, tag.name)),
        data_start_date=bounds[0] or None,
        data_end_date=bounds[1] or None,
    )
