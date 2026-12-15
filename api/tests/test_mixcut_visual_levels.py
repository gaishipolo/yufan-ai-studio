"""视觉扰动六档（D5）：none / 最弱 20% / 弱 40% / 中 60% / 强 80% / 最强 100%。

口径：对「相对中性的幅度」缩放（`zoom = 1 + Δ×scale`、`speed = 1 + Δ×scale`），
不是把绝对 zoom 乘 scale。最强档 = 旧全强度（放大 7–10%、旋转 0.3–0.6°、调色、
提速 2–3%）；none = 无 effects、picks 无倍速。effects.version=2；旧 version=1/NULL
的 cut 原样保留（渲染层不读 version）。

回退 T3 的六档驱动后，本文件会重新变红（无 scale 参数 / 只有 visual 开关 / 版本 1）。
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset
from sqlalchemy import select

from db.session import get_session_factory
from modules.mixcut.frameworks import (
    MixcutDedupe,
    MixcutOrderConfig,
    MixcutOrderSegment,
)
from modules.mixcut.models import MixcutCut
from modules.mixcut.orders import VISUAL_LEVEL_SCALE, MixcutOrderService
from modules.mixcut.render_plan import _effects_chain

API = "/api/v1"
LEVELS = ("none", "weakest", "weak", "mid", "strong", "strongest")


def _expected(scale: float) -> dict[str, tuple[float, float]]:
    return {
        "zoom": (1.0 + 0.07 * scale, 1.0 + 0.10 * scale),
        "rotation_deg": (0.3 * scale, 0.6 * scale),
        "brightness": (-0.03 * scale, 0.03 * scale),
        "contrast": (-0.03 * scale, 0.03 * scale),
        "saturation": (-0.05 * scale, 0.05 * scale),
        "speed": (1.0 + 0.02 * scale, 1.0 + 0.03 * scale),
    }


def _segment() -> MixcutOrderSegment:
    return MixcutOrderSegment(key="s1", category_id="cat_front")


def _config(level: str) -> MixcutOrderConfig:
    return MixcutOrderConfig(
        segments=[_segment()],
        dedupe=MixcutDedupe(visualLevel=level),
    )


# --------------------------------------------------------------------------- #
# 纯函数：六档范围 / 可复现 / none
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("level", LEVELS)
def test_effects_ranges_follow_level_scale(level: str) -> None:
    scale = VISUAL_LEVEL_SCALE[level]
    effects = MixcutOrderService._make_cut_effects("visual-seed", 0, scale)
    assert effects["version"] == 2
    for key, (low, high) in _expected(scale).items():
        assert low <= effects[key] <= high, (level, key, effects[key])


def test_strongest_matches_user_facing_ranges() -> None:
    """最强档必须与产品文案一致：放大 7–10%、旋转 0.3–0.6°、提速 2–3%。"""
    effects = MixcutOrderService._make_cut_effects("strongest-seed", 3, 1.0)
    assert 1.07 <= effects["zoom"] <= 1.10
    assert 0.3 <= effects["rotation_deg"] <= 0.6
    assert -0.03 <= effects["brightness"] <= 0.03
    assert -0.03 <= effects["contrast"] <= 0.03
    assert -0.05 <= effects["saturation"] <= 0.05
    assert 1.02 <= effects["speed"] <= 1.03


def test_same_seed_index_scale_is_reproducible_and_scales_down() -> None:
    first = MixcutOrderService._make_cut_effects("seed-a", 0, 0.4)
    again = MixcutOrderService._make_cut_effects("seed-a", 0, 0.4)
    other_cut = MixcutOrderService._make_cut_effects("seed-a", 1, 0.4)
    full = MixcutOrderService._make_cut_effects("seed-a", 0, 1.0)

    assert first == again
    assert first != other_cut
    assert first != full
    # 同一 RNG 基线缩放：zoom 的增量正好是 0.4 倍。
    assert first["zoom"] - 1.0 == pytest.approx((full["zoom"] - 1.0) * 0.4)
    assert first["speed"] - 1.0 == pytest.approx((full["speed"] - 1.0) * 0.4)


def test_none_level_has_no_effects() -> None:
    assert MixcutOrderService._cut_effects_for(_config("none"), "seed", 3) is None


@pytest.mark.parametrize("level", [level for level in LEVELS if level != "none"])
def test_cut_effects_for_uses_level(level: str) -> None:
    effects = MixcutOrderService._cut_effects_for(_config(level), "seed", 1)
    assert effects is not None and len(effects) == 1
    scale = VISUAL_LEVEL_SCALE[level]
    for key, (low, high) in _expected(scale).items():
        assert low <= effects[0][key] <= high


def test_legacy_visual_true_generates_strongest_effects() -> None:
    """旧配置只有 visual=true：T1 归一为 strongest，T3 按全强度生成 version=2。"""
    config = MixcutOrderConfig(
        segments=[_segment()],
        dedupe=MixcutDedupe(visual=True),
    )
    effects = MixcutOrderService._cut_effects_for(config, "seed", 1)
    assert effects is not None
    assert effects[0]["version"] == 2
    assert 1.07 <= effects[0]["zoom"] <= 1.10


def test_effects_chain_accepts_weakest_values() -> None:
    effects = MixcutOrderService._make_cut_effects("weak-chain", 0, 0.2)
    chain = _effects_chain(dict(effects))
    assert chain is not None
    assert "rotate=" in chain
    assert "eq=brightness=" in chain
    # version 字段不影响渲染链：旧 version=1 与 version=2 同数值同结果。
    legacy = {key: value for key, value in effects.items() if key != "version"}
    legacy["version"] = 1
    assert _effects_chain(legacy) == chain


# --------------------------------------------------------------------------- #
# API：estimate 时长边界 / create 落库与 picks 倍率
# --------------------------------------------------------------------------- #
def _product(client: TestClient, headers: dict[str, str]) -> str:
    suffix = uuid.uuid4().hex[:8]
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"视觉档位-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _add_video(
    client: TestClient, headers: dict[str, str], product_id: str, duration: float = 10.0
) -> None:
    library_asset_id = insert_asset(
        name=f"visual-{uuid.uuid4().hex[:8]}.mp4",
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
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [library_asset_id],
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _body(product_id: str, level: str) -> dict[str, Any]:
    return {
        "productId": product_id,
        "config": {
            "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
            "limits": {"assetMaxUsesPerOrder": 0},
            "dedupe": {"visualLevel": level},
        },
        "cutCount": 1,
        "previewSeed": "visual-api-seed",
    }


def _cut_row(order_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    async def run() -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        async with get_session_factory()() as session:
            row = (
                await session.scalars(
                    select(MixcutCut)
                    .where(MixcutCut.order_id == order_id)
                    .order_by(MixcutCut.index)
                    .limit(1)
                )
            ).first()
            assert row is not None
            return row.effects, list(row.picks or [])

    return asyncio.run(run())


@pytest.mark.parametrize("level", LEVELS)
def test_estimate_duration_bounds_follow_level(
    client: TestClient, level: str
) -> None:
    """单条 10s 原片：min=10/(1+0.03s)、max=10/(1+0.02s)；none=10。"""
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add_video(client, headers, product_id, 10.0)
    scale = VISUAL_LEVEL_SCALE[level]

    response = client.post(
        f"{API}/mixcut/orders/estimate", json=_body(product_id, level), headers=headers
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["minDurationSec"] == pytest.approx(10.0 / (1.0 + 0.03 * scale), rel=1e-3)
    assert data["maxDurationSec"] == pytest.approx(10.0 / (1.0 + 0.02 * scale), rel=1e-3)


@pytest.mark.parametrize("level", ["none", "weakest", "strongest"])
def test_create_stores_level_effects_and_bakes_speed(
    client: TestClient, level: str
) -> None:
    headers = admin_headers(client)
    product_id = _product(client, headers)
    _add_video(client, headers, product_id, 10.0)

    created = client.post(f"{API}/mixcut/orders", json=_body(product_id, level), headers=headers)
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    effects, picks = _cut_row(order["id"])
    pick = picks[0]

    if level == "none":
        assert effects is None
        assert float(pick.get("speed") or 1.0) == pytest.approx(1.0)
        assert pick["durationSec"] == pytest.approx(10.0)
        return

    assert effects is not None and effects["version"] == 2
    assert pick["speed"] == pytest.approx(effects["speed"])
    assert pick["durationSec"] == pytest.approx(10.0 / effects["speed"])
    if level == "strongest":
        assert 1.02 <= effects["speed"] <= 1.03
    else:
        assert 1.004 <= effects["speed"] <= 1.006
