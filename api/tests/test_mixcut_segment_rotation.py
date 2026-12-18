"""同段素材轮换优先（默认规则，不新增开关）。

用户 2026-12-18 确认：同一段位内优先把没用过的素材轮着用，够覆盖时全部用上；
素材不够时才重复，并且尽量均匀（如 3 条素材出 5 条 → 2/2/1）。
组合唯一、同成片同区间、时长上限与 `assetMaxUsesPerOrder` 硬上限保持不变。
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


def _asset(asset_id: str, duration: float = 2.0) -> PoolAsset:
    ref = SimpleNamespace(
        duration_ms=int(duration * 1000),
        name=asset_id,
        width=1080,
        height=1920,
        has_audio=True,
    )
    return PoolAsset(
        library_asset_id=asset_id, reference_id=f"ref-{asset_id}", ref=ref
    )


def _pool(key: str, count: int) -> SegmentPool:
    return SegmentPool(
        segment_key=key,
        category_id=f"cat_{key}",
        assets=tuple(_asset(f"{key}-{index}") for index in range(count)),
    )


def _config(*, cap: int = 0) -> MixcutOrderConfig:
    return MixcutOrderConfig(
        segments=[
            MixcutOrderSegment(key="s0", category_id="cat_s0"),
            MixcutOrderSegment(key="s1", category_id="cat_s1"),
        ],
        limits=MixcutFrameworkLimits(asset_max_uses_per_order=cap),
    )


def _generate(
    monkeypatch: pytest.MonkeyPatch,
    *,
    front: int,
    middle: int,
    cut_count: int,
    seed: str,
    cap: int = 0,
    usage: dict[str, int] | None = None,
    prior_picks: list[list[dict[str, object]]] | None = None,
):
    limits = ScopeLimits(
        max_pool=1000,
        max_manual=100,
        asset_max_duration_sec=100,
        cut_max_duration_sec=1000,
        folder_max_depth=8,
        folder_include_descendants=True,
    )
    monkeypatch.setattr(orders_module, "get_scope_limits", lambda: limits)
    service = MixcutOrderService.__new__(MixcutOrderService)
    pools = {"s0": _pool("s0", front), "s1": _pool("s1", middle)}
    return service._generate(
        _config(cap=cap),
        pools,
        cut_count,
        seed,
        usage=usage,
        prior_picks=prior_picks or (),
    )


def _by_segment(generated: list[list[dict[str, object]]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"s0": [], "s1": []}
    for picks in generated:
        for pick in picks:
            out[str(pick["segmentKey"])].append(str(pick["assetId"]))
    return out


@pytest.mark.parametrize("seed", ["rotation-a", "rotation-b", "rotation-c"])
def test_enough_assets_are_all_used_once(
    monkeypatch: pytest.MonkeyPatch, seed: str
) -> None:
    generated, shortage = _generate(
        monkeypatch, front=5, middle=10, cut_count=5, seed=seed
    )

    assert shortage is None
    assert len(generated) == 5
    by = _by_segment(generated)
    assert sorted(by["s0"]) == [f"s0-{index}" for index in range(5)]
    assert len(set(by["s1"])) == 5
    # 组合唯一规则保持
    signatures = [
        MixcutOrderService._combo_signature(picks) for picks in generated
    ]
    assert len(set(signatures)) == 5


def test_short_pool_repeats_evenly(monkeypatch: pytest.MonkeyPatch) -> None:
    generated, shortage = _generate(
        monkeypatch, front=3, middle=10, cut_count=5, seed="rotation-short"
    )

    assert shortage is None
    assert len(generated) == 5
    by = _by_segment(generated)
    counts = sorted(by["s0"].count(f"s0-{index}") for index in range(3))
    assert counts == [1, 2, 2]
    assert len(set(by["s1"])) == 5
    assert (
        len({MixcutOrderService._combo_signature(picks) for picks in generated}) == 5
    )


def test_hard_cap_still_blocks_beyond_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated, shortage = _generate(
        monkeypatch, front=5, middle=2, cut_count=3, seed="rotation-cap", cap=1
    )

    assert len(generated) == 2
    assert shortage is not None


def test_remake_prefers_assets_unused_in_same_segment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prior_picks: list[list[dict[str, object]]] = [
        [
            {"segmentKey": "s0", "assetId": "s0-0"},
            {"segmentKey": "s1", "assetId": "s1-1"},
        ],
        [
            {"segmentKey": "s0", "assetId": "s0-1"},
            {"segmentKey": "s1", "assetId": "s1-2"},
        ],
    ]
    usage = {"s0-0": 1, "s0-1": 1, "s1-1": 1, "s1-2": 1}
    generated, shortage = _generate(
        monkeypatch,
        front=3,
        middle=10,
        cut_count=1,
        seed="rotation-remake",
        usage=usage,
        prior_picks=prior_picks,
    )

    assert shortage is None
    picks = {str(pick["segmentKey"]): str(pick["assetId"]) for pick in generated[0]}
    assert picks["s0"] == "s0-2"
    assert picks["s1"] not in {"s1-1", "s1-2"}
