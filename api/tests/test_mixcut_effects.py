"""画面扰动 B：effects 生成、speed 乘数、落库生命周期与真实渲染。

钉住 B1 的口径：

- `visual=false` / 旧 cut `effects=NULL` 时完全不扰动；
- 每 cut 独立随机、同 seed 同 index 稳定；
- 倍率只乘进每段 `pick.speed`，不改变 A 的源区间；
- create/update/remake 生成并落库，retry 只复用；
- 真实 ffmpeg 能渲出 1080×1920，字幕链在扰动之后。
"""

from __future__ import annotations

import asyncio
import re
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import imageio_ffmpeg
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
    as_order_config,
)
from modules.mixcut.orders import MixcutOrderService
from modules.mixcut.pools import PoolAsset, SegmentPool
from modules.mixcut.render_plan import RenderSegment, build_burn_command, build_command
from modules.mixcut.scope_config import ScopeLimits

API = "/api/v1"

EFFECT_KEYS = {
    "version",
    "zoom",
    "rotation_deg",
    "brightness",
    "contrast",
    "saturation",
    "speed",
}


# --------------------------------------------------------------------------- #
# effects 生成
# --------------------------------------------------------------------------- #


def test_effects_are_in_range_and_stable_for_same_seed_index() -> None:
    first = MixcutOrderService._make_cut_effects("seed-1", 0)
    again = MixcutOrderService._make_cut_effects("seed-1", 0)

    assert first == again
    assert set(first) == EFFECT_KEYS
    assert first["version"] == 2
    assert 1.07 <= first["zoom"] <= 1.10
    assert 0.3 <= first["rotation_deg"] <= 0.6
    assert -0.03 <= first["brightness"] <= 0.03
    assert -0.03 <= first["contrast"] <= 0.03
    assert -0.05 <= first["saturation"] <= 0.05
    assert 1.02 <= first["speed"] <= 1.03


def test_effects_differ_between_cuts() -> None:
    first = MixcutOrderService._make_cut_effects("seed-1", 0)
    second = MixcutOrderService._make_cut_effects("seed-1", 1)

    assert first != second, "同一单的每条成片应有不同扰动参数"


def test_visual_defaults_false_and_travels_with_dedupe() -> None:
    assert MixcutDedupe().visual is False

    framework = MixcutFrameworkConfig(
        segments=[MixcutOrderSegment(key="s1", category_id="cat_front")],
        dedupe=MixcutDedupe(visual=True),
    )
    assert as_order_config(framework).dedupe.visual is True


# --------------------------------------------------------------------------- #
# _generate：speed 乘数与 A 的源区间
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


def _limits() -> ScopeLimits:
    return ScopeLimits(
        max_pool=1000,
        max_manual=100,
        asset_max_duration_sec=100,
        cut_max_duration_sec=1000,
        folder_max_depth=8,
        folder_include_descendants=True,
    )


def _config(*, visual: bool = True, speed: float = 1.0) -> MixcutOrderConfig:
    return MixcutOrderConfig(
        segments=[
            MixcutOrderSegment(
                key="s1", category_id="cat_front", speed=speed
            )
        ],
        limits=MixcutFrameworkLimits(asset_max_uses_per_order=1),
        dedupe=MixcutDedupe(overlap="none", visual=visual),
    )


def _generate(
    monkeypatch: pytest.MonkeyPatch,
    *,
    speed: float = 1.0,
    cut_effects: list[dict[str, Any]] | None = None,
):
    monkeypatch.setattr(orders_module, "get_scope_limits", _limits)
    service = MixcutOrderService.__new__(MixcutOrderService)
    return service._generate(
        _config(visual=cut_effects is not None, speed=speed),
        {"s1": _pool("s1", 10.0)},
        1,
        "seed-1",
        cut_effects=cut_effects,
    )


