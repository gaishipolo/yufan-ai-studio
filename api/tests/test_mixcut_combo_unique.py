"""素材去重重构 T2：组合唯一 + 单成片同区间 + cap=0 不限。

语义（用户 2026-12-14 确认）：
- 一条成片里同一素材的**同一源区间**不能出现两次；不同入点允许（整段重复禁止，
  时长未知的重复保守禁止）。
- 工单内两条成片的 assetId **集合签名**不能相同（顺序/段位不同也算相同）；
  新 cut 写 `combo_signature`，DB 部分唯一索引兜底。
- `assetMaxUsesPerOrder=0` = 不限；>0 时按「pick 次数」全单累计。
- 旧 `dedupe.overlap` 不再参与选材。

回退 T2 后本文件会重新变红（组合重复可建单 / 旧 overlap 闸门仍在 / cap 仍按 1）。
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import blob_exists, insert_asset, put_blob
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_session_factory
from modules.mixcut.models import (
    MixcutCut,
    MixcutOrder,
    MixcutRender,
    MixcutSegmentPool,
)
from modules.mixcut.orders import MixcutOrderService

API = "/api/v1"
CATEGORY = "cat_front"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-combo"


# --------------------------------------------------------------------------- #
# 夹具与助手
# --------------------------------------------------------------------------- #
def _product(client: TestClient, headers: dict[str, str]) -> str:
    suffix = uuid.uuid4().hex[:8]
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"组合测试-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _library_assets(count: int, *, duration: float = 2.0) -> list[str]:
    return [
        insert_asset(
            name=f"combo-{index}-{uuid.uuid4().hex[:6]}.mp4",
            kind="video",
            mime_type="video/mp4",
            owner_id="u_001",
            state="active",
            visibility="personal",
            size_bytes=1024,
            duration=duration,
            width=64,
            height=64,
            has_audio=False,
            storage_key=put_blob(
                f"mixcut-combo/{uuid.uuid4().hex}.mp4", VIDEO_BYTES, "video/mp4"
            ),
        )
        for index in range(count)
    ]


def _add(client: TestClient, headers: dict[str, str], product_id: str, ids: list[str]) -> None:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": ids,
            "categoryId": CATEGORY,
            "productId": product_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _config(
    segments: list[dict[str, Any]],
    *,
    cap: int = 0,
    overlap: str = "none",
) -> dict[str, Any]:
    return {
        "segments": segments,
        "limits": {"assetMaxUsesPerOrder": cap},
        "dedupe": {"overlap": overlap},
    }


def _segment(
    key: str, *, exclude: list[str] | None = None, clip: float | None = None
) -> dict[str, Any]:
    segment: dict[str, Any] = {
        "key": key,
        "categoryId": CATEGORY,
        "tagIds": [],
        "excludeAssetIds": list(exclude or []),
    }
    if clip is not None:
        segment["clipDurationSec"] = clip
    return segment


def _estimate(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    config: dict[str, Any],
    *,
    cut_count: int,
    seed: str,
):
    return client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product_id,
            "config": config,
            "cutCount": cut_count,
            "previewSeed": seed,
        },
        headers=headers,
    )


def _create(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    config: dict[str, Any],
    *,
    cut_count: int,
    seed: str,
):
    return client.post(
        f"{API}/mixcut/orders",
        json={
            "title": "组合测试单",
            "productId": product_id,
            "config": config,
            "cutCount": cut_count,
            "previewSeed": seed,
        },
        headers=headers,
    )


def _cut_signatures(order_id: str) -> list[str | None]:
    async def run() -> list[str | None]:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutCut.combo_signature)
                    .where(MixcutCut.order_id == order_id)
                    .order_by(MixcutCut.index)
                )
            ).all()
            return list(rows)

    import asyncio

    return asyncio.run(run())


def _pick_set(picks: list[dict[str, Any]]) -> frozenset[str]:
    return frozenset(str(pick["assetId"]) for pick in picks)


# --------------------------------------------------------------------------- #
# 纯函数：集合签名 / 同成片同区间
# --------------------------------------------------------------------------- #
def test_combo_signature_is_order_and_duplicate_insensitive() -> None:
    a, b = "a_1", "b_2"
    one = MixcutOrderService._combo_signature(
        [{"assetId": a}, {"assetId": b}]
    )
    two = MixcutOrderService._combo_signature(
        [{"assetId": b}, {"assetId": a}, {"assetId": a}]
    )
    assert one == two
    assert len(one) == 64  # sha256 hex
    assert one != MixcutOrderService._combo_signature([{"assetId": a}])


def _pick(
    asset_id: str,
    *,
    start: float | None = 0.0,
    clip: float | None = None,
    duration: float | None = 2.0,
    speed: float | None = None,
) -> dict[str, Any]:
    pick: dict[str, Any] = {"assetId": asset_id, "durationSec": duration}
    if clip is not None:
        pick["clipDurationSec"] = clip
        pick["startSec"] = start
    if speed is not None:
        pick["speed"] = speed
    return pick


def test_within_cut_interval_conflict_rules() -> None:
    # 同素材同区间（整段）两次 → 冲突
    assert MixcutOrderService._within_cut_interval_conflict(
        [_pick("a"), _pick("a")]
    )
    # 同素材不同入点 → 允许（即使区间部分重叠）
    assert not MixcutOrderService._within_cut_interval_conflict(
        [
            _pick("a", start=0.0, clip=1.0, duration=1.0),
            _pick("a", start=0.5, clip=1.0, duration=1.0),
        ]
    )
    # 同 start + 不同片段长度 → 区间不同，允许（按字面规则）
    assert not MixcutOrderService._within_cut_interval_conflict(
        [
            _pick("a", start=0.0, clip=1.0, duration=1.0),
            _pick("a", start=0.0, clip=0.5, duration=0.5),
        ]
    )
    # 时长未知的同素材两次 → 保守禁止
    assert MixcutOrderService._within_cut_interval_conflict(
        [_pick("a", duration=None), _pick("a", duration=None)]
    )
    # 不同素材 → 允许
    assert not MixcutOrderService._within_cut_interval_conflict([_pick("a"), _pick("b")])


def test_combo_integrity_error_detection() -> None:
    combo_sqlite = IntegrityError(
        "INSERT INTO mixcut_cuts ...",
        {},
        ValueError("UNIQUE constraint failed: mixcut_cuts.order_id, mixcut_cuts.combo_signature"),
    )
    assert MixcutOrderService._is_combo_conflict_error(combo_sqlite)
    combo_pg = IntegrityError(
        "INSERT ...",
        {},
        ValueError('duplicate key value violates unique constraint "uq_mixcut_cuts_order_combo"'),
    )
    assert MixcutOrderService._is_combo_conflict_error(combo_pg)
    other = IntegrityError(
        "INSERT ...",
        {},
        ValueError("UNIQUE constraint failed: mixcut_cuts.order_id, mixcut_cuts.index"),
    )
    assert not MixcutOrderService._is_combo_conflict_error(other)


# --------------------------------------------------------------------------- #
# 组合唯一 / estimate / create
# --------------------------------------------------------------------------- #
def test_three_assets_two_segments_yield_three_unique_sets(
    client: TestClient,
) -> None:
    """3 条素材、两段：一条成片必须用两个不同素材 → 只有 3 种集合；第 4 条 409。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(3))
    config = _config([_segment("s1"), _segment("s2")])
    seed = "combo-3-assets"

    estimate = _estimate(client, headers, product_id, config, cut_count=4, seed=seed)
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 3

    created = _create(client, headers, product_id, config, cut_count=3, seed=seed)
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    signatures = _cut_signatures(order["id"])
    assert len(signatures) == 3
    assert all(signature and len(signature) == 64 for signature in signatures)
    assert len(set(signatures)) == 3
    sets = [_pick_set(cut["picks"]) for cut in order["cuts"]]
    assert len(set(sets)) == 3
    assert all(len(item) == 2 for item in sets)

    blocked = _create(client, headers, product_id, config, cut_count=4, seed=seed)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == 40995
    assert "组合" in blocked.json()["details"]["reason"]


