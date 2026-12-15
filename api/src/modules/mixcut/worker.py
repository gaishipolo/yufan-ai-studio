"""混剪渲染 worker：把一条 cut 的 picks 拼成临时成片。"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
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
from infra.asr import ASR_MODEL_NAME
from infra.asr import get_status as get_asr_status
from infra.queue.base import Job
from modules.mixcut import scene
from modules.mixcut import transcripts as transcript_cache
from modules.mixcut.frameworks import MixcutSubtitle, load_order_config
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender, MixcutSceneBoundary
from modules.mixcut.render_errors import RenderCommandError, build_error_detail
from modules.mixcut.render_plan import RenderSegment, build_command
from modules.mixcut.status import AWAITING_REVIEW_STATUSES, MixcutStatus
from modules.mixcut.subtitle import (
    AutoSubtitleSegment,
    auto_subtitle_cues,
    cues_to_srt,
    text_to_srt,
    write_srt,
)
from workers import register_handler

logger = get_logger(__name__)

_TMP_PREFIX = "mixcut/tmp"


class _TempQuotaExceeded(RuntimeError):
    pass


@register_handler("mixcut.scene")
async def compute_scene_boundaries(job: Job) -> None:
    """镜头边界检测 job：结果落缓存；失败只写 failed，绝不抛给调用方。

    幂等：同素材同时长同检测器版本已经算过（含 failed）就直接返回，
    重复投递不会重复解码。
    """
    asset_id = str(job.payload.get("assetId") or "")
    duration_sec = float(job.payload.get("durationSec") or 0)
    if not asset_id or duration_sec <= 0:
        return
    async with get_session_factory()() as session:
        existing = await session.get(MixcutSceneBoundary, asset_id)
        if scene.is_cache_fresh(existing, duration_sec):
            return
        refs = await get_library_lookup().get_many(session, [asset_id])
        ref = refs.get(asset_id)
        if (
            ref is None
            or ref.kind != LibraryAssetKind.VIDEO
            or not ref.storage_key
        ):
            await scene.write_boundaries(
                session, asset_id, duration_sec, [], status="failed", error="素材不可用"
            )
            await session.commit()
            return
        try:
            async with scene.materialize(get_storage(), ref.storage_key) as path:
                await scene.compute_boundaries(session, asset_id, duration_sec, path)
            await session.commit()
        except Exception:  # noqa: BLE001 - 检测失败不能影响队列/请求
            logger.exception("镜头边界 job 失败 asset=%s", asset_id)
            await session.rollback()
            try:
                await scene.write_boundaries(
                    session,
                    asset_id,
                    duration_sec,
                    [],
                    status="failed",
                    error="镜头边界检测失败",
                )
                await session.commit()
            except Exception:  # noqa: BLE001 - 写失败也不抛
                logger.exception("镜头边界失败状态落库失败 asset=%s", asset_id)
                await session.rollback()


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
        if (
            order.status == MixcutStatus.DISCARDED
            or render.status != MixcutStatus.RENDERING
        ):
            # 抢到 job 后已被取消/状态已变：不跑 ffmpeg。
            return
        order_id = order.id
        cut_id = cut.id

        try:
            temp_key, duration, size_bytes = await _render(session, render, cut, order)
        except Exception as exc:  # noqa: BLE001 - 失败原因必须落库，不能只进日志
            logger.exception("混剪渲染失败 render=%s", render_id)
            code = (
                "RENDER_TEMP_QUOTA"
                if isinstance(exc, _TempQuotaExceeded)
                else "RENDER_FAILED"
            )
            message = _user_error(exc)
            detail = build_error_detail(
                code,
                message,
                # ffmpeg 非零退出带 exit code/stderr；其它失败（素材失效/超时等）
                # 没有这些字段，详情里保持 None。
                exit_code=getattr(exc, "exit_code", None),
                stderr=getattr(exc, "stderr", None),
            )
            await _finalize_render(
                session,
                render_id=render_id,
                order_id=order_id,
                cut_id=cut_id,
                success=False,
                error=message,
                error_code=code,
                error_detail=detail,
            )
            return

        await _finalize_render(
            session,
            render_id=render_id,
            order_id=order_id,
            cut_id=cut_id,
            success=True,
            temp_key=temp_key,
            duration=duration,
            size_bytes=size_bytes,
        )


async def _finalize_render(
    session: AsyncSession,
    *,
    render_id: str,
    order_id: str,
    cut_id: str,
    success: bool,
    temp_key: str | None = None,
    duration: float = 0.0,
    size_bytes: int = 0,
    error: str = "",
    error_code: str = "",
    error_detail: dict[str, Any] | None = None,
) -> bool:
    """终态栅栏：先锁 order/render 再确认状态，取消先到则丢弃结果。

    与 cancel 的 `FOR UPDATE` 串行：cancel 先提交 → 这里看到 discarded/非 rendering，
    回滚并删除本次已上传的 temp；worker 先提交 → cancel 看到 pending_review 返回 409。
    """
    await session.rollback()
    order = await session.scalar(
        select(MixcutOrder).where(MixcutOrder.id == order_id).with_for_update()
    )
    render = await session.scalar(
        select(MixcutRender).where(MixcutRender.id == render_id).with_for_update()
    )
    cut = await session.get(MixcutCut, cut_id)
    discarded = (
        order is None
        or render is None
        or cut is None
        or order.status == MixcutStatus.DISCARDED
        or render.status != MixcutStatus.RENDERING
    )
    if discarded:
        await session.rollback()
        if temp_key:
            try:
                await get_storage().delete(temp_key)
            except Exception:  # noqa: BLE001 - 删除失败由 24h GC 兜底
                logger.warning("取消后删除临时代失败 render=%s", render_id, exc_info=True)
        return False

    assert order is not None and render is not None and cut is not None
    if success:
        render.status = MixcutStatus.SUCCEEDED
        render.progress = 100
        render.temp_key = temp_key or ""
        render.temp_size_bytes = size_bytes
        render.duration = duration
        render.error = ""
        render.error_code = ""
        render.error_detail = None
        cut.status = MixcutStatus.PENDING_REVIEW
        await session.flush()
        awaiting = (
            await session.scalars(
                select(MixcutCut.status).where(MixcutCut.order_id == order.id)
            )
        ).all()
        if any(status == MixcutStatus.FAILED for status in awaiting):
            order.status = MixcutStatus.FAILED
            order.error = "有片子渲染失败，请重试"
        elif all(status in AWAITING_REVIEW_STATUSES for status in awaiting):
            order.status = MixcutStatus.PENDING_REVIEW
            order.error = ""
            order.state_version += 1
    else:
        render.status = MixcutStatus.FAILED
        render.progress = 0
        render.error = error
        render.error_code = error_code
        render.error_detail = error_detail
        cut.status = MixcutStatus.FAILED
        order.status = MixcutStatus.FAILED
        order.error = error
        order.state_version += 1
    await session.commit()
    return True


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
            # 无 stderr/exit code：只写受控的 code/message（其余字段为 None）。
            render.error_detail = build_error_detail(
                "RENDER_INTERRUPTED", render.error
            )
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
            speed = float(pick.get("speed") or 1.0)
            if is_image:
                # 图片没有“源/输出时长”概念：忽略倍速（与 render_plan 一致）。
                speed = 1.0
            raw_volume = pick.get("volume")
            volume = float(raw_volume) if isinstance(raw_volume, (int, float)) else 1.0
            transition = str(pick.get("transition") or "none")
            next_pick = picks[index + 1] if index + 1 < len(picks) else None
            next_transition = str((next_pick or {}).get("transition") or "none")
            duration_out = float(pick.get("durationSec") or (3.0 if is_image else 1.0))
            total_sec = ref.duration_ms / 1000 if ref.duration_ms else None
            if is_image:
                # 图片没有“源时长/倍速”语义：输出时长按 pick，加速只对视频。
                source_duration = duration_out
            else:
                source_duration = (
                    float(clip) if clip is not None else duration_out * speed
                )
                if total_sec is not None:
                    # 片段不能越过原片尾部；变速前按源长度夹。
                    source_duration = max(
                        0.1, min(source_duration, max(0.1, total_sec - start))
                    )
                duration_out = max(0.1, source_duration / speed)
            segments.append(
                RenderSegment(
                    path=path,
                    duration=duration_out,
                    has_audio=bool(ref.has_audio) and not is_image,
                    is_image=is_image,
                    start=start,
                    source_duration=source_duration,
                    speed=speed,
                    volume=volume,
                    transition=transition,
                    next_transition=next_transition,
                    # 只有「片段时长」这条路才需要真的裁剪：整段原片时命令与
                    # 一期逐字相同（不裁剪），有片段时长时视频链要加 trim。
                    trim=clip is not None and not is_image,
                    effects=cut.effects,
                )
            )

        output = root / "output.mp4"
        config = load_order_config(order.config)
        total_duration = sum(segment.duration for segment in segments)

        subtitle_path: Path | None = None
        subtitle = config.subtitle
        if subtitle is not None and subtitle.mode == "auto":
            subtitle_path = await _auto_subtitle_file(
                session, subtitle, picks, segments, root
            )
        elif subtitle is not None and subtitle.content:
            content = subtitle.content
            if subtitle.format == "text":
                try:
                    content = text_to_srt(content, total_duration)
                except ValueError as exc:
                    raise RuntimeError("字幕内容无法生成字幕文件") from exc
            subtitle_path = root / "subtitle.srt"
            try:
                write_srt(subtitle_path, content)
            except OSError as exc:
                raise RuntimeError("字幕文件写入失败") from exc

        music_path: Path | None = None
        music_volume = 0.3
        if config.music is not None:
            music = config.music
            music_volume = music.volume
            music_refs = await lookup.get_many(session, [music.asset_id])
            music_ref = music_refs.get(music.asset_id)
            if (
                music_ref is None
                or music_ref.kind != LibraryAssetKind.AUDIO
                or music_ref.state != LibraryAssetState.ACTIVE
                or not music_ref.storage_key
            ):
                raise RuntimeError("配乐素材不可用")
            suffix = Path(music_ref.storage_key).suffix or ".mp3"
            local_music = storage.local_path(music_ref.storage_key)
            if local_music is not None and local_music.is_file():
                music_path = local_music
            else:
                music_path = root / f"music{suffix}"
                with music_path.open("wb") as handle:
                    async for chunk in storage.iter_chunks(music_ref.storage_key):
                        await asyncio.to_thread(handle.write, chunk)

        settings = get_settings()
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            *build_command(
                segments,
                output,
                threads=settings.mixcut_ffmpeg_threads,
                subtitle_path=subtitle_path,
                music_path=music_path,
                music_volume=music_volume,
                total_duration=total_duration,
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
            # 带上 exit code 与 stderr：worker 在 catch 里脱敏/截断后落库。
            raise RenderCommandError(
                "渲染失败",
                exit_code=result.returncode,
                stderr=result.stderr,
            )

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
    if str(exc) == "配乐素材不可用":
        return "配乐素材已失效，请更换或移除配乐后重试"
    if str(exc) == "自动字幕缺少语音转写":
        return "自动字幕缺少语音转写，请重新准备语音转写后重试"
    if str(exc) == "字幕内容无法生成字幕文件":
        return "字幕内容无法生成字幕文件，请检查文本或改用 SRT"
    if str(exc) == "字幕文件写入失败":
        return "字幕文件写入失败，请重试"
    if isinstance(exc, subprocess.TimeoutExpired):
        return "渲染超时，请重试"
    if isinstance(exc, _TempQuotaExceeded):
        return "临时成片占用超限，请先审片或清理后重试"
    return "渲染失败，请重试"


async def _auto_subtitle_file(
    session: AsyncSession,
    subtitle: MixcutSubtitle,
    picks: Sequence[Mapping[str, object]],
    segments: Sequence[RenderSegment],
    root: Path,
) -> Path | None:
    """自动字幕（ADR-0016）：读固化键的转写缓存 → 纯函数生成 cue → 写 SRT。

    fail-closed：有音轨、未静音、非图片的 pick 缺 succeeded 转写直接失败
    （render_cut 落 RENDER_FAILED + 用户文案）；无 cue（无音轨 / 全静音 /
    转写为空）返回 None，不写文件、不加 `subtitles` 滤镜。
    """
    asr = get_asr_status()
    version = subtitle.asr_model_version or asr.model_version
    language = subtitle.asr_language or asr.language
    pairs = list(zip(picks, segments, strict=True))
    asset_ids = sorted({str(pick["assetId"]) for pick, _ in pairs})
    transcripts = await transcript_cache.read_transcripts(
        session, asset_ids, version, language, model=ASR_MODEL_NAME
    )
    required = {
        str(pick["assetId"])
        for pick, seg in pairs
        if seg.has_audio and not seg.is_image and seg.volume > 0
    }
    missing = sorted(asset_id for asset_id in required if asset_id not in transcripts)
    if missing:
        raise RuntimeError("自动字幕缺少语音转写")
    cues = auto_subtitle_cues(
        [
            AutoSubtitleSegment(
                asset_id=str(pick["assetId"]),
                start=seg.start,
                source_duration=(
                    seg.source_duration
                    if seg.source_duration is not None
                    else seg.duration * seg.speed
                ),
                duration=seg.duration,
                speed=seg.speed,
                volume=seg.volume,
                has_audio=seg.has_audio,
                is_image=seg.is_image,
            )
            for pick, seg in pairs
        ],
        transcripts,
    )
    if not cues:
        return None
    path = root / "subtitle.srt"
    try:
        write_srt(path, cues_to_srt(cues))
    except OSError as exc:
        raise RuntimeError("字幕文件写入失败") from exc
    return path