def test_effect_speed_is_baked_into_pick_speed_but_not_source_span(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    effects = MixcutOrderService._make_cut_effects("seed-1", 0)
    generated, shortage = _generate(
        monkeypatch, speed=2.0, cut_effects=[effects]
    )

    assert shortage is None
    pick = generated[0][0]
    effective = 2.0 * effects["speed"]
    assert pick["speed"] == pytest.approx(effective)
    assert pick["durationSec"] == pytest.approx(10.0 / effective)
    # A 的源区间 = durationSec × speed，仍应回到原片 10 秒。
    assert MixcutOrderService._source_span(pick) == pytest.approx((0.0, 10.0))


def test_no_effects_keeps_old_speed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated, shortage = _generate(monkeypatch, speed=2.0, cut_effects=None)

    assert shortage is None
    pick = generated[0][0]
    assert pick["speed"] == 2.0
    assert pick["durationSec"] == pytest.approx(5.0)


# --------------------------------------------------------------------------- #
# API：estimate/create、落库、生命周期
# --------------------------------------------------------------------------- #


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _product(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"扰动产品-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _videos(durations: list[float]) -> list[str]:
    return [
        insert_asset(
            name=f"effects-{index}-{_suffix()}.mp4",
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


def _config_body(*, visual: bool, speed: float = 1.0) -> dict[str, Any]:
    segment: dict[str, Any] = {
        "key": "s1",
        "categoryId": "cat_front",
        "tagIds": [],
        "folderIds": [],
        "includeAssetIds": [],
        "excludeAssetIds": [],
    }
    if speed != 1:
        segment["speed"] = speed
    return {
        "segments": [segment],
        "limits": {"assetMaxUsesPerOrder": 1},
        "dedupe": {"overlap": "none", "visual": visual},
    }


def _order_body(
    product_id: str,
    *,
    visual: bool,
    cut_count: int = 1,
    speed: float = 1.0,
    preview_seed: str | None = "seed-x",
    submit: bool = False,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "productId": product_id,
        "config": _config_body(visual=visual, speed=speed),
        "cutCount": cut_count,
    }
    if preview_seed is not None:
        body["previewSeed"] = preview_seed
    if submit:
        body["submit"] = True
    return body


def _estimate(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    *,
    visual: bool,
    cut_count: int = 1,
    speed: float = 1.0,
    preview_seed: str = "seed-x",
) -> dict[str, Any]:
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(
            product_id,
            visual=visual,
            cut_count=cut_count,
            speed=speed,
            preview_seed=preview_seed,
        ),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _create(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    *,
    visual: bool,
    cut_count: int = 1,
    speed: float = 1.0,
    preview_seed: str = "seed-x",
    submit: bool = False,
) -> dict[str, Any]:
    response = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product_id,
            visual=visual,
            cut_count=cut_count,
            speed=speed,
            preview_seed=preview_seed,
            submit=submit,
        ),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _cut_rows(order_id: str) -> list[tuple[dict[str, Any] | None, list[dict[str, Any]]]]:
    async def run() -> list[tuple[dict[str, Any] | None, list[dict[str, Any]]]]:
        from sqlalchemy import select

        from db.session import get_session_factory
        from modules.mixcut.models import MixcutCut

        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutCut)
                    .where(MixcutCut.order_id == order_id)
                    .order_by(MixcutCut.index)
                )
            ).all()
            return [(row.effects, list(row.picks or [])) for row in rows]

    return asyncio.run(run())


def test_visual_off_has_no_effects_and_estimate_keeps_old_bounds(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)

    estimate = _estimate(client, headers, product, visual=False)
    order = _create(client, headers, product, visual=False)

    assert estimate["minDurationSec"] == pytest.approx(10.0)
    assert estimate["maxDurationSec"] == pytest.approx(10.0)
    assert _cut_rows(order["id"])[0][0] is None


def test_visual_on_generates_effects_and_estimate_covers_actual_output(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)

    estimate = _estimate(client, headers, product, visual=True)
    order = _create(client, headers, product, visual=True)
    effects, picks = _cut_rows(order["id"])[0]

    assert effects is not None
    assert set(effects) == EFFECT_KEYS
    assert 1.02 <= effects["speed"] <= 1.03
    pick = picks[0]
    assert pick["speed"] == pytest.approx(effects["speed"])
    assert pick["durationSec"] == pytest.approx(10.0 / effects["speed"])
    assert estimate["minDurationSec"] <= pick["durationSec"] <= estimate["maxDurationSec"]
    assert estimate["minDurationSec"] == pytest.approx(10.0 / 1.03)
    assert estimate["maxDurationSec"] == pytest.approx(10.0 / 1.02)
    # estimate 与 create 用同一个 seed/index 的 effects。
    assert effects == MixcutOrderService._make_cut_effects("seed-x", 0)


