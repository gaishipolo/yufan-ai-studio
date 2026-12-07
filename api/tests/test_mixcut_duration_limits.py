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


def _config(count: int = 3) -> MixcutOrderConfig:
    return MixcutOrderConfig(
        segments=[
            MixcutOrderSegment(key=f"s{index}", category_id=f"cat_s{index}")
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
):
    monkeypatch.setattr(orders_module, "get_scope_limits", lambda: limits)
    service = MixcutOrderService.__new__(MixcutOrderService)
    return service._generate(_config(len(pools)), pools, cut_count, seed)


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