def test_fixed_front_plus_seven_backs_gives_seven_cuts(client: TestClient) -> None:
    """1/7 场景：前段固定 1 条、后段 7 条 → 实际唯一集合 = 7（不硬编码）。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    assets = _library_assets(8)
    front, backs = assets[0], assets[1:]
    _add(client, headers, product_id, assets)
    config = _config(
        [
            _segment("s1", exclude=backs),
            _segment("s2", exclude=[front]),
        ]
    )
    seed = "combo-1-7"

    estimate = _estimate(client, headers, product_id, config, cut_count=10, seed=seed)
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 7

    created = _create(client, headers, product_id, config, cut_count=7, seed=seed)
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    sets = [_pick_set(cut["picks"]) for cut in order["cuts"]]
    assert len(set(sets)) == 7
    assert all(front in item for item in sets)

    blocked = _create(client, headers, product_id, config, cut_count=8, seed=seed)
    assert blocked.status_code == 409, blocked.text


def test_same_fixed_front_and_back_pools_blocked_by_set_uniqueness(
    client: TestClient,
) -> None:
    """前段固定、后段也只有 1 条：只有一个集合，第二张成片必须被挡。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    assets = _library_assets(2)
    _add(client, headers, product_id, assets)
    config = _config(
        [
            _segment("s1", exclude=[assets[1]]),
            _segment("s2", exclude=[assets[0]]),
        ]
    )

    estimate = _estimate(
        client, headers, product_id, config, cut_count=2, seed="combo-fixed-2"
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 1


def test_single_asset_two_segments_is_blocked_by_same_interval(
    client: TestClient,
) -> None:
    """唯一素材整段同时进两段 → 同区间重复，估计 0 条、create 409。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(1))
    config = _config([_segment("s1"), _segment("s2")])

    estimate = _estimate(
        client, headers, product_id, config, cut_count=1, seed="combo-same-span"
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 0
    assert "同区间" in estimate.json()["data"]["shortages"][0]["reason"]

    blocked = _create(
        client, headers, product_id, config, cut_count=1, seed="combo-same-span"
    )
    assert blocked.status_code == 409, blocked.text
    assert "同区间" in blocked.json()["details"]["reason"]


def test_update_draft_returns_409_when_combinations_exhausted(
    client: TestClient,
) -> None:
    """改草稿条数超过可用组合数：与 create 同一 shortage/409 口径。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(3))
    config = _config([_segment("s1"), _segment("s2")])

    created = _create(
        client, headers, product_id, config, cut_count=3, seed="update-3-assets"
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["data"]["id"]

    patched = client.patch(
        f"{API}/mixcut/orders/{order_id}",
        json={"cutCount": 4},
        headers=headers,
    )
    assert patched.status_code == 409, patched.text
    assert "组合" in patched.json()["details"]["reason"]


# --------------------------------------------------------------------------- #
# 旧 overlap 不再参与选材
# --------------------------------------------------------------------------- #
def test_legacy_overlap_does_not_block_reusing_asset_across_cuts(
    client: TestClient,
) -> None:
    """旧 overlap=strongest 曾会因整段素材复用挡住第二张；现在只要集合不同就允许。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    assets = _library_assets(3)
    front, backs = assets[0], assets[1:]
    _add(client, headers, product_id, assets)
    config = _config(
        [
            _segment("s1", exclude=backs),
            _segment("s2", exclude=[front]),
        ],
        overlap="strongest",
    )
    seed = "legacy-overlap"

    estimate = _estimate(client, headers, product_id, config, cut_count=2, seed=seed)
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 2

    created = _create(client, headers, product_id, config, cut_count=2, seed=seed)
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    sets = [_pick_set(cut["picks"]) for cut in order["cuts"]]
    assert sets[0] != sets[1]
    assert all(front in item for item in sets)


# --------------------------------------------------------------------------- #
# cap：0=不限 / 有限值按 pick 次数累计
# --------------------------------------------------------------------------- #
def _four_assets_two_segments(client: TestClient, headers: dict[str, str]) -> tuple[str, dict]:
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(4))
    return product_id, _config([_segment("s1"), _segment("s2")], cap=0)


def test_cap_zero_allows_all_pairs(client: TestClient) -> None:
    """4 素材两段 = 6 种集合；cap=0 时全部可出（每个素材用 3 次，超过 2）。"""
    headers = admin_headers(client)
    product_id, config = _four_assets_two_segments(client, headers)
    seed = "cap-zero"

    estimate = _estimate(client, headers, product_id, config, cut_count=6, seed=seed)
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 6

    created = _create(client, headers, product_id, config, cut_count=6, seed=seed)
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    assert len({_pick_set(cut["picks"]) for cut in order["cuts"]}) == 6

    usage: dict[str, int] = {}
    for cut in order["cuts"]:
        for pick in cut["picks"]:
            asset_id = str(pick["assetId"])
            usage[asset_id] = usage.get(asset_id, 0) + 1
    assert sorted(usage.values()) == [3, 3, 3, 3]


def test_cap_two_limits_total_pick_usage(client: TestClient) -> None:
    """cap=2：6 条成片需要每个素材 3 次 → 出不满；估计条数必须小于 6。"""
    headers = admin_headers(client)
    product_id, config = _four_assets_two_segments(client, headers)
    config["limits"]["assetMaxUsesPerOrder"] = 2
    seed = "cap-two"

    estimate = _estimate(client, headers, product_id, config, cut_count=6, seed=seed)
    assert estimate.status_code == 200, estimate.text
    max_cuts = estimate.json()["data"]["maxCuts"]
    assert 0 < max_cuts < 6, max_cuts

    # 同 seed 建单：实际用满的素材次数不得超过 cap=2（含同一 cut 内多次）。
    created = _create(
        client, headers, product_id, config, cut_count=max_cuts, seed=seed
    )
    assert created.status_code == 201, created.text
    usage: dict[str, int] = {}
    for cut in created.json()["data"]["cuts"]:
        for pick in cut["picks"]:
            asset_id = str(pick["assetId"])
            usage[asset_id] = usage.get(asset_id, 0) + 1
    assert max(usage.values()) <= 2, usage


# --------------------------------------------------------------------------- #
# estimate/create 同 seed / 性能
# --------------------------------------------------------------------------- #
def test_estimate_and_create_share_the_same_seed(client: TestClient) -> None:
    headers = admin_headers(client)
    product_id, config = _four_assets_two_segments(client, headers)
    seed = "shared-seed"

    estimate = _estimate(client, headers, product_id, config, cut_count=4, seed=seed)
    assert estimate.status_code == 200, estimate.text
    expected = estimate.json()["data"]["maxCuts"]
    created = _create(client, headers, product_id, config, cut_count=4, seed=seed)
    assert created.status_code == 201, created.text
    assert len(created.json()["data"]["cuts"]) == expected


def test_fifty_cut_estimate_is_fast(client: TestClient) -> None:
    """50 条成片的 estimate（大池，组合几乎不撞）目标 < 2s。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(50))
    config = _config([_segment("s1"), _segment("s2")])

    started = time.perf_counter()
    estimate = _estimate(
        client, headers, product_id, config, cut_count=50, seed="perf-50"
    )
    elapsed = time.perf_counter() - started
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 50
    assert elapsed < 2.0, f"estimate 50 条耗时 {elapsed:.2f}s"