def test_two_cuts_get_different_effects(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0, 12.0]), product_id=product)

    order = _create(client, headers, product, visual=True, cut_count=2)
    effects = [row[0] for row in _cut_rows(order["id"])]

    assert len(effects) == 2
    assert effects[0] is not None and effects[1] is not None
    assert effects[0] != effects[1]


def test_update_draft_regenerates_or_clears_effects(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)
    order = _create(client, headers, product, visual=True)
    first = _cut_rows(order["id"])[0][0]
    assert first is not None

    cleared = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"config": _config_body(visual=False), "cutCount": 1},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert _cut_rows(order["id"])[0][0] is None

    regenerated = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"config": _config_body(visual=True), "cutCount": 1},
        headers=headers,
    )
    assert regenerated.status_code == 200, regenerated.text
    second = _cut_rows(order["id"])[0][0]
    assert second is not None
    assert second != first, "重建 cut 要用新 seed 重新生成 effects"


def test_retry_reuses_effects_and_picks(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0]), product_id=product)
    order = _create(client, headers, product, visual=True, submit=True)
    before = _cut_rows(order["id"])[0]
    cut_id = order["cuts"][0]["id"]

    async def mark_failed() -> None:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutCut

        async with get_session_factory()() as session:
            cut = await session.get(MixcutCut, cut_id)
            assert cut is not None
            cut.status = "failed"
            await session.commit()

    asyncio.run(mark_failed())
    retried = client.post(f"{API}/mixcut/cuts/{cut_id}/retry", headers=headers)

    assert retried.status_code == 200, retried.text
    assert _cut_rows(order["id"])[0] == before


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


def test_remake_generates_new_effects(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    _add(client, headers, _videos([10.0, 12.0]), product_id=product)
    order = _create(client, headers, product, visual=True)
    cut_id = order["cuts"][0]["id"]
    before = _cut_rows(order["id"])[0]
    _mark_pending_review(client, order["id"], [cut_id])

    remade = client.post(
        f"{API}/mixcut/cuts/{cut_id}/review",
        json={"decision": "reject", "reason": "换一条", "onReject": "remake"},
        headers=headers,
    )

    assert remade.status_code == 200, remade.text
    after = _cut_rows(order["id"])[0]
    assert after[0] is not None
    assert after[0] != before[0], "重做必须换一组扰动参数"
    assert after[1] != before[1], "换 effects 后 picks 也应重选"


# --------------------------------------------------------------------------- #
# 渲染：effects 链顺序、atempo 两级、真实输出
# --------------------------------------------------------------------------- #


def _video(
    path: Path, *, duration: int = 2, extra_vf: str | None = None
) -> Path:
    args = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=160x120:rate=30:duration={duration}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration}",
    ]
    if extra_vf:
        args += ["-vf", extra_vf]
    args += [
        "-shortest",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(path),
    ]
    subprocess.run(args, check=True, capture_output=True)
    return path


def _graph(command: list[str]) -> str:
    return command[command.index("-filter_complex") + 1]


def _media_duration(path: Path) -> float:
    probe = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
    )
    match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", probe.stderr)
    assert match, probe.stderr
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _signalstats(path: Path) -> dict[str, float]:
    """解出整段视频的 signalstats（只读探测，不写媒体）。"""
    probe = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "info",
            "-i",
            str(path),
            "-vf",
            "signalstats,metadata=print",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert probe.returncode == 0, probe.stderr
    stats: dict[str, float] = {}
    for line in probe.stderr.splitlines():
        match = re.search(r"lavfi\.signalstats\.([A-Z]+)=([\d.]+)", line)
        if match:
            stats[match.group(1)] = float(match.group(2))
    return stats


