"""混剪渲染 worker：把一条 cut 的 picks 拼成临时成片。"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path
from typing import Any, cast

import imageio_ffmpeg
from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.logging import get_logger
from core.ports.library_lookup import LibraryAssetKind, LibraryAssetState, get_library_lookup
from db.session import get_session_factory
from infra import get_storage
from infra.queue.base import Job
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender
from modules.mixcut.render_plan import RenderSegment, build_command
from modules.mixcut.status import AWAITING_REVIEW_STATUSES, MixcutStatus
from workers import register_handler

logger = get_logger(__name__)

_TMP_PREFIX = "mixcut/tmp"


class _TempQuotaExceeded(RuntimeError):
    pass


@register_handler("mixcut.render")
async def render_cut(job: Job) -> None:
    render_id = str(job.payload.get("renderId") or "")
    if not render_id:
        return
    async with get_session_factory()() as session:
        claimed = cast(
            CursorResult[Any],
            await session.execute(
                update(MixcutRender)
                .where(MixcutRender.id == render_id, MixcutRender.status == MixcutStatus.QUEUED)
                .values(status=MixcutStatus.RENDERING, progress=5, error="", error_code="")
            ),
        )
        if (claimed.rowcount or 0) == 0:
            await session.rollback()
            return
        await session.commit()

        render = await session.get(MixcutRender, render_id)
        cut = await session.get(MixcutCut, render.cut_id) if render else None
        order = await session.get(MixcutOrder, render.order_id) if render else None
        if render is None or cut is None or order is None:
            return

        try:
            temp_key, duration, size_bytes = await _render(session, render, cut, order)
        except Exception as exc:  # noqa: BLE001 - 失败原因必须落库，不能只进日志
            logger.exception("混剪渲染失败 render=%s", render_id)
            render.status = MixcutStatus.FAILED
            render.progress = 0
            render.error = _user_error(exc)
            render.error_code = (
                "RENDER_TEMP_QUOTA"
                if isinstance(exc, _TempQuotaExceeded)
                else "RENDER_FAILED"
            )
            cut.status = MixcutStatus.FAILED
            order.status = MixcutStatus.FAILED
            order.error = render.error
            order.state_version += 1
            await session.commit()
            return

        render.status = MixcutStatus.SUCCEEDED
        render.progress = 100
        render.temp_key = temp_key
        render.temp_size_bytes = size_bytes
        render.duration = duration
        render.error = ""
        render.error_code = ""
        cut.status = MixcutStatus.PENDING_REVIEW
        await session.flush()
        awaiting = (
            await session.scalars(select(MixcutCut.status).where(MixcutCut.order_id == order.id))
        ).all()
        if any(status == MixcutStatus.FAILED for status in awaiting):
            order.status = MixcutStatus.FAILED
            order.error = "有片子渲染失败，请重试"
        elif all(status in AWAITING_REVIEW_STATUSES for status in awaiting):
            order.status = MixcutStatus.PENDING_REVIEW
            order.error = ""
            order.state_version += 1
        await session.commit()


async def recover_interrupted_renders() -> None:
    """worker 重启后，上次停在 rendering 的尝试不会自己回来，统一置为可重试。"""
    async with get_session_factory()() as session:
        renders = (
            await session.scalars(
                select(MixcutRender)
                .where(MixcutRender.status == MixcutStatus.RENDERING)
                .order_by(MixcutRender.updated_at)
                .limit(200)
            )
        ).all()
        if not renders:
            return
        for render in renders:
            render.status = MixcutStatus.FAILED
            render.progress = 0
            render.error_code = "RENDER_INTERRUPTED"
            render.error = "服务重启导致渲染中断，请重试"
            cut = await session.get(MixcutCut, render.cut_id)
            order = await session.get(MixcutOrder, render.order_id)
            if cut is not None:
                cut.status = MixcutStatus.FAILED
            if order is not None:
                order.status = MixcutStatus.FAILED
                order.error = render.error
                order.state_version += 1
        await session.commit()
        logger.warning("混剪启动恢复：%s 条中断渲染已置为失败", len(renders))


async def _render(
    session: AsyncSession, render: MixcutRender, cut: MixcutCut, order: MixcutOrder
) -> tuple[str, float, int]:
    storage = get_storage()
    lookup = get_library_lookup()
    picks = cut.picks or []
    asset_ids = [str(pick["assetId"]) for pick in picks]
    refs = await lookup.get_many(session, asset_ids)

    with tempfile.TemporaryDirectory(prefix="mixcut-render-") as folder:
        root = Path(folder)
        segments: list[RenderSegment] = []
        for index, pick in enumerate(picks):
            asset_id = str(pick["assetId"])
            ref = refs.get(asset_id)
            if ref is None or ref.state != LibraryAssetState.ACTIVE:
                raise RuntimeError("素材不可用")
            suffix = Path(ref.storage_key).suffix or ".mp4"
            path = root / f"input-{index}{suffix}"
            local = storage.local_path(ref.storage_key)
            if local is not None and local.is_file():
                path = local
            else:
                with path.open("wb") as handle:
                    async for chunk in storage.iter_chunks(ref.storage_key):
                        await asyncio.to_thread(handle.write, chunk)
            is_image = ref.kind == LibraryAssetKind.IMAGE
            clip = pick.get("clipDurationSec")
            start = float(pick.get("startSec") or 0.0)
            duration = float(pick.get("durationSec") or (3.0 if is_image else 1.0))
            total_sec = ref.duration_ms / 1000 if ref.duration_ms else None
            if total_sec is not None:
                # 片段不能越过原片尾部，否则会截出比设定更短的一段
                duration = max(0.1, min(duration, max(0.1, total_sec - start)))
            segments.append(
                RenderSegment(
                    path=path,
                    duration=duration,
                    has_audio=bool(ref.has_audio) and not is_image,
                    is_image=is_image,
                    start=start,
                    # 只有「片段时长」这条路才需要真的裁剪：整段原片时命令与
                    # 一期逐字相同（不裁剪），有片段时长时视频链要加 trim。
                    trim=clip is not None and not is_image,
                )
            )

        output = root / "output.mp4"
        settings = get_settings()
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            *build_command(
                segments,
                output,
                threads=settings.mixcut_ffmpeg_threads,
            ),
        ]
        result = await asyncio.to_thread(
            subprocess.run,
            command,
            capture_output=True,
            text=True,
            timeout=settings.mixcut_render_timeout_sec,
        )
        if result.returncode != 0 or not output.is_file():
            logger.warning("ffmpeg 失败 render=%s stderr=%s", render.id, result.stderr[-800:])
            raise RuntimeError("渲染失败")

        size_bytes = output.stat().st_size
        limit_mb = get_settings().mixcut_temp_storage_limit_mb
        if limit_mb > 0:
            used = int(
                await session.scalar(
                    select(func.coalesce(func.sum(MixcutRender.temp_size_bytes), 0)).where(
                        MixcutRender.order_id.in_(
                            select(MixcutOrder.id).where(
                                MixcutOrder.owner_id == order.owner_id
                            )
                        ),
                        MixcutRender.temp_key != "",
                        MixcutRender.id != render.id,
                    )
                )
                or 0
            )
            if used + size_bytes > limit_mb * 1024 * 1024:
                raise _TempQuotaExceeded()

        temp_key = f"{_TMP_PREFIX}/{order.id}/{cut.id}/{render.attempt}.mp4"
        await storage.put_file(temp_key, output, "video/mp4")
        return temp_key, sum(segment.duration for segment in segments), size_bytes


def _user_error(exc: Exception) -> str:
    if str(exc) == "素材不可用":
        return "素材已失效，请重做这条或补充素材"
    if isinstance(exc, subprocess.TimeoutExpired):
        return "渲染超时，请重试"
    if isinstance(exc, _TempQuotaExceeded):
        return "临时成片占用超限，请先审片或清理后重试"
    return "渲染失败，请重试"
