"""内容复盘的纯计算：维度、指标、逻辑约束、加权聚合、lift 与 bootstrap 置信区间。

无数据库依赖，可单测。数据来源是 `review.build_pool` 建好的复盘池。
"""

from __future__ import annotations

import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from core.exceptions import BadRequest
from core.ports.yyt_metrics import YytDailyPoint, YytVideoMetrics

#: 最小样本量：低于它不计算置信区间，只标「样本不足」。
MIN_SAMPLE = 8

#: 维度 → (展示名, 允许对齐的指标)。**非法组合直接拒绝，不在页面兜底。**
#:
#: 约束来自实测反例：结尾手法「无标签」的前 3 秒播放率 lift 0.778、「引导关注」0.870
#: —— 结尾手法不可能影响前 3 秒，这是把不该对齐的两列放在一起算出来的伪相关。
REVIEW_DIMENSIONS: dict[str, tuple[str, frozenset[str]]] = {
    "open": ("手法·开头", frozenset({"rate_3s", "rate_5s"})),
    "form": (
        "创意形式",
        frozenset({"rate_3s", "rate_5s", "rate_10s", "ctr", "cvr", "roi"}),
    ),
    "mid": ("手法·中段", frozenset({"rate_10s", "play_over_rate", "ctr"})),
    "end": ("手法·结尾", frozenset({"cvr", "roi"})),
    "segment_opening": ("段落·开头", frozenset({"rate_3s", "rate_5s"})),
    "segment_middle": ("段落·中段", frozenset({"rate_10s", "play_over_rate", "ctr"})),
    "segment_ending": ("段落·结尾", frozenset({"cvr", "roi"})),
}

#: 指标 → 展示名
REVIEW_METRICS: dict[str, str] = {
    "rate_2s": "前 2 秒播放率",
    "rate_3s": "前 3 秒播放率",
    "rate_5s": "前 5 秒播放率",
    "rate_10s": "前 10 秒播放率",
    "play_over_rate": "完播率",
    "ctr": "点击率",
    "cvr": "转化率",
    "roi": "ROI",
}


@dataclass(frozen=True, slots=True)
class ReviewEntry:
    """复盘池里的一条成片：内容特征 + 投放指标 + 分层维度。

    分层维度全部来自柚柚兔成片档案（按 `yyt_video_id` join），不是拆解侧的
    `product` —— 后者只有 2 个产品加「未关联」，而柚柚兔 `cate3` 有 33 个产品名。
    """

    item_id: str
    yyt_video_id: str
    #: 可读的成片名（来自柚柚兔成片档案 file_name）；裸 item_id 内容人认不出是哪条片子
    video_name: str
    report_id: str
    template_revision: int
    duration_sec: float

    # 内容特征（整条标签是受控词表：创意形式 6 值 / 开头 4 / 中段 3 / 结尾 4）
    form_tags: tuple[str, ...]
    open_tags: tuple[str, ...]
    mid_tags: tuple[str, ...]
    end_tags: tuple[str, ...]
    #: (段落名, stage)；stage ∈ opening / middle / ending
    segments: tuple[tuple[str, str], ...]
    shot_count: int
    first3_shot_count: int
    avg_shot_sec: float
    content_direction: str
    hook_5s: str

    # 投放指标（区间内日明细聚合；比率按播放量加权）
    metrics: YytVideoMetrics

    # 分层维度
    team_name: str
    group_name: str
    author_name: str
    cate1: str
    cate2: str
    cate3: str
    launch_status_text: str
    #: (标签组名, 标签名)；主播在「口播」组里
    tags: tuple[tuple[str, str], ...]
    #: 核心卖点（整条字段）。结构指纹要含卖点集合，默认空便于测试构造。
    core_selling_points: tuple[str, ...] = ()


#: 生命周期分桶：ROI 第 1 天 7.13 → 第 10+ 天 4.55（−36%），而 3s 播放率 40.0% → 42.7%
#: 几乎不变。生命周期效应比任何标签效应（±5–16%）都大，所以不能跨桶直接比。
LIFECYCLE_BUCKETS: dict[str, tuple[int, int]] = {
    "day1_3": (1, 3),
    "day4_7": (4, 7),
    "day8_plus": (8, 10**6),
}

#: 生命周期分桶展示名
LIFECYCLE_BUCKET_LABELS: dict[str, str] = {
    "day1_3": "投放第 1–3 天",
    "day4_7": "投放第 4–7 天",
    "day8_plus": "投放第 8 天及以后",
}


def lifecycle_bucket(day: int) -> str:
    """投放第几天 → 分桶名。"""
    for name, (low, high) in LIFECYCLE_BUCKETS.items():
        if low <= day <= high:
            return name
    return "day8_plus"