# --------------------------------------------------------------------------- #
# T6 验收收口：flush 409 / 三段全变 / NULL 签名 prior / picks 级同 seed
# --------------------------------------------------------------------------- #
def _conflict_on_cut_flush(monkeypatch: pytest.MonkeyPatch) -> None:
    """让任何带 MixcutCut 变更的 flush 抛 combo 唯一冲突（模拟并发已提交）。"""
    original = AsyncSession.flush

    async def fake_flush(self: AsyncSession, *args: object, **kwargs: object) -> None:
        pending = list(self.sync_session.new) + list(self.sync_session.dirty)
        if any(isinstance(obj, MixcutCut) for obj in pending):
            raise IntegrityError(
                "INSERT INTO mixcut_cuts ...",
                {},
                ValueError(
                    "UNIQUE constraint failed: mixcut_cuts.order_id, "
                    "mixcut_cuts.combo_signature"
                ),
            )
        await original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(AsyncSession, "flush", fake_flush)


def test_update_draft_combo_conflict_flush_returns_409(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """逐 cut flush 撞组合唯一索引必须回滚 + 409，且旧草稿原样保留。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(4))
    config = _config([_segment("s1"), _segment("s2")])
    created = _create(
        client, headers, product_id, config, cut_count=2, seed="flush-conflict"
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    before_ids = [cut["id"] for cut in order["cuts"]]

    _conflict_on_cut_flush(monkeypatch)
    patched = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"cutCount": 3},
        headers=headers,
    )
    assert patched.status_code == 409, patched.text
    assert patched.json()["code"] == 40995
    monkeypatch.undo()

    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert [cut["id"] for cut in detail.json()["data"]["cuts"]] == before_ids
    assert detail.json()["data"]["status"] == "draft"


def test_remake_conflict_keeps_old_temp_file_and_can_retry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """最终 flush 组合冲突回滚后，旧待审 cut 的 temp_key/字节仍可用；再重做成功。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(3))
    config = _config([_segment("s1"), _segment("s2")])
    created = _create(
        client, headers, product_id, config, cut_count=1, seed="remake-temp"
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    cut_id = order["cuts"][0]["id"]

    old_key = put_blob(
        f"mixcut/tmp/remake/{uuid.uuid4().hex}.mp4",
        b"old-rendered-bytes",
        "video/mp4",
    )

    async def prepare() -> str:
        async with get_session_factory()() as session:
            cut = await session.get(MixcutCut, cut_id)
            order_row = await session.get(MixcutOrder, order["id"])
            assert cut is not None and order_row is not None
            cut.status = "pending_review"
            order_row.status = "pending_review"
            row = MixcutRender(
                cut_id=cut_id,
                order_id=order["id"],
                attempt=1,
                status="succeeded",
                progress=100,
                temp_key=old_key,
                temp_size_bytes=len(b"old-rendered-bytes"),
                error_code="",
                error="",
                library_asset_id="",
            )
            session.add(row)
            await session.flush()
            await session.commit()
            return row.id

    old_render_id = asyncio.run(prepare())

    _conflict_on_cut_flush(monkeypatch)
    blocked = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=headers,
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == 40995
    monkeypatch.undo()

    # 回滚后旧 render 的 temp_key 与存储字节都还在，cut 仍是待审。
    async def snapshot() -> tuple[str, str, int]:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, old_render_id)
            cut = await session.get(MixcutCut, cut_id)
            assert render is not None and cut is not None
            return render.temp_key, cut.status, int(render.temp_size_bytes)

    temp_key, status, size = asyncio.run(snapshot())
    assert temp_key == old_key
    assert status == "pending_review"
    assert size == len(b"old-rendered-bytes")
    assert blob_exists(old_key), "冲突回滚不能提前删旧临时文件"

    retried = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=headers,
    )
    assert retried.status_code == 200, retried.text

    async def after() -> tuple[str, list[tuple[int, str]]]:
        async with get_session_factory()() as session:
            old = await session.get(MixcutRender, old_render_id)
            assert old is not None
            rows = (
                await session.scalars(
                    select(MixcutRender)
                    .where(MixcutRender.cut_id == cut_id)
                    .order_by(MixcutRender.attempt)
                )
            ).all()
            return old.temp_key, [(row.attempt, row.status) for row in rows]

    old_temp_key, attempts = asyncio.run(after())
    assert old_temp_key == ""
    assert attempts == [(1, "succeeded"), (2, "queued")]
    assert not blob_exists(old_key), "commit 成功后旧临时文件才删除"


