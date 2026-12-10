"""`mixcut.transcribe`：把候选池原片转成文本缓存。

幂等：succeeded 直接返回；running 未过期跳过、过期重置；pending/failed 用
CAS 抢到 running 后才执行。转写/下载/抽音频的任何失败都落 failed，不向队列
抛异常（`max_attempts=1`，重试由用户 retryFailed 触发）。
"""

from __future__ import annotations

import asyncio
import tempfile
import weakref
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult

from core.config import get_settings
from core.logging import get_logger
from core.ports.library_lookup import LibraryAssetState, get_library_lookup
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from infra.asr import ASR_MODEL_NAME, get_transcriber
from infra.asr.audio import extract_audio
from infra.queue.base import Job
from modules.mixcut import scene
from modules.mixcut.models import MixcutAssetTranscript
from workers import register_handler

logger = get_logger(__name__)

_GATES: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)
def _gate() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    gate = _GATES.get(loop)
    if gate is None:
        gate = asyncio.Semaphore(get_settings().asr_max_concurrency)
        _GATES[loop] = gate
    return gate


def _stale_before() -> datetime:
    return utcnow() - timedelta(seconds=get_settings().asr_timeout_sec + 120)


def _is_fresh_running(row: MixcutAssetTranscript) -> bool:
    updated = row.updated_at
    if updated is None:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    return updated >= _stale_before()


async def _claim(asset_id: str, model_version: str, language: str) -> bool:
    """pending/failed → running；running 过期先重置。返回是否抢到。"""
    async with get_session_factory()() as session:
        row = await session.get(
            MixcutAssetTranscript,
            (asset_id, ASR_MODEL_NAME, model_version, language),
        )
        if row is None or row.status == "succeeded":
            return False
        if row.status == "running" and _is_fresh_running(row):
            return False
        if row.status == "running":
            await session.execute(
                update(MixcutAssetTranscript)
                .where(*_where(asset_id, model_version, language))
                .where(MixcutAssetTranscript.status == "running")
                .where(MixcutAssetTranscript.updated_at < _stale_before())
                .values(status="pending", updated_at=utcnow())
                .execution_options(synchronize_session=False)
            )
        claimed = cast(
            CursorResult[Any],
            await session.execute(
                update(MixcutAssetTranscript)
                .where(*_where(asset_id, model_version, language))
                .where(MixcutAssetTranscript.status.in_(("pending", "failed")))
                .values(status="running", error="", updated_at=utcnow())
                .execution_options(synchronize_session=False)
            ),
        )
        if claimed.rowcount != 1:
            await session.rollback()
            return False
        await session.commit()
        return True


def _where(asset_id: str, model_version: str, language: str) -> tuple[Any, ...]:
    return (
        MixcutAssetTranscript.library_asset_id == asset_id,
        MixcutAssetTranscript.model == ASR_MODEL_NAME,
        MixcutAssetTranscript.model_version == model_version,
        MixcutAssetTranscript.language == language,
    )


async def _finish(
    asset_id: str,
    model_version: str,
    language: str,
    *,
    status: str,
    text: str = "",
    segments: list[dict[str, Any]] | None = None,
    error: str = "",
) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            update(MixcutAssetTranscript)
            .where(*_where(asset_id, model_version, language))
            .where(MixcutAssetTranscript.status == "running")
            .values(
                status=status,
                text=text,
                segments=segments or [],
                error=error[:300],
                computed_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()


async def _fail(
    asset_id: str, model_version: str, language: str, message: str
) -> None:
    logger.warning(
        "口播转写失败 asset=%s version=%s: %s",
        asset_id,
        model_version,
        message,
    )
    await _finish(
        asset_id, model_version, language, status="failed", error=message
    )


@register_handler("mixcut.transcribe")
async def transcribe_asset(job: Job) -> None:
    asset_id = str(job.payload.get("assetId") or "")
    model_version = str(job.payload.get("modelVersion") or "")
    language = str(job.payload.get("language") or "")
    if not asset_id or not model_version or not language:
        return
    if not await _claim(asset_id, model_version, language):
        return

    async with get_session_factory()() as session:
        try:
            refs = await get_library_lookup().get_many(session, [asset_id])
            ref = refs.get(asset_id)
            if ref is None or ref.state != LibraryAssetState.ACTIVE:
                raise RuntimeError("素材不存在或不可用")
            if not ref.has_audio:
                raise RuntimeError("无音轨素材不转写")
            if not ref.storage_key:
                raise RuntimeError("素材没有可读取的存储对象")
            async with _gate():
                with tempfile.TemporaryDirectory(prefix="mixcut-asr-") as folder:
                    root = Path(folder)
                    async with scene.materialize(get_storage(), ref.storage_key) as source:
                        audio_path = root / "audio.wav"
                        await asyncio.to_thread(
                            extract_audio,
                            source,
                            audio_path,
                            timeout=60.0,
                        )
                        transcriber = get_transcriber()
                        transcript = await asyncio.wait_for(
                            asyncio.to_thread(
                                transcriber.transcribe, audio_path, language
                            ),
                            timeout=get_settings().asr_timeout_sec,
                        )
            segments = [
                {
                    "start": float(segment.start),
                    "end": float(segment.end),
                    "text": segment.text,
                }
                for segment in transcript.segments
            ]
            await _finish(
                asset_id,
                model_version,
                language,
                status="succeeded",
                text=transcript.text,
                segments=segments,
            )
        except Exception as exc:  # noqa: BLE001 - 失败必须落库，不抛给队列
            await _fail(asset_id, model_version, language, str(exc))


async def recover_interrupted_transcripts() -> None:
    """启动恢复：把遗留且超时的 running 判 failed，不自动重发。"""
    async with get_session_factory()() as session:
        await session.execute(
            update(MixcutAssetTranscript)
            .where(MixcutAssetTranscript.status == "running")
            .where(MixcutAssetTranscript.updated_at < _stale_before())
            .values(
                status="failed",
                error="worker 中断，请重试",
                computed_at=utcnow(),
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()