def _black_segments(path: Path) -> list[tuple[float, float]]:
    """整段黑帧检测；返回 (start, end) 列表（阈值按正常暗片留余量）。"""
    probe = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "info",
            "-i",
            str(path),
            "-vf",
            "blackdetect=d=0.1:pix_th=0.10",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert probe.returncode == 0, probe.stderr
    segments: list[tuple[float, float]] = []
    for line in probe.stderr.splitlines():
        match = re.search(r"black_start:([\d.]+) black_end:([\d.]+)", line)
        if match:
            segments.append((float(match.group(1)), float(match.group(2))))
    return segments


def test_effects_zero_deltas_add_no_eq_filter(tmp_path: Path) -> None:
    """三者全 0 时不追加 eq（条件仍按原始 delta 判断，避免永远加 eq）。"""
    command = build_command(
        [
            RenderSegment(
                path=tmp_path / "in.mp4",
                duration=1.0,
                has_audio=True,
                effects={
                    "zoom": 1.0,
                    "rotation_deg": 0.0,
                    "brightness": 0.0,
                    "contrast": 0.0,
                    "saturation": 0.0,
                },
            )
        ],
        tmp_path / "out.mp4",
    )

    assert "eq=" not in _graph(command)


def test_effects_filter_runs_after_concat_and_before_subtitles(
    tmp_path: Path,
) -> None:
    srt = tmp_path / "sub.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    command = build_command(
        [
            RenderSegment(
                path=tmp_path / "in.mp4",
                duration=1.0,
                has_audio=True,
                effects={
                    "zoom": 1.08,
                    "rotation_deg": 0.4,
                    "brightness": 0.01,
                    "contrast": -0.01,
                    "saturation": 0.02,
                },
            )
        ],
        tmp_path / "out.mp4",
        subtitle_path=srt,
    )
    graph = _graph(command)

    assert "concat=n=1:v=1:a=1[vout][aout]" in graph
    assert "scale=1168:2074,rotate=0.4*PI/180:ow=iw:oh=ih,crop=1080:1920" in graph
    # contrast/saturation 存的是增量，eq 的中性值是 1.0：必须按 1 + delta 输出。
    assert "eq=brightness=0.01:contrast=0.99:saturation=1.02" in graph
    assert "setsar=1,format=yuv420p[veff]" in graph
    assert "[veff]subtitles=" in graph
    assert "[vout]subtitles=" not in graph
    assert graph.index("[vout]scale=") < graph.index("[veff]subtitles=")


def test_speed_above_two_splits_into_two_atempo_stages(tmp_path: Path) -> None:
    command = build_command(
        [
            RenderSegment(
                path=tmp_path / "in.mp4",
                duration=10.3 / 2.06,
                source_duration=10.3,
                has_audio=True,
                speed=2.06,
            )
        ],
        tmp_path / "out.mp4",
    )
    graph = _graph(command)

    assert "atempo=2,atempo=1.03" in graph
    assert "atempo=2.06" not in graph


def test_effects_render_real_1080x1920_video_and_keep_subtitle_order(
    tmp_path: Path,
) -> None:
    source = _video(tmp_path / "src.mp4", duration=2)
    srt = tmp_path / "sub.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\n字幕\n", encoding="utf-8")
    output = tmp_path / "out.mp4"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        *build_command(
            [
                RenderSegment(
                    path=source,
                    duration=2.0,
                    has_audio=True,
                    effects={
                        "zoom": 1.08,
                        "rotation_deg": 0.4,
                        "brightness": 0.01,
                        "contrast": -0.01,
                        "saturation": 0.02,
                    },
                )
            ],
            output,
            subtitle_path=srt,
        ),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=120)
    probe = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(output)],
        capture_output=True,
        text=True,
    )

    assert output.is_file() and output.stat().st_size > 0
    assert "1080x1920" in probe.stderr
    assert "[veff]subtitles=" in _graph(command)
    assert _media_duration(output) == pytest.approx(2.0, abs=0.2)


