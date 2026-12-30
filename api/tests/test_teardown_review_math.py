"""内容复盘纯计算：逻辑约束、加权聚合、lift 与 bootstrap 置信区间。"""

from __future__ import annotations

import pytest

from core.exceptions import BadRequest
from core.ports.yyt_metrics import YytDailyPoint, YytVideoMetrics
from modules.teardown.review_math import (
    MIN_SAMPLE,
    ReviewEntry,
    aggregate_daily,
    aggregate_metric,
    bootstrap_lift_ci,
    consistency,
    dimension_terms,
    group_by_dimension,
    is_significant,
    lifecycle_bucket,
    lift_of,
    lift_series,
    validate_alignment,
    validate_range,
)


def _metrics(
    video_id: str,
    *,
    cost: float = 1000.0,
    pay: float = 5000.0,
    shows: int = 1000,
    clicks: int = 50,
    converts: int = 10,
    plays: int = 1000,
    play_over: int = 5,
    rate_3s: float | None = 40.0,
    rate_5s: float | None = 30.0,
    rate_10s: float | None = 20.0,
    rate_2s: float | None = 50.0,
) -> YytVideoMetrics:
    return YytVideoMetrics(
        video_id=video_id,
        days=10,
        cost=cost,
        pay=pay,
        orders=converts,
        shows=shows,
        clicks=clicks,
        converts=converts,
        plays=plays,
        play_over=play_over,
        likes=1,
        comments=1,
        follows=1,
        rate_2s=rate_2s,
        rate_3s=rate_3s,
        rate_5s=rate_5s,
        rate_10s=rate_10s,
    )


def _entry(
    item_id: str,
    *,
    open_tags: tuple[str, ...] = (),
    end_tags: tuple[str, ...] = (),
    segments: tuple[tuple[str, str], ...] = (),
    **metric_kwargs: object,
) -> ReviewEntry:
    return ReviewEntry(
        item_id=item_id,
        yyt_video_id=f"v-{item_id}",
        video_name=f"name-{item_id}",
        report_id=f"r-{item_id}",
        template_revision=5,
        duration_sec=60.0,
        form_tags=("口播",),
        open_tags=open_tags,
        mid_tags=(),
        end_tags=end_tags,
        segments=segments,
        shot_count=20,
        first3_shot_count=1,
        avg_shot_sec=3.0,
        content_direction="剧情种草",
        hook_5s="钩子",
        metrics=_metrics(f"v-{item_id}", **metric_kwargs),  # type: ignore[arg-type]
        team_name="内容团队",
        group_name="A 中台组",
        author_name="丁丽楠",
        cate1="成片",
        cate2="官方号",
        cate3="2611（紫霞仙子）",
        launch_status_text="投放中",
        tags=(("口播", "丁慧"),),
    )


def test_illegal_alignment_is_rejected() -> None:
    """结尾手法不能跟前 3 秒留存对齐：实测这个组合会产出 0.778 的伪相关。"""
    with pytest.raises(BadRequest):
        validate_alignment("end", "rate_3s")
    with pytest.raises(BadRequest):
        validate_alignment("mid", "rate_3s")
    with pytest.raises(BadRequest):
        validate_alignment("open", "roi")
    with pytest.raises(BadRequest):
        validate_alignment("segment_ending", "rate_5s")
    with pytest.raises(BadRequest):
        validate_alignment("nope", "rate_3s")
    with pytest.raises(BadRequest):
        validate_alignment("open", "nope")


def test_legal_alignment_passes() -> None:
    validate_alignment("open", "rate_3s")
    validate_alignment("open", "rate_5s")
    validate_alignment("form", "roi")
    validate_alignment("mid", "play_over_rate")
    validate_alignment("end", "cvr")
    validate_alignment("segment_opening", "rate_3s")
    validate_alignment("segment_middle", "ctr")
    validate_alignment("segment_ending", "roi")


def test_ratio_uses_pooled_numerator_not_arithmetic_mean() -> None:
    """比率必须用聚合后的分子分母重算：算术平均会给出 30，加权是 14。"""
    small = _entry("a", rate_3s=50.0, plays=100)
    big = _entry("b", rate_3s=10.0, plays=900)
    assert aggregate_metric([small, big], "rate_3s") == pytest.approx(14.0)
    # 可加项求和后相除
    assert aggregate_metric([small, big], "roi") == pytest.approx(
        (small.metrics.pay + big.metrics.pay) / (small.metrics.cost + big.metrics.cost)
    )


