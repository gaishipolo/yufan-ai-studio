"""素材去重 A：成片之间的源区间重合率与拒绝采样。

钉住这些口径（A1 验收）：

- 档位边界：50% 允许、51% 拒绝；10% 允许、11% 拒绝（纯 helper，不靠随机）；
- 源区间：有片段时长按 `startSec/clipDurationSec`，无片段时长按整条原片；
  同一素材的不同区间不误判；
- 时长未知时保守处理：同素材按完全重合，分母只算已知源长度；分母为 0 且
  有共同素材时比例是 1.0；
- `prior` 口径：只有未废弃的其它 cuts 参与；update 重建时只跟本次 generated
  比；retry 不重选；
- `estimate`/`create` 共用算法与 seed；被挡住时两边的 reason 都含「重合率」。
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset

from modules.mixcut import orders as orders_module
from modules.mixcut.frameworks import (
    MixcutDedupe,
    MixcutFrameworkConfig,
    MixcutFrameworkLimits,
    MixcutOrderConfig,
    MixcutOrderSegment,
    as_framework_config,
    as_order_config,
)
from modules.mixcut.orders import _OVERLAP_LIMIT, MixcutOrderService
from modules.mixcut.pools import PoolAsset, SegmentPool
from modules.mixcut.scope_config import ScopeLimits

API = "/api/v1"


# --------------------------------------------------------------------------- #
# 纯 helper：源区间、重合比例、档位边界
# --------------------------------------------------------------------------- #


def _pick(
    asset_id: str,
    *,
    duration: float | None = 10.0,
    clip: float | None = None,
    start: float = 0.0,
    speed: float = 1.0,
) -> dict[str, Any]:
    """最小 pick：只放重合计算会读的字段。"""
    pick: dict[str, Any] = {"assetId": asset_id, "durationSec": duration}
    if clip is not None:
        pick["clipDurationSec"] = clip
        pick["startSec"] = start
    if speed != 1:
        pick["speed"] = speed
    return pick


def test_source_span_uses_the_clip_window_or_the_whole_asset() -> None:
    assert MixcutOrderService._source_span(
        _pick("a", clip=5.0, start=2.0, speed=2.0)
    ) == (2.0, 7.0), "片段区间按源时间算，倍速不改变源长度"
    assert MixcutOrderService._source_span(
        _pick("a", duration=12.0, speed=2.0)
    ) == (0.0, 24.0), "整条原片的源长度 = durationSec * speed"
    assert MixcutOrderService._source_span(_pick("a", duration=None)) is None


def test_overlap_thresholds_allow_equal_and_reject_above() -> None:
    # 新成片源长度 10 秒，往 prior 的 [0, 5] 里重合 5 秒 = 50%。
    half = [_pick("a", duration=10.0)]
    prior_half = [[_pick("a", clip=5.0)]]
    ratio = MixcutOrderService._overlap_ratio(half, prior_half)
    assert ratio == pytest.approx(0.5)
    assert ratio <= _OVERLAP_LIMIT["weakest"], "50% 档位允许正好 50%"
    assert ratio > _OVERLAP_LIMIT["weak"], "40% 档位拒绝 50%"

    # 5.1/10 = 51%：50% 档位必须拒绝。
    ratio_above = MixcutOrderService._overlap_ratio(
        [_pick("a", duration=10.0)], [[_pick("a", clip=5.1)]]
    )
    assert ratio_above == pytest.approx(0.51)
    assert ratio_above > _OVERLAP_LIMIT["weakest"]

    # strongest 10%：10% 允许、11% 拒绝。
    at_ten = MixcutOrderService._overlap_ratio(
        [_pick("a", duration=10.0)], [[_pick("a", clip=1.0)]]
    )
    above_ten = MixcutOrderService._overlap_ratio(
        [_pick("a", duration=10.0)], [[_pick("a", clip=1.1)]]
    )
    assert at_ten == pytest.approx(0.10)
    assert at_ten <= _OVERLAP_LIMIT["strongest"]
    assert above_ten == pytest.approx(0.11)
    assert above_ten > _OVERLAP_LIMIT["strongest"]


def test_overlap_limit_mapping_matches_the_tiers() -> None:
    assert _OVERLAP_LIMIT == {
        "none": None,
        "weakest": 0.50,
        "weak": 0.40,
        "mid": 0.30,
        "strong": 0.20,
        "strongest": 0.10,
    }


def test_overlap_intersects_intervals_of_the_same_asset() -> None:
    new = [_pick("a", clip=10.0, start=0.0)]

    assert MixcutOrderService._overlap_ratio(
        new, [[_pick("a", clip=5.0, start=8.0)]]
    ) == pytest.approx(0.2), "只有 [8,10] 这 2 秒相交"
    assert MixcutOrderService._overlap_ratio(
        new, [[_pick("a", clip=5.0, start=10.0)]]
    ) == 0.0, "同一素材的不同区间不算重合"
    assert MixcutOrderService._overlap_ratio(
        new, [[_pick("b", clip=10.0, start=0.0)]]
    ) == 0.0, "不同素材不参与"


def test_overlap_takes_the_max_across_prior_cuts() -> None:
    new = [_pick("a", duration=10.0)]
    prior = [
        [_pick("a", clip=2.0)],
        [_pick("a", clip=6.0)],
    ]

    assert MixcutOrderService._overlap_ratio(new, prior) == pytest.approx(0.6)


def test_unknown_duration_is_conservative() -> None:
    # 新 pick 时长未知、素材与 prior 相同：按完全重合处理（因子为 1.0）。
    assert MixcutOrderService._overlap_ratio(
        [_pick("a", duration=None)], [[_pick("a", duration=10.0)]]
    ) == 1.0, "分母为 0 且有共同素材 → 1.0"
    # prior 时长未知、新 pick 已知：同样保守按完全重合。
    assert MixcutOrderService._overlap_ratio(
        [_pick("a", duration=10.0)], [[_pick("a", duration=None)]]
    ) == 1.0
    # 未知时长的素材与 prior 没有交集：不能凭空判重合。
    assert MixcutOrderService._overlap_ratio(
        [_pick("a", duration=None)], [[_pick("b", duration=10.0)]]
    ) == 0.0
    # 分母只算已知新源：未知素材不在 prior 里时，5/10 = 50%。
    new = [_pick("a", duration=10.0), _pick("b", duration=None)]
    assert MixcutOrderService._overlap_ratio(
        new, [[_pick("a", clip=5.0)]]
    ) == pytest.approx(0.5)


# --------------------------------------------------------------------------- #
# 配置模型：dedupe 默认 none，框架与工单互转时不丢
# --------------------------------------------------------------------------- #


def test_dedupe_defaults_to_none_for_old_configs() -> None:
    config = MixcutOrderConfig.model_validate(
        {
            "schemaVersion": 2,
            "segments": [{"key": "s1", "categoryId": "cat_front"}],
        }
    )

    assert config.dedupe.overlap == "none"


def test_dedupe_survives_framework_and_order_conversion() -> None:
    framework = MixcutFrameworkConfig(
        segments=[MixcutOrderSegment(key="s1", category_id="cat_front")],
        dedupe=MixcutDedupe(overlap="strong"),
    )

    order = as_order_config(framework)
    assert order.dedupe.overlap == "strong"

    back = as_framework_config(order)
    assert back.dedupe.overlap == "strong"


# --------------------------------------------------------------------------- #
# _generate：拒绝采样与 prior
# --------------------------------------------------------------------------- #


def _asset(asset_id: str, duration: float | None) -> PoolAsset:
    ref = SimpleNamespace(
        duration_ms=None if duration is None else int(duration * 1000),
        name=asset_id,
        width=1080,
        height=1920,
        has_audio=True,
    )
    return PoolAsset(
        library_asset_id=asset_id, reference_id=f"ref-{asset_id}", ref=ref
    )


def _pool(key: str, *durations: float | None) -> SegmentPool:
    return SegmentPool(
        segment_key=key,
        category_id=f"cat_{key}",
        assets=tuple(
            _asset(f"{key}-{index}", duration)
            for index, duration in enumerate(durations)
        ),
    )


def _config(
    *, overlap: str = "none", cap: int = 1
) -> MixcutOrderConfig:
    return MixcutOrderConfig(
        segments=[MixcutOrderSegment(key="s1", category_id="cat_front")],
        limits=MixcutFrameworkLimits(asset_max_uses_per_order=cap),
        dedupe=MixcutDedupe(overlap=overlap),  # type: ignore[arg-type]
    )


def _limits() -> ScopeLimits:
    return ScopeLimits(
        max_pool=1000,
        max_manual=100,
        asset_max_duration_sec=100,
        cut_max_duration_sec=1000,
        folder_max_depth=8,
        folder_include_descendants=True,
    )


def _service_generate(
    monkeypatch: pytest.MonkeyPatch,
    pools: dict[str, SegmentPool],
    *,
    config: MixcutOrderConfig,
    prior_picks: list[list[dict[str, object]]] | None = None,
    cut_count: int = 1,
    seed: str = "seed",
):
    monkeypatch.setattr(orders_module, "get_scope_limits", _limits)
    service = MixcutOrderService.__new__(MixcutOrderService)
    limit = _OVERLAP_LIMIT[config.dedupe.overlap]
    return service._generate(
        config,
        pools,
        cut_count,
        seed,
        prior_picks=prior_picks or [],
        overlap_limit=limit,
    )


def test_generate_skips_a_candidate_that_overlaps_a_prior_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s1": _pool("s1", 10.0, 10.0)}
    prior = [[{"assetId": "s1-0", "durationSec": 10.0}]]

    generated, shortage = _service_generate(
        monkeypatch, pools, config=_config(overlap="strongest", cap=2), prior_picks=prior
    )

    assert shortage is None
    assert generated[0][0]["assetId"] == "s1-1", "同池里只有不重合的那条能过"


def test_generate_reports_overlap_shortage_when_no_candidate_fits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools = {"s1": _pool("s1", 10.0)}
    prior = [[{"assetId": "s1-0", "durationSec": 10.0}]]

    generated, shortage = _service_generate(
        monkeypatch, pools, config=_config(overlap="strongest", cap=2), prior_picks=prior
    )

    assert generated == []
    assert shortage is not None
    assert shortage.segment_key == ""
    assert shortage.missing == 1
    assert "重合率" in shortage.reason


def test_generate_does_not_let_rejected_picks_consume_the_usage_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """拒绝的尝试只换一条重选，不能把已拒素材算进 batch 使用次数。"""
    pools = {"s1": _pool("s1", 10.0, 10.0, 10.0)}

    generated, shortage = _service_generate(
        monkeypatch,
        pools,
        config=_config(overlap="strongest", cap=2),
        cut_count=2,
    )

    assert shortage is None
    used = [pick["assetId"] for cut in generated for pick in cut]
    assert len(used) == 2
    assert len(set(used)) == 2, "两条成片不能共用同一条素材（重合 100%）"


def test_overlap_none_keeps_the_old_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """默认 none：同一 seed 下的 picks 与不传重合参数的旧逻辑一致。"""
    pools = {"s1": _pool("s1", 10.0, 12.0)}
    monkeypatch.setattr(orders_module, "get_scope_limits", _limits)
    service = MixcutOrderService.__new__(MixcutOrderService)

    old, _ = service._generate(_config(overlap="none", cap=2), pools, 2, "seed-x")
    new, _ = service._generate(
        _config(overlap="none", cap=2),
        pools,
        2,
        "seed-x",
        prior_picks=[],
        overlap_limit=None,
    )

    assert new == old


# --------------------------------------------------------------------------- #
# API：estimate/create/update/remake/retry
# --------------------------------------------------------------------------- #


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _product(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"去重产品-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _videos(durations: list[float]) -> list[str]:
    return [
        insert_asset(
            name=f"overlap-{index}-{_suffix()}.mp4",
            kind="video",
            mime_type="video/mp4",
            owner_id="u_001",
            state="active",
            visibility="personal",
            size_bytes=1024,
            duration=duration,
            width=64,
            height=64,
            has_audio=True,
        )
        for index, duration in enumerate(durations)
    ]


def _add(
    client: TestClient,
    headers: dict[str, str],
    library_ids: list[str],
    *,
    product_id: str,
) -> None:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": library_ids,
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _config_body(
    *, overlap: str, cap: int = 1, clip: float | None = None
) -> dict[str, Any]:
    segment: dict[str, Any] = {
        "key": "s1",
        "categoryId": "cat_front",
        "tagIds": [],
        "folderIds": [],
        "includeAssetIds": [],
        "excludeAssetIds": [],
    }
    if clip is not None:
        segment["clipDurationSec"] = clip
    return {
        "segments": [segment],
        "limits": {"assetMaxUsesPerOrder": cap},
        "dedupe": {"overlap": overlap},
    }


def _order_body(
    product_id: str,
    *,
    overlap: str,
    cut_count: int = 1,
    cap: int = 1,
    clip: float | None = None,
    preview_seed: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "productId": product_id,
        "config": _config_body(overlap=overlap, cap=cap, clip=clip),
        "cutCount": cut_count,
    }
    if preview_seed is not None:
        body["previewSeed"] = preview_seed
    return body


def _estimate(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    *,
    overlap: str,
    cut_count: int = 1,
    cap: int = 1,
    clip: float | None = None,
    preview_seed: str | None = "seed-x",
) -> dict[str, Any]:
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(
            product_id,
            overlap=overlap,
            cut_count=cut_count,
            cap=cap,
            clip=clip,
            preview_seed=preview_seed,
        ),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_estimate_blocks_the_second_cut_when_only_one_asset_is_available(
    client: TestClient,
) -> None:
    """Kill-shot：单段 1 条素材、cap=2、要 2 条、strongest → 只能出 1 条。

    旧实现完全看不到这个配置，会返回 maxCuts=2；这条测试就是「重合检查被
    删掉」的红色守卫。
    """
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)

    limited = _estimate(
        client, headers, product, overlap="strongest", cut_count=2, cap=2
    )
    assert limited["maxCuts"] == 1
    assert limited["shortages"][0]["reason"], "缺口要能说出是被重合率挡住的"
    assert "重合率" in limited["shortages"][0]["reason"]

    # 同一份配置关掉去重：两条都能出，证明差异只来自重合检查。
    unlimited = _estimate(
        client, headers, product, overlap="none", cut_count=2, cap=2
    )
    assert unlimited["maxCuts"] == 2


def test_estimate_and_create_share_the_same_algorithm_and_seed(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0, 12.0]), product_id=product)

    estimate = _estimate(
        client,
        headers,
        product,
        overlap="strongest",
        cut_count=2,
        cap=2,
        preview_seed="same-seed",
    )
    created = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product,
            overlap="strongest",
            cut_count=2,
            cap=2,
            preview_seed="same-seed",
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]

    assert estimate["maxCuts"] == len(order["cuts"]) == 2
    used = [cut["picks"][0]["assetId"] for cut in order["cuts"]]
    assert len(set(used)) == 2, "同一 seed 下建单结果与预估一致：两条不共用素材"


def test_estimate_and_create_use_the_same_clip_starts(
    client: TestClient,
) -> None:
    """设了片段时长时，预估也要读镜头边界：否则预估全从 0 开始算重合。

    这条种子下两条成片的入点是 5s / 15s（片段 5s，互不相交）；不读边界时
    两条都从 0 开始，重合 100%，预估会少报一条。
    """
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_ids = _videos([20.0])
    _add(client, headers, asset_ids, product_id=product)

    async def seed_boundaries() -> None:
        from db.session import get_session_factory
        from modules.mixcut import scene

        async with get_session_factory()() as session:
            await scene.write_boundaries(
                session,
                asset_ids[0],
                20.0,
                [5.0, 15.0],
                status="ok",
            )
            await session.commit()

    asyncio.run(seed_boundaries())

    estimate = _estimate(
        client,
        headers,
        product,
        overlap="strongest",
        cut_count=2,
        cap=2,
        clip=5.0,
        preview_seed="boundary-1",
    )
    assert estimate["maxCuts"] == 2

    created = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product,
            overlap="strongest",
            cut_count=2,
            cap=2,
            clip=5.0,
            preview_seed="boundary-1",
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    assert len(order["cuts"]) == estimate["maxCuts"]
    assert {cut["picks"][0]["startSec"] for cut in order["cuts"]} == {5.0, 15.0}


def test_create_returns_reason_when_overlap_blocks_the_batch(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)

    blocked = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product,
            overlap="strongest",
            cut_count=2,
            cap=2,
            preview_seed="seed-x",
        ),
        headers=headers,
    )

    assert blocked.status_code == 409, blocked.text
    details = blocked.json()["details"]
    assert details["maxCuts"] == 1
    assert "重合率" in details["reason"]
    assert details["shortages"][0]["segmentKey"] == ""


def test_update_draft_only_compares_this_batch(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)
    created = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product,
            overlap="strongest",
            cut_count=1,
            cap=2,
            preview_seed="seed-x",
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["data"]["id"]

    # 草稿里已经是 1 条：扩到 2 条时 prior 只含本次 generated，第二条与第一条
    # 重合 100% → 仍应被拒（不是因为跟自己原来的 picks 比）。
    blocked = client.patch(
        f"{API}/mixcut/orders/{order_id}",
        json={
            "config": _config_body(overlap="strongest", cap=2),
            "cutCount": 2,
        },
        headers=headers,
    )
    assert blocked.status_code == 409, blocked.text
    assert "重合率" in blocked.json()["details"]["reason"]

    # 关掉去重后同一份草稿可以扩到 2 条。
    allowed = client.patch(
        f"{API}/mixcut/orders/{order_id}",
        json={
            "config": _config_body(overlap="none", cap=2),
            "cutCount": 2,
        },
        headers=headers,
    )
    assert allowed.status_code == 200, allowed.text
    assert len(allowed.json()["data"]["cuts"]) == 2


def test_prior_picks_excluding_ignores_discarded_cuts(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0, 12.0]), product_id=product)
    order = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(product, overlap="none", cut_count=2, cap=1),
        headers=headers,
    ).json()["data"]
    cut_ids = [cut["id"] for cut in order["cuts"]]
    other_picks = order["cuts"][1]["picks"]

    async def prior_picks() -> list[list[dict[str, object]]]:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutCut

        async with get_session_factory()() as session:
            cut = await session.get(MixcutCut, cut_ids[0])
            assert cut is not None
            service = MixcutOrderService(session)
            return await service._prior_picks_excluding(cut)

    other_ids = [pick["assetId"] for pick in other_picks]
    assert [
        [pick["assetId"] for pick in cut] for cut in asyncio.run(prior_picks())
    ] == [other_ids]

    async def discard_other() -> None:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutCut

        async with get_session_factory()() as session:
            cut = await session.get(MixcutCut, cut_ids[1])
            assert cut is not None
            cut.status = "discarded"
            await session.commit()

    asyncio.run(discard_other())

    assert asyncio.run(prior_picks()) == []


def _mark_pending_review(client: TestClient, order_id: str, cut_ids: list[str]) -> None:
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutOrder

    async def run() -> None:
        async with get_session_factory()() as session:
            for cut_id in cut_ids:
                cut = await session.get(MixcutCut, cut_id)
                assert cut is not None
                cut.status = "pending_review"
            order = await session.get(MixcutOrder, order_id)
            assert order is not None
            order.status = "pending_review"
            await session.commit()

    asyncio.run(run())


def test_remake_passes_other_live_cuts_as_prior(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0, 12.0, 14.0]), product_id=product)
    order = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product, overlap="strongest", cut_count=2, cap=2, preview_seed="seed-x"
        ),
        headers=headers,
    ).json()["data"]
    cut_ids = [cut["id"] for cut in order["cuts"]]
    other_picks = order["cuts"][1]["picks"]
    _mark_pending_review(client, order["id"], cut_ids)

    calls: list[dict[str, Any]] = []
    original = MixcutOrderService._generate

    def spy(self, config, pools, cut_count, seed, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(dict(kwargs))
        return original(self, config, pools, cut_count, seed, **kwargs)

    monkeypatch.setattr(MixcutOrderService, "_generate", spy)

    remade = client.post(
        f"{API}/mixcut/cuts/{cut_ids[0]}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=headers,
    )

    assert remade.status_code == 200, remade.text
    assert len(calls) == 1
    assert calls[0]["overlap_limit"] == 0.10
    prior_ids = [
        [pick["assetId"] for pick in cut]
        for cut in calls[0]["prior_picks"]
    ]
    assert prior_ids == [[pick["assetId"] for pick in other_picks]]


def test_retry_does_not_reselect_or_recheck_overlap(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0, 12.0]), product_id=product)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            **_order_body(
                product,
                overlap="strongest",
                cut_count=2,
                cap=1,
                preview_seed="seed-x",
            ),
            "submit": True,
        },
        headers=headers,
    ).json()["data"]
    cut = order["cuts"][0]
    before = cut["picks"]
    assert len(before) > 0

    async def mark_failed() -> None:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutCut

        async with get_session_factory()() as session:
            current = await session.get(MixcutCut, cut["id"])
            assert current is not None
            current.status = "failed"
            await session.commit()

    asyncio.run(mark_failed())

    retried = client.post(f"{API}/mixcut/cuts/{cut['id']}/retry", headers=headers)

    assert retried.status_code == 200, retried.text
    after = retried.json()["data"]["cuts"][0]["picks"]
    assert after == before, "retry 只重渲染，不重新选材"