def test_three_variable_segments_estimate_matches_create(client: TestClient) -> None:
    """三段全变：estimate 按实际模拟条数，create 同 seed 能出同样多（不硬编码 21）。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(4))
    config = _config([_segment("s1"), _segment("s2"), _segment("s3")])
    seed = "three-segments"

    estimate = _estimate(
        client, headers, product_id, config, cut_count=6, seed=seed
    )
    assert estimate.status_code == 200, estimate.text
    max_cuts = estimate.json()["data"]["maxCuts"]
    assert 0 < max_cuts < 6

    created = _create(
        client, headers, product_id, config, cut_count=max_cuts, seed=seed
    )
    assert created.status_code == 201, created.text
    assert len(created.json()["data"]["cuts"]) == max_cuts


def test_null_signature_old_cut_still_blocks_remake_via_prior_picks(
    client: TestClient,
) -> None:
    """旧 cut 的 combo_signature 为 NULL 时，remake 仍按 prior_picks 现场签名拦截。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    assets = _library_assets(3)
    _add(client, headers, product_id, assets)
    config = _config([_segment("s1"), _segment("s2")])
    created = _create(
        client, headers, product_id, config, cut_count=2, seed="null-signature"
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    first, second = order["cuts"][0], order["cuts"][1]
    used = {str(pick["assetId"]) for pick in first["picks"]}
    assert len(used) == 2

    async def prepare() -> None:
        async with get_session_factory()() as session:
            # 把快照池收窄到 first 用到的两条素材：2 段/2 素材只有唯一集合。
            pools = (
                await session.scalars(
                    select(MixcutSegmentPool).where(
                        MixcutSegmentPool.order_id == order["id"]
                    )
                )
            ).all()
            for row in pools:
                if row.library_asset_id not in used:
                    await session.delete(row)
            first_row = await session.get(MixcutCut, first["id"])
            second_row = await session.get(MixcutCut, second["id"])
            order_row = await session.get(MixcutOrder, order["id"])
            assert first_row is not None
            assert second_row is not None and order_row is not None
            first_row.combo_signature = None  # 模拟旧数据：签名未回填
            second_row.status = "pending_review"
            order_row.status = "pending_review"
            await session.commit()

    asyncio.run(prepare())

    blocked = client.post(
        f"{API}/mixcut/cuts/{second['id']}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=headers,
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == 40995
    assert "组合" in blocked.json()["details"]["reason"]


def test_estimate_and_create_generate_identical_picks(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同 seed 不只条数一致：estimate 与 create 的 `_generate` 产出逐 pick 相同。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add(client, headers, product_id, _library_assets(4))
    config = _config([_segment("s1"), _segment("s2")])
    seed = "same-picks"

    calls: list[tuple[str, list[list[dict[str, object]]]]] = []
    original = MixcutOrderService._generate

    def recording(self: MixcutOrderService, *args: object, **kwargs: object):
        generated, shortage = original(self, *args, **kwargs)
        calls.append(
            (
                str(args[3]),
                [[dict(pick) for pick in picks] for picks in generated],
            )
        )
        return generated, shortage

    monkeypatch.setattr(MixcutOrderService, "_generate", recording)

    estimate = _estimate(client, headers, product_id, config, cut_count=3, seed=seed)
    assert estimate.status_code == 200, estimate.text
    created = _create(client, headers, product_id, config, cut_count=3, seed=seed)
    assert created.status_code == 201, created.text

    assert len(calls) == 2
    assert calls[0][0] == calls[1][0] == seed
    assert calls[0][1] == calls[1][1]
    # 响应里的 picks 会补素材名/时长等展示字段；比较身份字段即可。
    api_ids = [
        [(pick["segmentKey"], pick["assetId"]) for pick in cut["picks"]]
        for cut in created.json()["data"]["cuts"]
    ]
    generated_ids = [
        [(pick["segmentKey"], pick["assetId"]) for pick in picks]
        for picks in calls[1][1]
    ]
    assert api_ids == generated_ids
