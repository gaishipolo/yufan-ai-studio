"""自动字幕（ADR-0016）：纯函数时间映射/切行 + worker 渲染集成。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import upload_mixcut_video

from db.session import get_session_factory
from infra.asr import ASR_MODEL_NAME, Transcript, TranscriptSegment
from modules.mixcut import transcripts, worker
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender
from modules.mixcut.subtitle import (
    AUTO_CUE_MAX_CHARS,
    AUTO_CUE_MIN_OVERLAP_SEC,
    AutoSubtitleSegment,
    auto_subtitle_cues,
    cues_to_srt,
    split_cue_text,
    text_to_srt,
)

API = "/api/v1"
VERSION = "fw-auto-sub-test-v1"
LANG = "zh"


def _transcript(*segments: tuple[float, float, str]) -> Transcript:
    return Transcript(
        text="".join(text for _, _, text in segments),
        segments=tuple(
            TranscriptSegment(start, end, text) for start, end, text in segments
        ),
        language=LANG,
        model=ASR_MODEL_NAME,
        model_version=VERSION,
    )


# --------------------------------------------------------------------------- #
# 纯函数（无 DB / ffmpeg）
# --------------------------------------------------------------------------- #


def test_auto_subtitle_maps_source_window_with_start_and_speed() -> None:
    segment = AutoSubtitleSegment(
        asset_id="a",
        start=2.0,
        source_duration=4.0,
        duration=2.0,
        speed=2.0,
        volume=1.0,
        has_audio=True,
    )
    transcript = _transcript(
        (2.0, 4.0, "你好"),
        (4.0, 6.0, "世界"),
        (1.0, 2.0, "前"),
        (5.0, 7.0, "尾"),
    )

    cues = auto_subtitle_cues([segment], {"a": transcript})

    assert [cue.text for cue in cues] == ["你好", "世界", "尾"]
    # 世界 [4,6] 与 尾 [5,7] 都映射到成片 [1,2] 区间内；重叠时前一条 end
    # 夹到后一条 start（世界 2.0 → 1.5）。
    assert [(round(cue.start, 6), round(cue.end, 6)) for cue in cues] == [
        (0.0, 1.0),
        (1.0, 1.5),
        (1.5, 2.0),
    ]
    srt = cues_to_srt(cues)
    assert "00:00:00,000 --> 00:00:01,000\n你好" in srt
    assert "00:00:01,000 --> 00:00:01,500\n世界" in srt
    assert "00:00:01,500 --> 00:00:02,000\n尾" in srt


def test_auto_subtitle_splits_long_segment_keeping_punctuation() -> None:
    text = "今天天气很好，我们一起去公园玩吧。然后再去吃个饭！"
    segment = AutoSubtitleSegment(
        asset_id="a",
        start=0.0,
        source_duration=10.0,
        duration=10.0,
        speed=1.0,
        volume=1.0,
        has_audio=True,
    )

    cues = auto_subtitle_cues([segment], {"a": _transcript((0.0, 10.0, text))})

    assert [cue.text for cue in cues] == [
        "今天天气很好，",
        "我们一起去公园玩吧。",
        "然后再去吃个饭！",
    ]
    assert all(len(cue.text) <= AUTO_CUE_MAX_CHARS for cue in cues)
    assert cues[0].start == pytest.approx(0.0)
    assert cues[0].end == pytest.approx(2.8)
    assert cues[1].start == pytest.approx(2.8)
    assert cues[1].end == pytest.approx(6.8)
    assert cues[2].start == pytest.approx(6.8)
    assert cues[2].end == pytest.approx(10.0)
    # 连续标点并入前一片
    assert split_cue_text("你好！！世界。") == ["你好！！", "世界。"]


def test_auto_subtitle_hard_splits_overlong_piece_by_chars() -> None:
    text = "一" * 40
    segment = AutoSubtitleSegment(
        asset_id="a",
        start=0.0,
        source_duration=4.0,
        duration=4.0,
        speed=1.0,
        volume=1.0,
        has_audio=True,
    )

    cues = auto_subtitle_cues([segment], {"a": _transcript((0.0, 4.0, text))})

    assert [len(cue.text) for cue in cues] == [18, 18, 4]
    assert "".join(cue.text for cue in cues) == text
    assert cues[0].start == pytest.approx(0.0)
    assert cues[0].end == pytest.approx(1.8)
    assert cues[1].start == pytest.approx(1.8)
    assert cues[1].end == pytest.approx(3.6)
    assert cues[2].start == pytest.approx(3.6)
    assert cues[2].end == pytest.approx(4.0)


def test_auto_subtitle_skips_muted_no_audio_and_image_segments() -> None:
    transcript = _transcript((0.0, 1.0, "不该出现"))
    segments = [
        AutoSubtitleSegment("a", 0.0, 1.0, 1.0, 1.0, 0.0, True),
        AutoSubtitleSegment("a", 0.0, 1.0, 1.0, 1.0, 1.0, False),
        AutoSubtitleSegment("a", 0.0, 1.0, 1.0, 1.0, 1.0, True, is_image=True),
    ]

    cues = auto_subtitle_cues(segments, {"a": transcript})

    assert cues == ()
    assert cues_to_srt(cues) == ""
    assert AUTO_CUE_MIN_OVERLAP_SEC == 0.2


def test_auto_subtitle_offsets_multi_segment_and_clamps_overlaps() -> None:
    first = AutoSubtitleSegment("a", 0.0, 2.0, 2.0, 1.0, 1.0, True)
    second = AutoSubtitleSegment("b", 0.0, 3.0, 3.0, 1.0, 1.0, True)
    transcripts = {
        "a": _transcript((0.0, 1.6, "前一"), (1.2, 2.0, "前二")),
        "b": _transcript((0.0, 3.0, "第二句")),
    }

    cues = auto_subtitle_cues([first, second], transcripts)

    assert [cue.text for cue in cues] == ["前一", "前二", "第二句"]
    assert [(round(cue.start, 6), round(cue.end, 6)) for cue in cues] == [
        (0.0, 1.2),
        (1.2, 2.0),
        (2.0, 5.0),
    ]


def test_auto_subtitle_returns_empty_when_no_transcript_segments() -> None:
    segment = AutoSubtitleSegment("a", 0.0, 2.0, 2.0, 1.0, 1.0, True)
    empty = Transcript(
        text="",
        segments=(),
        language=LANG,
        model=ASR_MODEL_NAME,
        model_version=VERSION,
    )

    assert auto_subtitle_cues([segment], {"a": empty}) == ()
    assert auto_subtitle_cues([segment], {}) == ()
    assert cues_to_srt(()) == ""


# --------------------------------------------------------------------------- #
# worker 集成（monkeypatch ffmpeg，无真实渲染）
# --------------------------------------------------------------------------- #


def _segment_config() -> dict:
    return {
        "schemaVersion": 2,
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
    }


def _auto_config(*, model_version: str = VERSION, language: str = LANG) -> dict:
    return {
        **_segment_config(),
        "subtitle": {
            "mode": "auto",
            "asrModelVersion": model_version,
            "asrLanguage": language,
        },
    }


def _insert_render(
    config: dict,
    picks: list[dict],
    *,
    subtitle_cues: list[dict] | None = None,
    subtitle_version: int = 0,
    subtitle_edited_by: str = "",
    subtitle_edited_at: datetime | None = None,
) -> tuple[str, str, str]:
    order_id = uuid.uuid4().hex
    cut_id = uuid.uuid4().hex
    render_id = uuid.uuid4().hex

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutOrder(
                    id=order_id,
                    title=f"自动字幕-{order_id[:6]}",
                    owner_id="u_001",
                    reviewer_id="u_001",
                    framework_id="",
                    product_id="",
                    config=config,
                    cut_count=1,
                    seed="auto-subtitle-seed",
                    status="rendering",
                    error="",
                    state_version=0,
                )
            )
            session.add(
                MixcutCut(
                    id=cut_id,
                    order_id=order_id,
                    index=0,
                    status="queued",
                    seed="auto-subtitle-seed:0",
                    picks=picks,
                    subtitle_cues=subtitle_cues,
                    subtitle_version=subtitle_version,
                    subtitle_edited_by=subtitle_edited_by,
                    subtitle_edited_at=subtitle_edited_at,
                )
            )
            session.add(
                MixcutRender(
                    id=render_id,
                    order_id=order_id,
                    cut_id=cut_id,
                    attempt=1,
                    status="queued",
                    progress=0,
                    temp_key="",
                    duration=None,
                    error="",
                    error_code="",
                    error_detail=None,
                )
            )
            await session.commit()

    asyncio.run(run())
    return order_id, cut_id, render_id


def _write_transcript(asset_id: str, segments: list[dict], *, text: str = "") -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await transcripts.write_transcript(
                session,
                asset_id=asset_id,
                model=ASR_MODEL_NAME,
                model_version=VERSION,
                language=LANG,
                status="succeeded",
                text=text,
                segments=segments,
            )
            await session.commit()

    asyncio.run(run())


async def _read_render(render_id: str) -> MixcutRender:
    async with get_session_factory()() as session:
        row = await session.get(MixcutRender, render_id)
        assert row is not None
        return row


async def _read_cut(cut_id: str) -> MixcutCut:
    async with get_session_factory()() as session:
        row = await session.get(MixcutCut, cut_id)
        assert row is not None
        return row


async def _read_order(order_id: str) -> MixcutOrder:
    async with get_session_factory()() as session:
        row = await session.get(MixcutOrder, order_id)
        assert row is not None
        return row


def _run_worker(monkeypatch: pytest.MonkeyPatch, render_id: str) -> dict[str, object]:
    from infra.queue.base import Job

    captured: dict[str, object] = {}

    def fake_build_command(segments, output, **kwargs):
        subtitle_path = kwargs.get("subtitle_path")
        captured["subtitle_path"] = subtitle_path
        captured["subtitle_text"] = (
            Path(subtitle_path).read_text(encoding="utf-8")
            if subtitle_path is not None
            else None
        )
        captured["output"] = output
        return ["fake-ffmpeg"]

    def fake_run(command, **kwargs):
        output = captured.get("output")
        if isinstance(output, Path):
            output.write_bytes(b"fake-mp4")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(worker, "build_command", fake_build_command)
    monkeypatch.setattr(worker.subprocess, "run", fake_run)
    asyncio.run(
        worker.render_cut(Job(name="mixcut.render", payload={"renderId": render_id}))
    )
    return captured


def _pick(asset_id: str, **extra: object) -> dict:
    return {"assetId": asset_id, "segmentKey": "s1", "durationSec": 1.0, **extra}


def test_review_render_stores_cues_without_burning_subtitles(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = admin_headers(client)
    asset = upload_mixcut_video(
        client, API, admin, name="auto-subtitle.mp4", has_audio=True
    )
    _write_transcript(
        asset["id"],
        [{"start": 0.0, "end": 1.0, "text": "测试字幕"}],
        text="测试字幕",
    )
    order_id, cut_id, render_id = _insert_render(
        _auto_config(), [_pick(asset["id"])]
    )

    captured = _run_worker(monkeypatch, render_id)

    # 审片渲染（review）不写 SRT、不传字幕滤镜：识别文本落 cut。
    assert captured["subtitle_path"] is None
    assert captured["subtitle_text"] is None
    render = asyncio.run(_read_render(render_id))
    assert render.status == "succeeded"
    assert render.kind == "review"
    cut = asyncio.run(_read_cut(cut_id))
    assert cut.status == "pending_review"
    assert cut.subtitle_cues == [{"start": 0.0, "end": 1.0, "text": "测试字幕"}]
    assert cut.subtitle_version == 0
    order = asyncio.run(_read_order(order_id))
    assert order.status == "pending_review"


def test_review_render_does_not_overwrite_edited_cues(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = admin_headers(client)
    asset = upload_mixcut_video(
        client, API, admin, name="auto-subtitle-edited.mp4", has_audio=True
    )
    _write_transcript(
        asset["id"],
        [{"start": 0.0, "end": 1.0, "text": "新识别文本"}],
        text="新识别文本",
    )
    edited = [{"start": 0.0, "end": 1.0, "text": "用户改过"}]
    edited_at = datetime(2026, 12, 15, 1, 2, 3, tzinfo=UTC)
    _, cut_id, render_id = _insert_render(
        _auto_config(),
        [_pick(asset["id"])],
        subtitle_cues=edited,
        subtitle_version=2,
        subtitle_edited_by="u_001",
        subtitle_edited_at=edited_at,
    )

    captured = _run_worker(monkeypatch, render_id)

    assert captured["subtitle_path"] is None
    render = asyncio.run(_read_render(render_id))
    assert render.status == "succeeded"
    cut = asyncio.run(_read_cut(cut_id))
    assert cut.status == "pending_review"
    assert cut.subtitle_cues == edited
    assert cut.subtitle_version == 2
    assert cut.subtitle_edited_by == "u_001"
    assert cut.subtitle_edited_at is not None


def test_worker_auto_subtitle_fails_when_transcript_missing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = admin_headers(client)
    asset = upload_mixcut_video(
        client, API, admin, name="auto-subtitle-missing.mp4", has_audio=True
    )
    _, cut_id, render_id = _insert_render(_auto_config(), [_pick(asset["id"])])

    _run_worker(monkeypatch, render_id)

    render = asyncio.run(_read_render(render_id))
    assert render.status == "failed"
    assert render.error_code == "RENDER_FAILED"
    assert render.error == "自动字幕缺少语音转写，请重新准备语音转写后重试"
    cut = asyncio.run(_read_cut(cut_id))
    assert cut.subtitle_cues is None


def test_worker_auto_subtitle_with_empty_transcript_skips_subtitles_filter(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = admin_headers(client)
    asset = upload_mixcut_video(
        client, API, admin, name="auto-subtitle-empty.mp4", has_audio=True
    )
    _write_transcript(asset["id"], [], text="无时间戳")
    _, cut_id, render_id = _insert_render(_auto_config(), [_pick(asset["id"])])

    captured = _run_worker(monkeypatch, render_id)

    assert captured["subtitle_path"] is None
    render = asyncio.run(_read_render(render_id))
    assert render.status == "succeeded"
    cut = asyncio.run(_read_cut(cut_id))
    assert cut.subtitle_cues == []


def test_worker_manual_subtitle_without_transcript_unchanged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = admin_headers(client)
    asset = upload_mixcut_video(client, API, admin, name="manual-subtitle.mp4")
    config = {
        **_segment_config(),
        "subtitle": {"format": "text", "content": "第一行\n第二行", "name": "a.txt"},
    }
    _, cut_id, render_id = _insert_render(config, [_pick(asset["id"])])

    captured = _run_worker(monkeypatch, render_id)

    assert captured["subtitle_path"] is not None
    assert captured["subtitle_text"] == text_to_srt("第一行\n第二行", 1.0)
    render = asyncio.run(_read_render(render_id))
    assert render.status == "succeeded"
    cut = asyncio.run(_read_cut(cut_id))
    assert cut.subtitle_cues is None


def test_worker_muted_segment_does_not_require_transcript(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = admin_headers(client)
    asset = upload_mixcut_video(
        client, API, admin, name="auto-subtitle-muted.mp4", has_audio=True
    )
    _, cut_id, render_id = _insert_render(
        _auto_config(), [_pick(asset["id"], volume=0.0, hasAudio=True)]
    )

    captured = _run_worker(monkeypatch, render_id)

    assert captured["subtitle_path"] is None
    render = asyncio.run(_read_render(render_id))
    assert render.status == "succeeded"
    cut = asyncio.run(_read_cut(cut_id))
    assert cut.subtitle_cues == []