def test_metric_undefined_entries_are_dropped() -> None:
    """比率缺失或分母为 0 的成片不进分子也不进分母。"""
    ok = _entry("a", rate_3s=40.0, plays=1000)
    no_rate = _entry("b", rate_3s=None, plays=1000)
    no_play = _entry("c", rate_3s=40.0, plays=0)
    assert aggregate_metric([ok, no_rate, no_play], "rate_3s") == pytest.approx(40.0)
    assert aggregate_metric([no_rate, no_play], "rate_3s") is None


def test_dimension_terms_split_segments_by_stage() -> None:
    entry = _entry(
        "a",
        open_tags=("痛点提问", "新鲜猎奇"),
        segments=(("引出产品", "opening"), ("卖点强化", "middle"), ("引导直播间", "ending")),
    )
    assert dimension_terms(entry, "open") == ("痛点提问", "新鲜猎奇")
    assert dimension_terms(entry, "segment_opening") == ("引出产品",)
    assert dimension_terms(entry, "segment_middle") == ("卖点强化",)
    assert dimension_terms(entry, "segment_ending") == ("引导直播间",)


def test_group_by_dimension_keeps_multi_valued_entries_in_each_group() -> None:
    pool = [
        _entry("a", open_tags=("痛点提问", "新鲜猎奇")),
        _entry("b", open_tags=("痛点提问",)),
        _entry("c"),
    ]
    groups = group_by_dimension(pool, "open")
    assert set(groups) == {"（无取值）", "新鲜猎奇", "痛点提问"}
    # 一条多值成片进多个组：组间重叠、不可相加
    assert len(groups["痛点提问"]) == 2
    assert len(groups["新鲜猎奇"]) == 1
    assert len(groups["（无取值）"]) == 1


def test_dimension_terms_and_grouping_dedupe_repeats() -> None:
    """重复的标签名 / 同名段落只算一次，不把同一条成片在同一格计两次。"""
    entry = _entry(
        "dup",
        open_tags=("痛点提问", "痛点提问"),
        segments=(("引出产品", "opening"), ("引出产品", "opening")),
    )
    assert dimension_terms(entry, "open") == ("痛点提问",)
    assert dimension_terms(entry, "segment_opening") == ("引出产品",)
    groups = group_by_dimension([entry], "open")
    assert groups["痛点提问"] == [entry]


def test_lift_and_bootstrap_ci() -> None:
    pool = [_entry(f"p{i}", open_tags=("痛点提问",)) for i in range(20)]
    group = [_entry(f"g{i}", open_tags=("新鲜猎奇",), rate_3s=56.0) for i in range(12)]
    pool.extend(group)
    base = aggregate_metric(pool, "rate_3s")
    hit = aggregate_metric(group, "rate_3s")
    assert base is not None and hit is not None
    assert lift_of(pool, group, "rate_3s") == pytest.approx(hit / base)

    ci = bootstrap_lift_ci(pool, group, "rate_3s")
    assert ci is not None
    assert ci[0] < ci[1]
    assert is_significant(ci)
    # 同 seed 可复现：同一时间范围重复打开，结论必须完全一致
    assert bootstrap_lift_ci(pool, group, "rate_3s") == ci


def test_bootstrap_ci_is_degenerate_when_group_is_whole_pool() -> None:
    """组 = 整个池时 lift 恒为 1：池内联合重采样下区间应恒为 [1, 1]。"""
    pool = [
        _entry(f"p{i}", open_tags=("痛点提问",), rate_3s=40.0 + (i % 3)) for i in range(20)
    ]
    ci = bootstrap_lift_ci(pool, list(pool), "rate_3s")
    assert ci == (1.0, 1.0)


def _point(stat_date: str, *, cost: float, plays: int, rate_3s: float | None) -> YytDailyPoint:
    return YytDailyPoint(
        stat_date=stat_date,
        cost=cost,
        pay=cost * 5.0,
        shows=plays,
        clicks=5,
        converts=1,
        plays=plays,
        play_over=1,
        rate_2s=50.0,
        rate_3s=rate_3s,
        rate_5s=30.0,
        rate_10s=20.0,
    )


