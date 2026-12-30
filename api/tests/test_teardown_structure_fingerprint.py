"""结构指纹（Jaccard 相似度）与「同结构不同钩子」成片对。"""

from __future__ import annotations

import pytest

from core.ports.yyt_metrics import YytVideoMetrics
from modules.teardown.review_math import ReviewEntry
from modules.teardown.structure_fingerprint import (
    DEFAULT_MIN_SIMILARITY,
    find_variable_pairs,
    fingerprint,
    jaccard,
)


def _entry(
    item_id: str,
    *,
    open_tags: tuple[str, ...] = ("痛点提问",),
    form_tags: tuple[str, ...] = ("口播",),
    mid_tags: tuple[str, ...] = ("对比演示",),
    end_tags: tuple[str, ...] = ("限时活动",),
    segments: tuple[tuple[str, str], ...] = (
        ("引出产品", "opening"),
        ("卖点强化", "middle"),
    ),
    selling_points: tuple[str, ...] = ("聚拢挺拔",),
    cost: float = 1000.0,
) -> ReviewEntry:
    return ReviewEntry(
        item_id=item_id,
        yyt_video_id="v-" + item_id,
        video_name="name-" + item_id,
        report_id="r-" + item_id,
        template_revision=5,
        duration_sec=60.0,
        form_tags=form_tags,
        open_tags=open_tags,
        mid_tags=mid_tags,
        end_tags=end_tags,
        segments=segments,
        shot_count=20,
        first3_shot_count=1,
        avg_shot_sec=3.0,
        content_direction="",
        hook_5s="",
        metrics=YytVideoMetrics(
            video_id="v", days=1, cost=cost, pay=500.0, orders=1, shows=100, clicks=5,
            converts=1, plays=100, play_over=1, likes=0, comments=0, follows=0,
            rate_2s=50.0, rate_3s=40.0, rate_5s=30.0, rate_10s=20.0,
        ),
        team_name="", group_name="", author_name="", cate1="", cate2="", cate3="",
        launch_status_text="", tags=(),
        core_selling_points=selling_points,
    )


def test_fingerprint_excludes_the_swapped_variable() -> None:
    a = _entry("a", open_tags=("痛点提问",))
    b = _entry("b", open_tags=("新鲜猎奇",))
    assert fingerprint(a) == fingerprint(b)
    # 换掉中段手法，结构要素就不同了
    c = _entry("c", mid_tags=("使用体验",))
    assert fingerprint(a) != fingerprint(c)


def test_fingerprint_keeps_open_tags_when_another_variable_is_swapped() -> None:
    a = _entry("a", open_tags=("痛点提问",))
    b = _entry("b", open_tags=("新鲜猎奇",))
    # 换开头手法：exclude=open 时忽略 open；换别的变量时 open 必须参与结构
    assert fingerprint(a, exclude="open") == fingerprint(b, exclude="open")
    assert fingerprint(a, exclude="form") != fingerprint(b, exclude="form")
    assert fingerprint(a, exclude="end") != fingerprint(b, exclude="end")


def test_jaccard_basics() -> None:
    a = frozenset({("mid", "x"), ("end", "y")})
    b = frozenset({("mid", "x"), ("end", "z")})
    assert jaccard(a, b) == pytest.approx(1 / 3)
    assert jaccard(a, frozenset()) == 0.0


def test_same_structure_different_open_tags_yields_pairs() -> None:
    entries = [
        _entry("a", open_tags=("痛点提问",), cost=1000.0),
        _entry("b", open_tags=("新鲜猎奇",), cost=800.0),
    ]
    pairs = find_variable_pairs(entries, variable="open")
    assert len(pairs) == 1
    pair = pairs[0]
    assert pair.similarity >= DEFAULT_MIN_SIMILARITY
    assert {pair.left_value, pair.right_value} == {("痛点提问",), ("新鲜猎奇",)}


def test_same_variable_is_not_a_pair() -> None:
    assert find_variable_pairs([_entry("a"), _entry("b")], variable="open") == []


def test_low_cost_entries_are_outside_the_pool() -> None:
    entries = [
        _entry("a", open_tags=("痛点提问",), cost=1000.0),
        _entry("b", open_tags=("新鲜猎奇",), cost=100.0),
    ]
    assert find_variable_pairs(entries, variable="open") == []


def test_entries_without_variable_value_are_skipped() -> None:
    entries = [
        _entry("a", open_tags=("痛点提问",), cost=1000.0),
        _entry("b", open_tags=(), cost=1000.0),
    ]
    assert find_variable_pairs(entries, variable="open") == []


def test_dissimilar_structure_blocks_the_pair() -> None:
    entries = [
        _entry("a", open_tags=("痛点提问",)),
        _entry(
            "b",
            open_tags=("新鲜猎奇",),
            mid_tags=("使用体验",),
            end_tags=("引导关注",),
            segments=(("结尾收束", "ending"),),
            selling_points=("亲肤透气",),
        ),
    ]
    assert find_variable_pairs(entries, variable="open") == []


def test_unknown_variable_raises() -> None:
    with pytest.raises(ValueError):
        find_variable_pairs([_entry("a")], variable="nope")