def aggregate_daily(
    video_id: str, points: Sequence[YytDailyPoint]
) -> YytVideoMetrics | None:
    """把逐日点聚合成一个成片的指标（与注入口的区间聚合同口径）。

    分段播放率按播放量加权，且**比率缺失的日子从分子分母一起剔除**——只剔分子会让
    分母虚高、比率偏低。
    """
    if not points:
        return None

    def weighted(attr: str) -> float | None:
        numerator = denominator = 0.0
        for point in points:
            value = getattr(point, attr)
            if value is None:
                continue
            numerator += float(value) * point.plays
            denominator += point.plays
        return numerator / denominator if denominator > 0 else None

    return YytVideoMetrics(
        video_id=video_id,
        days=len(points),
        cost=sum(point.cost for point in points),
        pay=sum(point.pay for point in points),
        orders=sum(point.converts for point in points),
        shows=sum(point.shows for point in points),
        clicks=sum(point.clicks for point in points),
        converts=sum(point.converts for point in points),
        plays=sum(point.plays for point in points),
        play_over=sum(point.play_over for point in points),
        likes=0,
        comments=0,
        follows=0,
        rate_2s=weighted("rate_2s"),
        rate_3s=weighted("rate_3s"),
        rate_5s=weighted("rate_5s"),
        rate_10s=weighted("rate_10s"),
    )


def lift_series(
    sliced: Mapping[str, Sequence[ReviewEntry]],
    dimension: str,
    term: str,
    metric: str,
) -> tuple[tuple[str, float], ...]:
    """每个时间片里该取值的 lift；该片里没有这个取值或算不出时跳过。"""
    out: list[tuple[str, float]] = []
    for key in sorted(sliced):
        pool = sliced[key]
        group = [e for e in pool if term in dimension_terms(e, dimension)]
        # 样本量不足的片是噪声，不算进分周一致性：一个周里只有 1–2 条成片的
        # lift 谈不上「同向」，放进来会把 4/4 这道护栏稀释成假象。
        if len(pool) < MIN_SAMPLE or len(group) < MIN_SAMPLE:
            continue
        value = lift_of(pool, group, metric)
        if value is not None:
            out.append((key, value))
    return tuple(out)


def consistency(series: Sequence[tuple[str, float]]) -> tuple[int, int]:
    """(同向片数, 有效片数)。全同向才算稳定，4 片里 3 片同向只能标「不稳定」。

    实测：新鲜猎奇 4/4 周 >1（1.10–1.21）、剧情 4/4 >1、场景种草 3/4 <1。
    """
    if not series:
        return (0, 0)
    ups = sum(1 for _key, value in series if value > 1.0)
    downs = sum(1 for _key, value in series if value < 1.0)
    return (max(ups, downs), len(series))


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_range(start_date: str, end_date: str) -> None:
    """校验统计区间：YYYY-MM-DD 且 start ≤ end，非法直接 400。

    `stat_date` 是 String(10)，不校验的话非法日期或倒序只会静默返回空池，
    前端会把它读成「这段时间没数据」。
    """
    for name, value in (("startDate", start_date), ("endDate", end_date)):
        text = value or ""
        if not _DATE_RE.match(text):
            raise BadRequest(f"{name} 需要 YYYY-MM-DD 格式")
        try:
            date.fromisoformat(text)
        except ValueError as exc:
            raise BadRequest(f"{name} 不是合法日期：{text}") from exc
    if date.fromisoformat(start_date) > date.fromisoformat(end_date):
        raise BadRequest("startDate 不能晚于 endDate")


def validate_alignment(dimension: str, metric: str) -> None:
    """校验「维度 × 指标」组合是否允许对齐，非法直接抛 400。"""
    spec = REVIEW_DIMENSIONS.get(dimension)
    if spec is None:
        raise BadRequest(f"维度不支持：{dimension}")
    if metric not in REVIEW_METRICS:
        raise BadRequest(f"指标不支持：{metric}")
    if metric not in spec[1]:
        allowed = "、".join(sorted(spec[1]))
        raise BadRequest(
            f"「{spec[0]}」不能与「{REVIEW_METRICS[metric]}」对齐（允许：{allowed}）"
            "——跨段落对齐会产出伪相关"
        )


def dimension_terms(entry: ReviewEntry, dimension: str) -> tuple[str, ...]:
    """一条成片在某个维度上的取值（多值、去重保序；无取值返回空元组）。

    同一取值只算一次：标签/段落可能有重名，带重复值进分组会把同一条成片
    在同一格里计两次（n、消耗、分子分母全虚高）。
    """
    if dimension == "open":
        return tuple(dict.fromkeys(entry.open_tags))
    if dimension == "form":
        return tuple(dict.fromkeys(entry.form_tags))
    if dimension == "mid":
        return tuple(dict.fromkeys(entry.mid_tags))
    if dimension == "end":
        return tuple(dict.fromkeys(entry.end_tags))
    if dimension == "segment_opening":
        return tuple(
            dict.fromkeys(label for label, stage in entry.segments if stage == "opening")
        )
    if dimension == "segment_middle":
        return tuple(
            dict.fromkeys(label for label, stage in entry.segments if stage == "middle")
        )
    if dimension == "segment_ending":
        return tuple(
            dict.fromkeys(label for label, stage in entry.segments if stage == "ending")
        )
    raise BadRequest(f"维度不支持：{dimension}")


