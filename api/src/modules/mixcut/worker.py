"""混剪渲染 worker：把一条 cut 的 picks 拼成临时成片。"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from sqlalchemy import select, update

from core.logging import get_logger
from core.ports.library_lookup import LibraryAssetKind, LibraryAssetState, get_library_lookup
from db.session import get_session_factory
from infra import get_storage
from infra.queue.base import Job
from modules.mixcut.models import MixcutAsset, MixcutCut, MixcutOrder, MixcutRender
from modules.mixcut.render_plan import RenderSegment, build_command
from workers import register_handler

logger = get_logger(__name__)

_TMP_PREFIX = "mixcut/tmp"


@register_handler("mixcut.render")
async def render_cut(job: Job) -> None:
    render_id = str(job.payload.get("renderId") or "")
    if not render_id:
        return
    async with get_session_factory()() as session:
        claimed = await session.execute(
            update(MixcutRender)
            .where(MixcutRender.id == render_id, MixcutRender.status == "queued")
            .values(status="rendering", progress=5, error="", error_code="")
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
            temp_key = await _render(session, render, cut, order)
        except Exception as exc:  # noqa: BLE001 - 失败原因必须落库，不能只进日志
            logger.exception("混剪渲染失败 render=%s", render_id)
            render.status = "failed"
            render.progress = 0
            render.error = _user_error(exc)
            render.error_code = "RENDER_FAILED"
            cut.status = "failed"
            order.status = "failed"
            order.error = render.error
            await session.commit()
            return

        render.status = "succeeded"
        render.progress = 100
        render.temp_key = temp_key
        render.error = ""
        render.error_code = ""
        cut.status = "pending_review"
        await session.flush()
        awaiting = (
            await session.scalars(select(MixcutCut.status).where(MixcutCut.order_id == order.id))
        ).all()
        if all(status in {"pending_review", "approved", "discarded"} for status in awaiting):
            order.status = "pending_review"
            order.error = ""
        await session.commit()


async def _render(session, render: MixcutRender, cut: MixcutCut, order: MixcutOrder) -> str:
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
            row = await session.get(MixcutAsset, asset_id)
            ref = refs.get(asset_id)
            if row is None or ref is None or ref.state != LibraryAssetState.ACTIVE:
                raise RuntimeError("素材不可用")
            suffix = Path(ref.storage_key).suffix or ".mp4"
            path = root / f"input-{index}{suffix}"
            local = storage.local_path(ref.storage_key)
            if local is not None and local.is_file():
                path = local
            else:
                with path.open("wb") as handle:
                    async for chunk in storage.iter_chunks(ref.storage_key):
                        handle.write(chunk)
            is_image = ref.kind == LibraryAssetKind.IMAGE
            duration = float(pick.get("durationSec") or (3.0 if is_image else 1.0))
            segments.append(
                RenderSegment(
                    path=path,
                    duration=duration,
                    has_audio=bool(ref.has_audio) and not is_image,
                    is_image=is_image,
                )
            )

        output = root / "output.mp4"
        command = [imageio_ffmpeg.get_ffmpeg_exe(), *build_command(segments, output)]
        result = await asyncio.to_thread(
            subprocess.run,
            command,
            capture_output=True,
            text=True,
            timeout=900,
        )
        if result.returncode != 0 or not output.is_file():
            logger.warning("ffmpeg 失败 render=%s stderr=%s", render.id, result.stderr[-800:])
            raise RuntimeError("渲染失败")

        temp_key = f"{_TMP_PREFIX}/{order.id}/{cut.id}/{render.attempt}.mp4"
        await storage.put_file(temp_key, output, "video/mp4")
        return temp_key


def _user_error(exc: Exception) -> str:
    if str(exc) == "素材不可用":
        return "素材已失效，请重做这条或补充素材"
    if isinstance(exc, subprocess.TimeoutExpired):
        return "渲染超时，请重试"
    return "渲染失败，请重试"