def test_lifecycle_bucket() -> None:
    assert lifecycle_bucket(1) == "day1_3"
    assert lifecycle_bucket(3) == "day1_3"
    assert lifecycle_bucket(4) == "day4_7"
    assert lifecycle_bucket(7) == "day4_7"
    assert lifecycle_bucket(8) == "day8_plus"
    assert lifecycle_bucket(999) == "day8_plus"


def test_aggregate_daily_weights_rates_and_drops_missing_days() -> None:
    """加权 (50*100 + 10*900)/(100+900)=14；比率缺失的日子分子分母都不进。"""
    points = [
        _point("2026-12-01", cost=100.0, plays=100, rate_3s=50.0),
        _point("2026-12-02", cost=100.0, plays=900, rate_3s=10.0),
        _point("2026-12-03", cost=100.0, plays=500, rate_3s=None),
    ]
    metrics = aggregate_daily("v1", points)
    assert metrics is not None
    assert metrics.days == 3
    assert metrics.cost == pytest.approx(300.0)
    assert metrics.plays == 1500
    assert metrics.rate_3s == pytest.approx(14.0)
    assert aggregate_daily("v1", []) is None


def test_lift_series_and_consistency() -> None:
    """三片里两片同向 → 2/3，只能标「不稳定」。"""

    def pool(term: str, rate: float) -> list[ReviewEntry]:
        return [
            _entry(f"{term}-{i}", open_tags=(term,), rate_3s=rate, plays=1000)
            for i in range(10)
        ]

    sliced = {
        "w1": pool("新鲜猎奇", 50.0) + pool("痛点提问", 40.0),
        "w2": pool("新鲜猎奇", 50.0) + pool("痛点提问", 40.0),
        "w3": pool("新鲜猎奇", 30.0) + pool("痛点提问", 40.0),
    }
    series = lift_series(sliced, "open", "新鲜猎奇", "rate_3s")
    assert [key for key, _ in series] == ["w1", "w2", "w3"]
    # 池内加权 45（w1/w2）与 35（w3）
    assert series[0][1] == pytest.approx(50.0 / 45.0)
    assert series[2][1] == pytest.approx(30.0 / 35.0)
    assert consistency(series) == (2, 3)
    assert consistency([]) == (0, 0)



def test_lift_series_skips_small_slices() -> None:
    """某一周只有 1-2 条成片时，它的 lift 是噪声，不能进分周一致性。"""

    def pool(term: str, rate: float, n: int) -> list[ReviewEntry]:
        return [
            _entry(f"{term}-{i}", open_tags=(term,), rate_3s=rate, plays=1000) for i in range(n)
        ]

    sliced = {
        "w1": pool("新鲜猎奇", 50.0, 10) + pool("痛点提问", 40.0, 10),
        "w2": pool("新鲜猎奇", 50.0, 10) + pool("痛点提问", 40.0, 10),
        # 这一周该取值只有 1 条成片
        "w3": pool("新鲜猎奇", 30.0, 1) + pool("痛点提问", 40.0, 10),
    }
    series = lift_series(sliced, "open", "新鲜猎奇", "rate_3s")
    assert [key for key, _ in series] == ["w1", "w2"]


def test_validate_range_rejects_bad_input() -> None:
    validate_range("2026-12-01", "2026-12-27")
    for bad in ("2026-13-45", "2026/12/01", "20261201", "", "2026-12-1"):
        with pytest.raises(BadRequest):
            validate_range(bad, "2026-12-27")
        with pytest.raises(BadRequest):
            validate_range("2026-12-01", bad)
    with pytest.raises(BadRequest):
        validate_range("2026-12-27", "2026-12-01")


def test_small_sample_gives_no_interval() -> None:
    pool = [_entry(f"p{i}") for i in range(20)]
    group = [_entry(f"g{i}", open_tags=("新鲜猎奇",)) for i in range(MIN_SAMPLE - 1)]
    assert bootstrap_lift_ci(pool, group, "rate_3s") is None
    assert not is_significant(None)
