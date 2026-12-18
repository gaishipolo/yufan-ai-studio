"""素材去重重构 T1：配置兼容层 + 模型约束（组合签名 / cut_assets 唯一）。

覆盖三块：
1. `MixcutDedupe.visualLevel` 六档与旧字段兼容：旧 `visual=true` → `strongest`，
   缺省/`false` → `none`，显式 `visualLevel`（含 none）优先；旧 `overlap` 保留但
   不再参与解析。
2. `assetMaxUsesPerOrder` 默认 0（0=不限，1–50 手动），>50 / <0 拒绝。
3. 模型：`mixcut_cuts.combo_signature` 部分唯一索引（同单同签名只能一条；
   discarded/NULL 不阻塞）；`mixcut_cut_assets` 唯一约束由 (cut_id, asset_id)
   改为 (cut_id, segment_key)（同素材可跨段复用，同段重复拒绝）。

回退 T1 的模型/配置改动后，本文件会重新变红（字段不存在 / 旧约束拒绝跨段复用）。
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from db.session import get_session_factory
from modules.mixcut.frameworks import (
    MixcutDedupe,
    MixcutFrameworkConfig,
    MixcutFrameworkLimits,
    MixcutOrderConfig,
    as_framework_config,
    as_order_config,
)
from modules.mixcut.models import MixcutCut, MixcutCutAsset

VISUAL_LEVELS = ("none", "weakest", "weak", "mid", "strong", "strongest")


def _dedupe(**payload: Any) -> MixcutDedupe:
    return MixcutDedupe.model_validate(payload)


# --------------------------------------------------------------------------- #
# 配置：视觉六档与旧字段兼容
# --------------------------------------------------------------------------- #
def test_visual_level_defaults_to_none() -> None:
    assert _dedupe().visual_level == "none"


def test_legacy_visual_true_maps_to_strongest() -> None:
    """旧配置只有 `visual=true`：保留全强度扰动，归一为最强档。"""
    dedupe = _dedupe(visual=True)
    assert dedupe.visual_level == "strongest"
    # 旧字段本身保留（兼容旧前端/旧后端读取），不丢信息。
    assert dedupe.visual is True


def test_legacy_visual_false_or_absent_maps_to_none() -> None:
    assert _dedupe(visual=False).visual_level == "none"
    assert _dedupe().visual_level == "none"


@pytest.mark.parametrize("level", VISUAL_LEVELS)
def test_explicit_visual_level_wins_over_legacy_visual(level: str) -> None:
    """显式给 visualLevel（包括 none）时不被旧 visual=true 覆盖。"""
    dedupe = _dedupe(visual=True, visualLevel=level)
    assert dedupe.visual_level == level


def test_legacy_overlap_is_kept_but_does_not_change_visual_level() -> None:
    dedupe = _dedupe(overlap="strong")
    assert dedupe.overlap == "strong"
    assert dedupe.visual_level == "none"


def test_order_and_framework_configs_carry_visual_level() -> None:
    framework = MixcutFrameworkConfig.model_validate(
        {
            "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
            "dedupe": {"visualLevel": "mid"},
        }
    )
    order = as_order_config(framework)
    assert order.dedupe.visual_level == "mid"
    # 反向持久化（工单 → 框架）也保留同一档位。
    dumped = MixcutOrderConfig.model_validate(order.model_dump(by_alias=True))
    assert dumped.dedupe.visual_level == "mid"


def test_segment_render_fields_survive_framework_order_conversion() -> None:
    """段倍速 / 音量 / 转场在 框架→工单 与 工单→框架 转换中都必须保留。

    回归：两处转换曾只复制 key/category/tag/clip，1.5x 倍速、0.4 音量、flash
    转场被静默重置为默认值（1 / 1 / none）。
    """
    framework = MixcutFrameworkConfig.model_validate(
        {
            "segments": [
                {
                    "key": "s1",
                    "categoryId": "cat_front",
                    "tagIds": [],
                    "clipDurationSec": 2.5,
                    "speed": 1.5,
                    "volume": 0.4,
                    "transition": "flash",
                }
            ]
        }
    )
    order = as_order_config(framework)
    segment = order.segments[0]
    assert (
        segment.clip_duration_sec,
        segment.speed,
        segment.volume,
        segment.transition,
    ) == (2.5, 1.5, 0.4, "flash")
    restored = as_framework_config(order).segments[0]
    assert (
        restored.clip_duration_sec,
        restored.speed,
        restored.volume,
        restored.transition,
    ) == (2.5, 1.5, 0.4, "flash")


# --------------------------------------------------------------------------- #
# 配置：同一素材最多用（0=不限）
# --------------------------------------------------------------------------- #
def test_asset_max_uses_defaults_to_unlimited() -> None:
    assert MixcutFrameworkLimits().asset_max_uses_per_order == 0


@pytest.mark.parametrize("value", [0, 1, 50])
def test_asset_max_uses_accepts_zero_to_fifty(value: int) -> None:
    limits = MixcutFrameworkLimits(asset_max_uses_per_order=value)
    assert limits.asset_max_uses_per_order == value


@pytest.mark.parametrize("value", [-1, 51])
def test_asset_max_uses_out_of_range_is_rejected(value: int) -> None:
    with pytest.raises(ValidationError):
        MixcutFrameworkLimits(asset_max_uses_per_order=value)


def test_unknown_visual_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _dedupe(visualLevel="extreme")


# --------------------------------------------------------------------------- #
# 模型：组合签名部分唯一索引
# --------------------------------------------------------------------------- #
def _new_order_id() -> str:
    return f"o_{uuid.uuid4().hex[:16]}"


def _signature() -> str:
    return uuid.uuid4().hex + uuid.uuid4().hex  # 64 hex


async def _insert_cut(
    order_id: str,
    *,
    index: int,
    signature: str | None,
    status: str = "queued",
) -> str:
    async with get_session_factory()() as session:
        row = MixcutCut(
            order_id=order_id,
            index=index,
            status=status,
            seed="seed",
            picks=[],
            combo_signature=signature,
        )
        session.add(row)
        await session.commit()
        return row.id


def test_combo_signature_is_unique_per_order() -> None:
    order_id = _new_order_id()
    signature = _signature()

    asyncio.run(_insert_cut(order_id, index=0, signature=signature))

    async def duplicate() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutCut(
                    order_id=order_id,
                    index=1,
                    status="queued",
                    seed="seed",
                    picks=[],
                    combo_signature=signature,
                )
            )
            await session.commit()

    with pytest.raises(IntegrityError):
        asyncio.run(duplicate())


def test_same_combo_signature_in_another_order_is_allowed() -> None:
    signature = _signature()
    asyncio.run(_insert_cut(_new_order_id(), index=0, signature=signature))
    asyncio.run(_insert_cut(_new_order_id(), index=0, signature=signature))


def test_discarded_and_null_combo_signatures_do_not_block() -> None:
    order_id = _new_order_id()
    signature = _signature()
    # 旧行（NULL）可以有多条；discarded 行重复同一签名也不阻塞新行。
    asyncio.run(_insert_cut(order_id, index=0, signature=None))
    asyncio.run(_insert_cut(order_id, index=1, signature=None))
    asyncio.run(_insert_cut(order_id, index=2, signature=signature, status="discarded"))
    asyncio.run(_insert_cut(order_id, index=3, signature=signature))


# --------------------------------------------------------------------------- #
# 模型：cut_assets 唯一约束改为 (cut_id, segment_key)
# --------------------------------------------------------------------------- #
def _new_cut_id() -> str:
    return f"c_{uuid.uuid4().hex[:16]}"


def _add_cut_asset(cut_id: str, segment_key: str, asset_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutCutAsset(
                    cut_id=cut_id, segment_key=segment_key, asset_id=asset_id
                )
            )
            await session.commit()

    asyncio.run(run())


def test_same_asset_can_appear_in_different_segments_of_one_cut() -> None:
    """同一成片里同一素材可以出现在不同段（不同 segmentKey）。"""
    cut_id = _new_cut_id()
    asset_id = f"a_{uuid.uuid4().hex[:16]}"
    _add_cut_asset(cut_id, "s1", asset_id)
    _add_cut_asset(cut_id, "s2", asset_id)


def test_same_segment_cannot_repeat_in_one_cut() -> None:
    cut_id = _new_cut_id()
    asset_id = f"a_{uuid.uuid4().hex[:16]}"
    _add_cut_asset(cut_id, "s1", asset_id)
    with pytest.raises(IntegrityError):
        _add_cut_asset(cut_id, "s1", f"a_{uuid.uuid4().hex[:16]}")
