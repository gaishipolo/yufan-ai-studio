"""镜头边界检测与缓存：检测、缓存读取、幂等与失败落库。

检测用真实 ffmpeg（内置 imageio-ffmpeg）：用两段纯色拼出一个 1 秒处的硬切，
断言能检出；静帧视频没有边界。缓存读取路径不允许再调用 ffmpeg。
"""

from __future__ import annotations

import asyncio
import subprocess
import uuid
from pathlib import Path

import imageio_ffmpeg
import pytest
from sqlalchemy import delete

from db.session import get_session_factory
from modules.mixcut import scene
from modules.mixcut.models import MixcutSceneBoundary


def _ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def _make_cut_video(path: Path, seconds: float = 2.0) -> None:
    half = seconds / 2
    subprocess.run(
        [
            _ffmpeg(),
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=black:s=320x240:d={half}",
            "-f",
            "lavfi",
            "-i",
            f"color=white:s=320x240:d={half}",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1[v]",
            "-map",
            "[v]",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _make_static_video(path: Path, seconds: float = 1.0) -> None:
    subprocess.run(
        [
            _ffmpeg(),
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=red:s=64x64:d={seconds}",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _asset_id() -> str:
    return f"sc_{uuid.uuid4().hex[:12]}"


async def _wipe(asset_ids: list[str]) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(MixcutSceneBoundary).where(
                MixcutSceneBoundary.library_asset_id.in_(asset_ids)
            )
        )
        await session.commit()


def test_detects_a_hard_cut(tmp_path: Path) -> None:
    video = tmp_path / "cut.mp4"
    _make_cut_video(video)

    boundaries = scene.detect_boundaries(video, total_sec=2.0)

    assert any(0.5 < value < 1.5 for value in boundaries), boundaries
    assert boundaries == sorted(set(boundaries)), "边界必须升序去重"


def test_static_video_has_no_boundaries(tmp_path: Path) -> None:
    video = tmp_path / "static.mp4"
    _make_static_video(video)

    assert scene.detect_boundaries(video, total_sec=1.0) == []


def test_read_uses_cache_and_never_detects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = _asset_id()

    def boom(*_: object, **__: object) -> list[float]:
        raise AssertionError("read_boundaries 不应调用 ffmpeg")

    monkeypatch.setattr(scene, "detect_boundaries", boom)

    async def run() -> None:
        async with get_session_factory()() as session:
            await scene.write_boundaries(
                session, asset_id, 12.0, [3.0, 6.0], status="ok"
            )
            await session.commit()
            got = await scene.read_boundaries(session, [asset_id])
            assert got[asset_id] == [3.0, 6.0]

    try:
        asyncio.run(run())
    finally:
        asyncio.run(_wipe([asset_id]))


def test_compute_is_idempotent_for_the_same_duration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "cut.mp4"
    _make_cut_video(video)
    asset_id = _asset_id()
    calls = {"count": 0}

    def fake(path: Path, total_sec: float) -> list[float]:
        calls["count"] += 1
        return [1.0]

    monkeypatch.setattr(scene, "detect_boundaries", fake)

    async def run() -> None:
        async with get_session_factory()() as session:
            await scene.compute_boundaries(session, asset_id, 2.0, video)
            await scene.compute_boundaries(session, asset_id, 2.0, video)
            await session.commit()

    try:
        asyncio.run(run())
    finally:
        asyncio.run(_wipe([asset_id]))

    assert calls["count"] == 1, "同一素材同一时长只应检测一次（幂等）"


def test_compute_marks_failure_without_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "missing.mp4"
    video.write_bytes(b"not-a-video")
    asset_id = _asset_id()

    def boom(*_: object, **__: object) -> list[float]:
        raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=10)

    monkeypatch.setattr(scene, "detect_boundaries", boom)

    async def run() -> MixcutSceneBoundary:
        async with get_session_factory()() as session:
            row = await scene.compute_boundaries(session, asset_id, 2.0, video)
            await session.commit()
            return row

    try:
        row = asyncio.run(run())
    finally:
        asyncio.run(_wipe([asset_id]))

    assert row.status == "failed"
    assert row.error, "失败原因要落库"
    assert row.boundaries == []