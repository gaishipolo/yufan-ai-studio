"""选材时的两个时长上限：单段素材上限、单条成片总时长上限。

配置入口是 OPS 的混剪分组（`scope_config`）；这里只钉生成行为：
超过单段上限的素材不参与自动选材；一条成片里已知时长之和不超过单条上限；
图片等未知时长素材保持旧行为，不被误伤。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.mixcut import orders as orders_module
from modules.mixcut.frameworks import (
    MixcutFrameworkLimits,
    MixcutOrderConfig,
    MixcutOrderSegment,
)
from modules.mixcut.orders import MixcutOrderService
from modules.mixcut.pools import PoolAsset, SegmentPool
from modules.mixcut.scope_config import ScopeLimits


def _asset(asset_id: str, duration: float | None) -> PoolAsset:
    ref = SimpleNamespace(
        duration_ms=None if duration is None else int(duration * 1000),
        name=asset_id,
        width=1080,
        height=1920,
        has_audio=True,
    )
    return PoolAsset(library_asset_id=asset_id, reference_id=f"ref-{asset_id}", ref=ref)


def _pool(key: str, *durations: float | None) -> SegmentPool:
    return SegmentPool(
        segment_key=key,
        category_id=f"cat_{key}",
        assets=tuple(
            _asset(f"{key}-{index}", duration)
            for index, duration in enumerate(durations)
        ),
    )


def _config(count: int = 3, clip: float | None = None) -> MixcutOrderConfig:
    return MixcutOrderConfig(
        segments=[
            MixcutOrderSegment(
                key=f"s{index}",
                category_id=f"cat_s{index}",
                clip_duration_sec=clip,
            )
            for index in range(count)
        ],
        limits=MixcutFrameworkLimits(asset_max_uses_per_order=1),
    )


def _limits(*, asset: int = 100, cut: int = 1000) -> ScopeLimits:
    return ScopeLimits(
        max_pool=1000,
        max_manual=100,
        asset_max_duration_sec=asset,
        cut_max_duration_sec=cut,
        folder_max_depth=8,
        folder_include_descendants=True,
    )


def _generate(
    monkeypatch: pytest.MonkeyPatch,
    pools: dict[str, SegmentPool],
    *,
    limits: ScopeLimits,
    cut_count: int = 1,
    seed: str = "seed",
    clip: float | None = None,
):
    monkeypatch.setattr(orders_module, "get_scope_limits", lambda: limits)
    service = MixcutOrderService.__new__(MixcutOrderService)
    return service._generate(_config(len(pools), clip=clip), pools, cut_count, seed)


def test_long_asset_is_not_selected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", 40.0, 10.0)}

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=20)
    )

    assert shortage is None
    assert generated[0][0]["assetId"] == "s0-1", "40 秒素材超过单段上限，只能选 10 秒"


def test_cut_total_duration_stays_within_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {
        "s0": _pool("s0", 17.0, 5.0),
        "s1": _pool("s1", 17.0, 5.0),
        "s2": _pool("s2", 17.0, 5.0),
    }

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=30, cut=45)
    )

    assert shortage is None
    assert sum(pick["durationSec"] for pick in generated[0]) <= 45


def test_no_combination_reports_a_shortage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {
        "s0": _pool("s0", 16.0),
        "s1": _pool("s1", 16.0),
        "s2": _pool("s2", 16.0),
    }

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=30, cut=45)
    )

    assert generated == []
    assert shortage is not None
    assert shortage.missing == 1
    assert "时长上限" in shortage.reason


def test_unknown_duration_keeps_old_behavior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", None)}

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=1, cut=1)
    )

    assert shortage is None
    assert generated[0][0]["assetId"] == "s0-0"


def test_segment_clip_duration_reaches_the_picks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", 30.0)}

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=100, cut=100), clip=2.0
    )

    assert shortage is None
    pick = generated[0][0]
    assert pick["clipDurationSec"] == 2.0
    assert pick["startSec"] == 0.0, "入点本批恒为 0：随机入点属于选材策略"
    assert pick["durationSec"] == 2.0, "片段时长就是这一段在成片里占的长度"


def test_picks_have_no_clip_fields_without_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", 30.0)}

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=100, cut=100)
    )

    assert shortage is None
    pick = generated[0][0]
    assert "clipDurationSec" not in pick, "没设片段时长时不写这两个键"
    assert "startSec" not in pick
    assert pick["durationSec"] == 30.0, "默认仍是整段原片"


def test_clip_duration_is_what_the_limits_measure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """40 秒原片只取 2 秒：单段上限 20 秒也该选它。

    上限量的是**用进成片的长度**，不是原片有多长 —— 否则设了片段时长后
    长素材反而选不上。
    """
    pools = {"s0": _pool("s0", 40.0, 10.0)}

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=20, cut=100), clip=2.0
    )

    assert shortage is None
    assert generated[0][0]["assetId"] == "s0-0"


def test_clip_duration_counts_toward_the_cut_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {
        "s0": _pool("s0", 40.0),
        "s1": _pool("s1", 40.0),
        "s2": _pool("s2", 40.0),
    }

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=100, cut=10), clip=2.0
    )

    assert shortage is None, "每段 2 秒，三段共 6 秒，在 10 秒上限内"
    assert sum(pick["durationSec"] for pick in generated[0]) == 6.0


def test_clip_duration_is_capped_by_the_source_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", 1.5)}

    generated, shortage = _generate(
        monkeypatch, pools, limits=_limits(asset=100, cut=100), clip=5.0
    )

    assert shortage is None
    assert generated[0][0]["durationSec"] == 1.5, "片段不能比原片还长"


def test_same_seed_is_reproducible_under_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {
        "s0": _pool("s0", 12.0, 8.0, 5.0),
        "s1": _pool("s1", 12.0, 8.0, 5.0),
        "s2": _pool("s2", 12.0, 8.0, 5.0),
    }
    settings = _limits(asset=30, cut=40)

    first, _ = _generate(monkeypatch, pools, limits=settings, cut_count=3, seed="same")
    second, _ = _generate(monkeypatch, pools, limits=settings, cut_count=3, seed="same")

    assert [
        [pick["assetId"] for pick in cut] for cut in first
    ] == [[pick["assetId"] for pick in cut] for cut in second]

# --------------------------------------------------------------------------- #
# 镜头边界入点（ADR-0004）：只在设了片段时长时生效，且不消耗选材 rng
# --------------------------------------------------------------------------- #


def _generate_with_starts(
    monkeypatch: pytest.MonkeyPatch,
    pools: dict[str, SegmentPool],
    *,
    boundaries: dict[str, list[float]] | None,
    clip: float = 2.0,
    seed: str = "seed",
):
    monkeypatch.setattr(orders_module, "get_scope_limits", lambda: _limits(asset=100, cut=1000))
    service = MixcutOrderService.__new__(MixcutOrderService)
    return service._generate(
        _config(len(pools), clip=clip), pools, 1, seed, boundaries=boundaries
    )


def test_start_comes_from_cached_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    pools = {"s0": _pool("s0", 20.0)}
    boundaries = {"s0-0": [2.0, 5.0, 9.0]}

    generated, shortage = _generate_with_starts(
        monkeypatch, pools, boundaries=boundaries
    )

    assert shortage is None
    pick = generated[0][0]
    assert pick["startSec"] in {2.0, 5.0, 9.0}
    assert pick["durationSec"] == 2.0


def test_start_is_reproducible_and_seed_sensitive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", 20.0)}
    boundaries = {"s0-0": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]}

    first, _ = _generate_with_starts(
        monkeypatch, pools, boundaries=boundaries, seed="same"
    )
    second, _ = _generate_with_starts(
        monkeypatch, pools, boundaries=boundaries, seed="same"
    )
    assert first[0][0]["startSec"] == second[0][0]["startSec"]

    starts = {
        _generate_with_starts(
            monkeypatch, pools, boundaries=boundaries, seed=f"seed-{index}"
        )[0][0][0]["startSec"]
        for index in range(12)
    }
    assert len(starts) > 1, "不同 seed 应该能选到不同的镜头边界"


def test_without_boundaries_starts_at_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    pools = {"s0": _pool("s0", 20.0)}

    generated, shortage = _generate_with_starts(
        monkeypatch, pools, boundaries={}
    )

    assert shortage is None
    assert generated[0][0]["startSec"] == 0.0


def test_short_asset_is_truncated_to_its_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s0": _pool("s0", 1.5)}

    generated, shortage = _generate_with_starts(
        monkeypatch, pools, boundaries={"s0-0": [0.5]}, clip=2.0
    )

    assert shortage is None
    pick = generated[0][0]
    assert pick["startSec"] == 0.0, "没有合法边界时回退 0"
    assert pick["durationSec"] == 1.5, "短素材按实际长度截短"


def test_boundaries_do_not_change_asset_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """入点用独立 rng：加不加边界，同 seed 的资产选择序列必须一致。"""
    pools = {
        "s0": _pool("s0", 10.0, 11.0, 12.0),
        "s1": _pool("s1", 10.0, 11.0, 12.0),
        "s2": _pool("s2", 10.0, 11.0, 12.0),
    }
    selected_boundaries = {
        f"{key}-{index}": [1.0, 3.0, 5.0]
        for key in pools
        for index in range(3)
    }

    plain, _ = _generate_with_starts(monkeypatch, pools, boundaries=None)
    with_start, _ = _generate_with_starts(
        monkeypatch, pools, boundaries=selected_boundaries
    )

    assert [pick["assetId"] for pick in plain[0]] == [
        pick["assetId"] for pick in with_start[0]
    ]
    assert all(pick["startSec"] > 0 for pick in with_start[0])


# --------------------------------------------------------------------------- #
# 整段倍速（ADR-0005）：时长与上限都按**输出**时长算
# --------------------------------------------------------------------------- #


def _generate_speed(
    monkeypatch: pytest.MonkeyPatch,
    pools: dict[str, SegmentPool],
    *,
    speed: float,
    limits: ScopeLimits | None = None,
):
    monkeypatch.setattr(
        orders_module, "get_scope_limits", lambda: limits or _limits(asset=1000, cut=10000)
    )
    config = MixcutOrderConfig(
        segments=[
            MixcutOrderSegment(
                key=key.split("-")[0] if "-" in key else key,
                category_id=f"cat_{key.split('-')[0]}",
                speed=speed,
            )
            for key in pools
        ],
        limits=MixcutFrameworkLimits(asset_max_uses_per_order=1),
    )
    service = MixcutOrderService.__new__(MixcutOrderService)
    return service._generate(config, pools, 1, "speed-seed")


def test_speed_changes_output_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    pools = {"s0": _pool("s0", 30.0)}

    fast, _ = _generate_speed(monkeypatch, pools, speed=2.0)
    normal, _ = _generate_speed(monkeypatch, pools, speed=1.0)
    slow, _ = _generate_speed(monkeypatch, pools, speed=0.5)

    assert fast[0][0]["durationSec"] == 15.0
    assert fast[0][0]["speed"] == 2.0
    assert normal[0][0]["durationSec"] == 30.0
    assert "speed" not in normal[0][0], "默认 1x 不写键，保持旧 picks 形状"
    assert slow[0][0]["durationSec"] == 60.0


def test_single_asset_limit_measures_output_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """40 秒源、单段上限 20 秒：2x 后输出 20 秒，应该可选。"""
    pools = {"s0": _pool("s0", 40.0)}

    generated, shortage = _generate_speed(
        monkeypatch, pools, speed=2.0, limits=_limits(asset=20, cut=1000)
    )

    assert shortage is None
    assert generated[0][0]["assetId"] == "s0-0"
    assert generated[0][0]["durationSec"] == 20.0
