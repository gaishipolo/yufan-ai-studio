"""镜头边界检测与缓存（ADR-0004）。

片段时长 + 随机入点需要「从哪个镜头开始」。检测是**全片解码**量级，
所以只在后台 job 里算一次并落库；选材路径只读缓存（`read_boundaries`），
未命中/失败时回退 `start=0`，绝不阻塞建单。

- 检测：ffmpeg `scdet` + `metadata=print`，解析 `lavfi.scd.time`；
- 忽略 0 与结尾，升序去重；
- 缓存幂等键 = `library_asset_id + duration_sec + detector_version`；
- 失败/超时也落库（status=failed），避免每次建单都重试坏素材。
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import subprocess
import tempfile
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import imageio_ffmpeg
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from db.base import utcnow
from infra import get_queue
from infra.queue.base import Job
from modules.mixcut.models import MixcutSceneBoundary

logger = get_logger(__name__)

__all__ = [
    "DETECTOR_VERSION",
    "compute_boundaries",
    "detect_boundaries",
    "enqueue_scene_job",
    "is_cache_fresh",
    "materialize",
    "read_boundaries",
    "write_boundaries",
]

#: 检测算法版本：算法/参数变化时递增，旧缓存自然失效（幂等键含它）。
DETECTOR_VERSION = "scdet-v1"
#: 单条检测的 subprocess 超时（秒）。
DETECT_TIMEOUT_SEC = 10.0
#: 结尾附近的边界不采纳（文件尾部常出现一整段静音的伪切换）。
_EDGE_EPSILON = 0.05

_SCENE_TIME = re.compile(r"lavfi\.scd\.time=([0-9]+(?:\.[0-9]+)?)")


def detect_boundaries(
    path: Path, total_sec: float, *, timeout: float = DETECT_TIMEOUT_SEC
) -> list[float]:
    """跑一次 ffmpeg 场景检测，返回升序去重的边界时间点（秒）。"""
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-nostdin",
        "-i",
        str(path),
        "-an",
        "-vf",
        "scdet=threshold=20,metadata=print:key=lavfi.scd.time:file=-",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-1:] or ["ffmpeg 检测失败"]
        raise RuntimeError(tail[0])
    text = f"{result.stdout or ''}\n{result.stderr or ''}"
    limit = max(0.1, float(total_sec) - _EDGE_EPSILON)
    values = {
        round(float(raw), 3)
        for raw in _SCENE_TIME.findall(text)
        if _EDGE_EPSILON < float(raw) < limit
    }
    return sorted(values)


async def read_boundaries(
    session: AsyncSession, asset_ids: Sequence[str]
) -> dict[str, list[float]]:
    """只读缓存（不检测）：只返回当前检测器版本、状态为 ok 的边界。"""
    wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
    if not wanted:
        return {}
    rows = (
        await session.scalars(
            select(MixcutSceneBoundary).where(
                MixcutSceneBoundary.library_asset_id.in_(wanted),
                MixcutSceneBoundary.detector_version == DETECTOR_VERSION,
                MixcutSceneBoundary.status == "ok",
            )
        )
    ).all()
    return {
        row.library_asset_id: [float(value) for value in (row.boundaries or [])]
        for row in rows
        if row.boundaries
    }


def is_cache_fresh(row: MixcutSceneBoundary | None, duration_sec: float) -> bool:
    """同一素材、同一时长、同一检测器版本已经算过（含 failed），不再重跑。"""
    if row is None:
        return False
    if row.detector_version != DETECTOR_VERSION:
        return False
    if abs(float(row.duration_sec) - float(duration_sec)) > 0.001:
        return False
    return row.status in {"ok", "empty", "failed"}


async def write_boundaries(
    session: AsyncSession,
    asset_id: str,
    duration_sec: float,
    boundaries: Sequence[float],
    *,
    status: str,
    error: str = "",
) -> MixcutSceneBoundary:
    """upsert 缓存行；不提交，由调用方决定事务边界。"""
    row = await session.get(MixcutSceneBoundary, asset_id)
    if row is None:
        row = MixcutSceneBoundary(library_asset_id=asset_id)
        session.add(row)
    row.duration_sec = float(duration_sec)
    row.detector_version = DETECTOR_VERSION
    row.boundaries = [float(value) for value in boundaries]
    row.status = status
    row.error = error[:300]
    row.computed_at = utcnow()
    await session.flush()
    return row


async def compute_boundaries(
    session: AsyncSession, asset_id: str, duration_sec: float, path: Path
) -> MixcutSceneBoundary:
    """检测并写缓存（幂等：同一时长/版本已算过直接返回旧行）。"""
    existing = await session.get(MixcutSceneBoundary, asset_id)
    if is_cache_fresh(existing, duration_sec):
        return existing  # type: ignore[return-value]
    try:
        boundaries = await asyncio.to_thread(detect_boundaries, path, duration_sec)
    except Exception as exc:  # noqa: BLE001 - 失败也要落库，不能抛给请求
        logger.warning("镜头边界检测失败 asset=%s: %s", asset_id, exc)
        return await write_boundaries(
            session, asset_id, duration_sec, [], status="failed", error=str(exc)
        )
    return await write_boundaries(
        session,
        asset_id,
        duration_sec,
        boundaries,
        status="ok" if boundaries else "empty",
    )


async def enqueue_scene_job(asset_id: str, duration_sec: float) -> None:
    """入队一条边界检测；同素材同时长同版本不重复入队。"""
    await get_queue().enqueue(
        Job(
            name="mixcut.scene",
            payload={"assetId": asset_id, "durationSec": float(duration_sec)},
            idempotency_key=(
                f"mixcut.scene:{asset_id}:{float(duration_sec):.3f}:{DETECTOR_VERSION}"
            ),
            max_attempts=1,
            timeout_sec=60,
        )
    )


@contextlib.asynccontextmanager
async def materialize(storage: object, storage_key: str) -> AsyncIterator[Path]:
    """把原片拿到本地路径：本地盘直接给路径，远端存储下载到临时目录。"""
    local = storage.local_path(storage_key)  # type: ignore[attr-defined]
    if local is not None and await asyncio.to_thread(Path(local).is_file):
        yield Path(local)
        return
    suffix = Path(storage_key).suffix or ".mp4"
    with tempfile.TemporaryDirectory(prefix="mixcut-scene-") as folder:
        path = Path(folder) / f"input{suffix}"
        with path.open("wb") as handle:
            async for chunk in storage.iter_chunks(storage_key):  # type: ignore[attr-defined]
                await asyncio.to_thread(handle.write, chunk)
        yield path