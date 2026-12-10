"""口播转写 worker：幂等、claim、失败落库、无音轨与启动恢复。"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

import imageio_ffmpeg
import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, put_blob
from sqlalchemy import update

from core.config import get_settings
from db.base import utcnow
from db.session import get_session_factory
from infra import asr as asr_infra
from infra.asr import ASR_MODEL_NAME, AsrUnavailable
from infra.asr.base import Transcript, TranscriptSegment
from infra.queue.base import Job
from modules.mixcut import transcription_worker, transcripts
from modules.mixcut.models import MixcutAssetTranscript

VERSION = "fw-worker-test-v1"
LANG = "zh"


def _video_bytes() -> bytes:
    with tempfile.TemporaryDirectory(prefix="asr-video-") as folder:
        path = Path(folder) / "clip.mp4"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=64x64:rate=10:duration=1",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                "-shortest",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        return path.read_bytes()


def _asset(*, has_audio: bool = True) -> str:
    key = f"tests/asr/{uuid.uuid4().hex}.mp4"
    put_blob(key, _video_bytes(), "video/mp4")
    return insert_asset(
        name=f"asr-{uuid.uuid4().hex[:8]}.mp4",
        kind="video",
        mime_type="video/mp4",
        owner_id="u_001",
        state="active",
        visibility="personal",
        storage_key=key,
        size_bytes=1024,
        duration=1.0,
        width=64,
        height=64,
        has_audio=has_audio,
    )


class _FakeTranscriber:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    def transcribe(self, path: Path, language: str) -> Transcript:
        self.calls += 1
        assert path.is_file(), path
        assert path.suffix == ".wav"
        assert language == LANG
        if self.fail:
            raise RuntimeError("模型推理失败")
        return Transcript(
            text="你好。世界。",
            segments=(
                TranscriptSegment(0.0, 0.4, "你好。"),
                TranscriptSegment(0.4, 1.0, "世界。"),
            ),
            language=LANG,
            model=ASR_MODEL_NAME,
            model_version=VERSION,
        )


async def _row(asset_id: str) -> MixcutAssetTranscript | None:
    async with get_session_factory()() as session:
        return await session.get(
            MixcutAssetTranscript, (asset_id, ASR_MODEL_NAME, VERSION, LANG)
        )


async def _add_pending(asset_id: str, status: str = "pending") -> None:
    async with get_session_factory()() as session:
        await transcripts.write_transcript(
            session,
            asset_id=asset_id,
            model=ASR_MODEL_NAME,
            model_version=VERSION,
            language=LANG,
            status=status,
        )
        await session.commit()


async def _set_status(asset_id: str, status: str, *, age_sec: float = 0) -> None:
    async with get_session_factory()() as session:
        await session.execute(
            update(MixcutAssetTranscript)
            .where(
                MixcutAssetTranscript.library_asset_id == asset_id,
                MixcutAssetTranscript.model == ASR_MODEL_NAME,
                MixcutAssetTranscript.model_version == VERSION,
                MixcutAssetTranscript.language == LANG,
            )
            .values(status=status, updated_at=utcnow() - timedelta(seconds=age_sec))
        )
        await session.commit()


def _job(asset_id: str) -> Job:
    return Job(
        name="mixcut.transcribe",
        payload={"assetId": asset_id, "modelVersion": VERSION, "language": LANG},
    )


def test_success_writes_text_and_segments_and_is_idempotent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id = _asset()
    asyncio.run(_add_pending(asset_id))
    fake = _FakeTranscriber()
    monkeypatch.setattr(transcription_worker, "get_transcriber", lambda: fake)

    asyncio.run(transcription_worker.transcribe_asset(_job(asset_id)))

    row = asyncio.run(_row(asset_id))
    assert row is not None
    assert row.status == "succeeded"
    assert row.text == "你好。世界。"
    assert row.segments[0]["text"] == "你好。"
    assert row.computed_at is not None
    assert fake.calls == 1

    asyncio.run(transcription_worker.transcribe_asset(_job(asset_id)))
    assert fake.calls == 1, "succeeded 必须直接返回，不重复转写"


def test_fresh_running_is_skipped_and_stale_is_reclaimed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh = _asset()
    stale = _asset()
    asyncio.run(_add_pending(fresh, "running"))
    asyncio.run(_add_pending(stale, "running"))
    asyncio.run(_set_status(fresh, "running", age_sec=1))
    asyncio.run(
        _set_status(
            stale,
            "running",
            age_sec=get_settings().asr_timeout_sec + 300,
        )
    )
    fake = _FakeTranscriber()
    monkeypatch.setattr(transcription_worker, "get_transcriber", lambda: fake)

    asyncio.run(transcription_worker.transcribe_asset(_job(fresh)))
    assert fake.calls == 0
    assert asyncio.run(_row(fresh)).status == "running"  # type: ignore[union-attr]

    asyncio.run(transcription_worker.transcribe_asset(_job(stale)))
    assert fake.calls == 1
    assert asyncio.run(_row(stale)).status == "succeeded"  # type: ignore[union-attr]


def test_failure_is_recorded_without_raising(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id = _asset()
    asyncio.run(_add_pending(asset_id))
    fake = _FakeTranscriber(fail=True)
    monkeypatch.setattr(transcription_worker, "get_transcriber", lambda: fake)

    asyncio.run(transcription_worker.transcribe_asset(_job(asset_id)))

    row = asyncio.run(_row(asset_id))
    assert row is not None
    assert row.status == "failed"
    assert "模型推理失败" in row.error
    assert row.computed_at is not None
    assert fake.calls == 1


def test_no_audio_is_not_downloaded_or_transcribed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id = _asset(has_audio=False)
    asyncio.run(_add_pending(asset_id))
    fake = _FakeTranscriber()
    monkeypatch.setattr(transcription_worker, "get_transcriber", lambda: fake)

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("无音轨不应下载/抽音频")

    monkeypatch.setattr(transcription_worker, "extract_audio", boom)

    asyncio.run(transcription_worker.transcribe_asset(_job(asset_id)))

    assert fake.calls == 0
    row = asyncio.run(_row(asset_id))
    assert row is not None
    assert row.status == "failed"
    assert "无音轨" in row.error


def test_startup_recovery_only_fails_stale_running(
    client: TestClient,
) -> None:
    stale = _asset()
    fresh = _asset()
    asyncio.run(_add_pending(stale, "running"))
    asyncio.run(_add_pending(fresh, "running"))
    asyncio.run(
        _set_status(
            stale,
            "running",
            age_sec=get_settings().asr_timeout_sec + 300,
        )
    )
    asyncio.run(_set_status(fresh, "running", age_sec=1))

    asyncio.run(transcription_worker.recover_interrupted_transcripts())

    stale_row = asyncio.run(_row(stale))
    fresh_row = asyncio.run(_row(fresh))
    assert stale_row is not None and stale_row.status == "failed"
    assert "请重试" in stale_row.error
    assert fresh_row is not None and fresh_row.status == "running"

def test_optional_asr_packages_are_lazy(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "faster_whisper" not in sys.modules

    monkeypatch.setattr(get_settings(), "asr_provider", "off")
    status = asr_infra.get_status()
    assert status.available is False
    assert "off" in status.reason
    with pytest.raises(AsrUnavailable):
        asr_infra.get_transcriber()

    monkeypatch.setattr(get_settings(), "asr_provider", "local")
    status = asr_infra.get_status()
    if not status.available:
        assert "faster-whisper" in status.reason or "依赖" in status.reason