def metric_components(entry: ReviewEntry, metric: str) -> tuple[float, float] | None:
    """返回该成片在这个指标上的 (分子, 分母)；指标不可算时返回 None。

    比率一律**用聚合后的分子分母重算**，不能把各成片的比率相加或算术平均。
    分段播放率的分母是 `total_play`（实测 72 行判据支持），所以
    `(rate * plays, plays)` 求和后相除就是精确还原。
    """
    m = entry.metrics
    if metric in ("rate_2s", "rate_3s", "rate_5s", "rate_10s"):
        rate = getattr(m, metric)
        if rate is None or m.plays <= 0:
            return None
        return (rate * m.plays, float(m.plays))
    if metric == "play_over_rate":
        return (float(m.play_over), float(m.plays))
    if metric == "ctr":
        return (float(m.clicks), float(m.shows))
    if metric == "cvr":
        return (float(m.converts), float(m.clicks))
    if metric == "roi":
        return (m.pay, m.cost)
    raise BadRequest(f"指标不支持：{metric}")


def aggregate_metric(entries: Sequence[ReviewEntry], metric: str) -> float | None:
    """一组成片的加权指标值；分母为 0 或没有可算的成片时返回 None。"""
    pairs = [p for p in (metric_components(e, metric) for e in entries) if p is not None]
    if not pairs:
        return None
    numerator = sum(p[0] for p in pairs)
    denominator = sum(p[1] for p in pairs)
    return numerator / denominator if denominator > 0 else None


def group_by_dimension(
    pool: Sequence[ReviewEntry], dimension: str
) -> dict[str, list[ReviewEntry]]:
    """按维度取值分组；一条成片多值时进多个组（组间重叠、不可相加）。"""
    buckets: dict[str, list[ReviewEntry]] = {}
    for entry in pool:
        terms = dimension_terms(entry, dimension)
        for term in terms or ("（无取值）",):
            buckets.setdefault(term, []).append(entry)
    return buckets


def lift_of(
    pool: Sequence[ReviewEntry], group: Sequence[ReviewEntry], metric: str
) -> float | None:
    """提升度 = 组内加权指标 ÷ 池内加权指标。"""
    base = aggregate_metric(pool, metric)
    hit = aggregate_metric(group, metric)
    if base is None or hit is None or base == 0:
        return None
    return hit / base


def bootstrap_lift_ci(
    pool: Sequence[ReviewEntry],
    group: Sequence[ReviewEntry],
    metric: str,
    *,
    iterations: int = 1000,
    seed: int = 20261230,
) -> tuple[float, float] | None:
    """成片级 bootstrap 的 lift 95% 区间；样本不足或算不出时返回 None。

    对**整个池**做有放回重采样（一次抽 n 条），组内指标取自同一份重采样中
    属于 group 的条目：group 是 pool 的子集，两者不独立，分别重采样会把组的
    随机占比当成额外方差（group == pool 时真实 lift 恒为 1、区间应为 [1, 1]，
    分别重采样却会展开成一段区间）。**seed 固定**：同一时间范围重复打开，
    结论必须完全一致（可复现是验收口径）。
    """
    if len(pool) < MIN_SAMPLE or len(group) < MIN_SAMPLE:
        return None
    group_ids = {id(entry) for entry in group}
    rows: list[tuple[float, float, bool]] = []
    for entry in pool:
        pair = metric_components(entry, metric)
        if pair is not None:
            rows.append((pair[0], pair[1], id(entry) in group_ids))
    if len(rows) < MIN_SAMPLE or sum(1 for row in rows if row[2]) < MIN_SAMPLE:
        return None
    rng = random.Random(seed)
    values: list[float] = []
    total = len(rows)
    for _ in range(iterations):
        base_num = base_den = 0.0
        hit_num = hit_den = 0.0
        for _ in range(total):
            num, den, in_group = rows[rng.randrange(total)]
            base_num += num
            base_den += den
            if in_group:
                hit_num += num
                hit_den += den
        if base_den <= 0 or hit_den <= 0:
            continue
        base = base_num / base_den
        if base == 0:
            continue
        values.append((hit_num / hit_den) / base)
    if not values:
        return None
    values.sort()
    low = values[int(len(values) * 0.025)]
    high = values[min(len(values) - 1, int(len(values) * 0.975))]
    return (low, high)


def is_significant(ci: tuple[float, float] | None) -> bool:
    """置信区间不含 1.0 才算显著。区间缺失（样本不足）一律不算。"""
    if ci is None:
        return False
    return ci[0] > 1.0 or ci[1] < 1.0


def alignment_table() -> Mapping[str, tuple[str, tuple[str, ...]]]:
    """给接口层用的可读对照表：维度 → (展示名, 允许的指标展示名)。"""
    return {
        key: (spec[0], tuple(REVIEW_METRICS[m] for m in sorted(spec[1])))
        for key, spec in REVIEW_DIMENSIONS.items()
    }