def test_effects_render_keeps_luma_range_and_color(tmp_path: Path) -> None:
    """真实渲染回归：扰动后不能变成平灰/去饱和。

    `_make_cut_effects` 存的是增量（contrast ±0.03、saturation ±0.05），而 ffmpeg
    `eq` 的中性值是 1.0。旧实现把增量直接透传（contrast≈0、saturation≈0），
    实测输出 `YLOW=122, YHIGH=123, UAVG/VAVG≈127` —— 整帧压成均匀灰。
    本用例用彩色 `testsrc2` 源做真实渲染，守住「亮度有范围、色度偏离中性」。
    """
    source = _video(
        tmp_path / "src.mp4",
        duration=1,
        # testsrc2 的彩色在整段平均后 U/V 也会接近 127（对称抵消）；偏红才能让
        # 「色度是否被去饱和」在 UAVG/VAVG 上可判（正常 VAVG≈148，平灰≈127）。
        extra_vf="colorchannelmixer=rr=1.8:gg=0.2:bb=0.2",
    )
    output = tmp_path / "effect.mp4"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        *build_command(
            [
                RenderSegment(
                    path=source,
                    duration=1.0,
                    has_audio=True,
                    effects={
                        "zoom": 1.08,
                        "rotation_deg": 0.4,
                        "brightness": 0.01,
                        "contrast": -0.01,
                        "saturation": 0.02,
                    },
                )
            ],
            output,
        ),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=120)
    assert output.is_file() and output.stat().st_size > 0

    stats = _signalstats(output)
    for key in ("YLOW", "YHIGH", "UAVG", "VAVG"):
        assert key in stats, f"signalstats 缺少 {key}: {stats}"

    # 平灰时 YHIGH-YLOW ≈ 1；偏红彩色源实测 ≈70，40 留足余量。
    assert stats["YHIGH"] - stats["YLOW"] >= 40, f"亮度被压平：{stats}"
    # 去饱和时 UAVG/VAVG 都贴近 127；偏红源实测 VAVG≈148（偏差 ≈21）。
    assert max(abs(stats["UAVG"] - 127), abs(stats["VAVG"] - 127)) >= 5, (
        f"画面被去饱和（色度贴近中性 127）：{stats}"
    )
    assert _black_segments(output) == [], "输出中出现黑帧"


def test_two_stage_atempo_render_has_expected_duration(tmp_path: Path) -> None:
    source = _video(tmp_path / "src.mp4", duration=2)
    output = tmp_path / "out.mp4"
    speed = 2.06
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        *build_command(
            [
                RenderSegment(
                    path=source,
                    duration=2.0 / speed,
                    source_duration=2.0,
                    has_audio=True,
                    speed=speed,
                )
            ],
            output,
        ),
    ]
    subprocess.run(command, check=True, capture_output=True, timeout=120)

    assert output.is_file() and output.stat().st_size > 0
    assert "atempo=2,atempo=1.03" in _graph(command)
    assert _media_duration(output) == pytest.approx(2.0 / speed, abs=0.15)


def test_build_burn_command_real_ffmpeg_burns_subtitle_and_keeps_audio(
    tmp_path: Path,
) -> None:
    """ADR-0017 方案 B：对已有成片二次编码烧录字幕，视频重编码、音频 copy。

    真实 ffmpeg 回归：输出存在、时长保持、视频/音频流都在；命令带字幕滤镜
    与 `-c:a copy` / `-c:v libx264`。
    """
    source = _video(tmp_path / "src.mp4", duration=2)
    subtitle = tmp_path / "sub.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,500\n字幕\n", encoding="utf-8")
    output = tmp_path / "final.mp4"
    burn_args = build_burn_command(source, output, subtitle_path=subtitle, threads=2)
    command = [imageio_ffmpeg.get_ffmpeg_exe(), *burn_args]
    subprocess.run(command, check=True, capture_output=True, timeout=120)

    assert output.is_file() and output.stat().st_size > 0
    assert _media_duration(output) == pytest.approx(2.0, abs=0.2)
    assert any("subtitles=filename='" in arg for arg in burn_args)
    assert any("force_style=" in arg for arg in burn_args)
    assert burn_args[burn_args.index("-c:a") + 1] == "copy"
    assert burn_args[burn_args.index("-c:v") + 1] == "libx264"
    probe = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(output)],
        capture_output=True,
        text=True,
    )
    assert "Video:" in probe.stderr
    assert "Audio:" in probe.stderr