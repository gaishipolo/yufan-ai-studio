"""final 渲染（ADR-0017 T4）：二次编码烧录字幕、入库与失败/取消路径。"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import imageio_ffmpeg
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import blob_exists
from sqlalchemy import select

from db.session import get_session_factory
from infra import get_storage
from infra.queue.base import Job
from modules.mixcut import worker
from modules.mixcut.errors import MixcutIngestFailed
from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender
from modules.mixcut.render_plan import build_burn_command
from modules.mixcut.subtitle import SubtitleCue, cues_to_srt

API = "/api/v1"


def _small_mp4(*, tag: str = "base") -> bytes:
    """生成可入库的小 mp4；tag 写入 metadata 保证每次字节摘要不同（避开同人去重）。"""
    with tempfile.TemporaryDirectory(prefix="mixcut-final-worker-") as folder:
        path = Path(folder) / "out.mp4"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=64x64:rate=10:duration=0.5",
                "-metadata",
                f"comment={tag}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        return path.read_bytes()


def _put_video(key: str) -> None:
    asyncio.run(get_storage().put(key, _small_mp4(tag=uuid.uuid4().hex), "video/mp4"))


def _config() -> dict:
    return {
        "schemaVersion": 2,
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
        "subtitle": {"mode": "auto"},
    }


def _final_key(order_id: str, cut_id: str, attempt: int) -> str:
    return f"mixcut/tmp/{order_id}/{cut_id}/{attempt}.mp4"


def _insert_final_setup(
    *,
    cues: list[dict] | None,
    review_temp_key: str,
) -> tuple[str, str, str, str]:
    """建 rendering 工单 + queued cut(cues) + succeeded review + queued final。"""
    order_id = uuid.uuid4().hex
    cut_id = uuid.uuid4().hex
    review_id = uuid.uuid4().hex
    final_id = uuid.uuid4().hex

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                MixcutOrder(
                    id=order_id,
                    title=f"烧录字幕-{order_id[:6]}",
                    owner_id="u_001",
                    reviewer_id="u_001",
                    framework_id="",
                    product_id="",
                    config=_config(),
                    cut_count=1,
                    seed="final-seed",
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
                    seed="final-seed:0",
                    picks=[],
                    subtitle_cues=cues,
                    subtitle_version=0,
                    subtitle_edited_by="",
                    subtitle_edited_at=None,
                )
            )
            session.add(
                MixcutRender(
                    id=review_id,
                    order_id=order_id,
                    cut_id=cut_id,
                    attempt=1,
                    kind="review",
                    status="succeeded",
                    progress=100,
                    temp_key=review_temp_key,
                    temp_size_bytes=1024 if review_temp_key else 0,
                    duration=1.0,
                    error="",
                    error_code="",
                    library_asset_id="",
                )
            )
            session.add(
                MixcutRender(
                    id=final_id,
                    order_id=order_id,
                    cut_id=cut_id,
                    attempt=2,
                    kind="final",
                    status="queued",
                    progress=0,
                    temp_key="",
                    duration=None,
                    error="",
                    error_code="",
                    library_asset_id="",
                )
            )
            await session.commit()

    asyncio.run(run())
    return order_id, cut_id, final_id, review_id


async def _read_state(
    order_id: str,
    cut_id: str,
    final_id: str,
    review_id: str,
) -> dict:
    async with get_session_factory()() as session:
        order = await session.get(MixcutOrder, order_id)
        cut = await session.get(MixcutCut, cut_id)
        final = await session.get(MixcutRender, final_id)
        review = await session.get(MixcutRender, review_id)
        assert order is not None and cut is not None and final is not None
        assert review is not None
        return {
            "order_status": order.status,
            "order_error": order.error,
            "order_finished_at": order.finished_at,
            "cut_status": cut.status,
            "cut_cues": cut.subtitle_cues,
            "cut_version": cut.subtitle_version,
            "final_status": final.status,
            "final_kind": final.kind,
            "final_temp_key": final.temp_key,
            "final_temp_size_bytes": final.temp_size_bytes,
            "final_library_asset_id": final.library_asset_id,
            "final_error": final.error,
            "final_error_code": final.error_code,
            "final_error_detail": final.error_detail,
            "review_status": review.status,
            "review_temp_key": review.temp_key,
            "review_temp_size_bytes": review.temp_size_bytes,
        }


async def _latest_render(cut_id: str) -> dict:
    async with get_session_factory()() as session:
        row = await session.scalar(
            select(MixcutRender)
            .where(MixcutRender.cut_id == cut_id)
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        assert row is not None
        return {
            "id": row.id,
            "attempt": row.attempt,
            "kind": row.kind,
            "status": row.status,
            "library_asset_id": row.library_asset_id,
            "temp_key": row.temp_key,
            "error": row.error,
            "error_code": row.error_code,
        }


def _assets_for_source(source_key: str) -> list[dict]:
    from modules.library.models import LibraryAsset

    async def run() -> list[dict]:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(LibraryAsset).where(LibraryAsset.source_key == source_key)
                )
            ).all()
            return [
                {
                    "id": row.id,
                    "origin": row.origin,
                    "storage_key": row.storage_key,
                    "name": row.name,
                    "owner_id": row.owner_id,
                }
                for row in rows
            ]

    return asyncio.run(run())


class _BurnFake:
    """记录烧录命令/srt 内容并伪造 ffmpeg 输出（默认真实小 mp4，供入库）。"""

    def __init__(
        self,
        *,
        output_bytes: bytes | None = None,
        returncode: int = 0,
        stderr: str = "",
        on_run=None,
    ) -> None:
        self.output_bytes = (
            output_bytes
            if output_bytes is not None
            else _small_mp4(tag=uuid.uuid4().hex)
        )
        self.returncode = returncode
        self.stderr = stderr
        self.on_run = on_run
        self.calls = 0
        self.commands: list[list[str]] = []
        self.burn_args: list[list[str]] = []
        self.srt_texts: list[str] = []
        self.output_path: Path | None = None
        self.input_paths: list[Path] = []

    def build(self, input_path, output, *, subtitle_path, **kwargs):
        self.input_paths.append(Path(input_path))
        self.srt_texts.append(Path(subtitle_path).read_text(encoding="utf-8"))
        args = build_burn_command(
            input_path, output, subtitle_path=subtitle_path, **kwargs
        )
        self.burn_args.append(list(args))
        self.output_path = Path(output)
        return args

    def run(self, command, **kwargs):
        self.calls += 1
        self.commands.append(list(command))
        if self.on_run is not None:
            self.on_run(command)
        if self.returncode == 0 and self.output_path is not None:
            self.output_path.write_bytes(self.output_bytes)
        return SimpleNamespace(returncode=self.returncode, stderr=self.stderr)


def _run_worker(
    monkeypatch: pytest.MonkeyPatch,
    render_id: str,
    fake: _BurnFake | None = None,
    *,
    expect_no_burn: bool = False,
) -> None:
    if expect_no_burn:
        def fail_burn(*args, **kwargs):
            raise AssertionError("全空文本不应调用烧录命令")

        def fail_run(*args, **kwargs):
            raise AssertionError("全空文本不应调用 ffmpeg")

        monkeypatch.setattr(
            worker, "build_burn_command", fail_burn, raising=False
        )
        monkeypatch.setattr(
            worker,
            "subprocess",
            SimpleNamespace(run=fail_run, TimeoutExpired=subprocess.TimeoutExpired),
        )
    else:
        assert fake is not None
        monkeypatch.setattr(
            worker, "build_burn_command", fake.build, raising=False
        )
        # 只替换 worker 自己的 subprocess 引用：入库探测（media_probe）仍走真 ffmpeg。
        monkeypatch.setattr(
            worker,
            "subprocess",
            SimpleNamespace(run=fake.run, TimeoutExpired=subprocess.TimeoutExpired),
        )
    asyncio.run(
        worker.render_cut(Job(name="mixcut.render", payload={"renderId": render_id}))
    )


def _retry(client: TestClient, cut_id: str) -> dict:
    response = client.post(
        f"{API}/mixcut/cuts/{cut_id}/retry", headers=admin_headers(client)
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    cut = next(item for item in data["cuts"] if item["id"] == cut_id)
    return cut["render"]


def test_final_render_burns_edited_cues_and_ingests(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    review_key = f"mixcut/tmp/review/{uuid.uuid4().hex}.mp4"
    _put_video(review_key)
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=[{"start": 0.0, "end": 1.0, "text": "改后字幕"}],
        review_temp_key=review_key,
    )
    final_key = _final_key(order_id, cut_id, 2)
    fake = _BurnFake()

    _run_worker(monkeypatch, final_id, fake)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["final_status"] == "succeeded"
    assert state["final_kind"] == "final"
    assert state["final_temp_key"] == ""
    assert state["final_error"] == ""
    assert state["final_error_code"] == ""
    assert state["final_library_asset_id"]
    assert state["cut_status"] == "approved"
    assert state["order_status"] == "completed"
    assert state["order_finished_at"] is not None
    assert state["review_temp_key"] == ""
    assert state["review_temp_size_bytes"] == 0
    assert blob_exists(review_key) is False
    assert blob_exists(final_key) is False

    assert fake.calls == 1
    assert fake.srt_texts == ["1\n00:00:00,000 --> 00:00:01,000\n改后字幕\n"]
    burn_args = fake.burn_args[0]
    assert any("subtitles=filename='" in arg for arg in burn_args)
    assert any("force_style=" in arg for arg in burn_args)
    assert burn_args[burn_args.index("-c:a") + 1] == "copy"
    assert burn_args[burn_args.index("-c:v") + 1] == "libx264"
    assert fake.commands[0][1:] == burn_args

    source_key = f"mixcut:{order_id}:{cut_id}:final"
    assets = _assets_for_source(source_key)
    assert len(assets) == 1
    assert assets[0]["origin"] == "mixcut"
    assert assets[0]["owner_id"] == "u_001"
    assert assets[0]["name"].endswith("-第1条")
    assert state["final_library_asset_id"] == assets[0]["id"]
    assert blob_exists(assets[0]["storage_key"]) is True


def test_final_render_skips_blank_cue_text(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    review_key = f"mixcut/tmp/review/{uuid.uuid4().hex}.mp4"
    _put_video(review_key)
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=[
            {"start": 0.0, "end": 1.0, "text": "保留"},
            {"start": 1.0, "end": 1.5, "text": "   "},
            {"start": 1.5, "end": 2.0, "text": ""},
            {"start": 2.0, "end": 2.5, "text": "第二句"},
        ],
        review_temp_key=review_key,
    )
    fake = _BurnFake()

    _run_worker(monkeypatch, final_id, fake)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["final_status"] == "succeeded"
    assert state["cut_status"] == "approved"
    expected = cues_to_srt(
        [SubtitleCue(0.0, 1.0, "保留"), SubtitleCue(2.0, 2.5, "第二句")]
    )
    assert fake.srt_texts == [expected]
    assert "00:00:01,000 --> 00:00:01,500" not in fake.srt_texts[0]
    assert "00:00:01,500 --> 00:00:02,000" not in fake.srt_texts[0]


def test_final_render_all_blank_cues_ingests_review_video_without_burn(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    review_key = f"mixcut/tmp/review/{uuid.uuid4().hex}.mp4"
    _put_video(review_key)
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=[
            {"start": 0.0, "end": 1.0, "text": ""},
            {"start": 1.0, "end": 2.0, "text": "   "},
        ],
        review_temp_key=review_key,
    )

    _run_worker(monkeypatch, final_id, expect_no_burn=True)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["final_status"] == "succeeded"
    assert state["final_error_code"] == ""
    assert state["final_library_asset_id"]
    assert state["cut_status"] == "approved"
    assert state["order_status"] == "completed"
    assert state["review_temp_key"] == ""
    assert state["review_temp_size_bytes"] == 0
    assert blob_exists(review_key) is False
    assert blob_exists(_final_key(order_id, cut_id, 2)) is False

    source_key = f"mixcut:{order_id}:{cut_id}:final"
    assets = _assets_for_source(source_key)
    assert len(assets) == 1
    assert assets[0]["origin"] == "mixcut"
    assert state["final_library_asset_id"] == assets[0]["id"]
    assert blob_exists(assets[0]["storage_key"]) is True


def test_final_render_missing_review_temp_fails_with_finalize_failed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    cues = [{"start": 0.0, "end": 1.0, "text": "保留文本"}]
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=cues, review_temp_key=""
    )

    _run_worker(monkeypatch, final_id, expect_no_burn=True)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["final_status"] == "failed"
    assert state["final_error_code"] == "FINALIZE_FAILED"
    assert state["final_error"] == "审片成片不可用，请重做这条"
    assert state["cut_status"] == "failed"
    assert state["order_status"] == "failed"
    assert state["order_error"] == "审片成片不可用，请重做这条"
    assert state["cut_cues"] == cues
    assert state["review_temp_key"] == ""
    source_key = f"mixcut:{order_id}:{cut_id}:final"
    assert _assets_for_source(source_key) == []


def test_final_render_ffmpeg_failure_keeps_review_temp_and_retry_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    review_key = f"mixcut/tmp/review/{uuid.uuid4().hex}.mp4"
    _put_video(review_key)
    cues = [{"start": 0.0, "end": 1.0, "text": "改后字幕"}]
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=cues, review_temp_key=review_key
    )
    fake_fail = _BurnFake(returncode=1, stderr="boom: subtitle burn failed")

    _run_worker(monkeypatch, final_id, fake_fail)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["final_status"] == "failed"
    assert state["final_error_code"] == "FINALIZE_FAILED"
    assert state["final_error"] == "烧录字幕失败，请重试"
    detail = state["final_error_detail"] or {}
    assert detail.get("exitCode") == 1
    assert "boom" in str(detail.get("stderrTail") or "")
    assert state["cut_status"] == "failed"
    assert state["order_status"] == "failed"
    assert state["cut_cues"] == cues
    # 审片 temp 保留，供重试/重做复用。
    assert state["review_temp_key"] == review_key
    assert blob_exists(review_key) is True
    assert blob_exists(_final_key(order_id, cut_id, 2)) is False

    retry_render = _retry(client, cut_id)
    assert retry_render["kind"] == "final"
    assert retry_render["attempt"] == 3
    assert retry_render["status"] == "queued"
    new_render_id = retry_render["id"]

    fake_ok = _BurnFake()
    _run_worker(monkeypatch, new_render_id, fake_ok)

    async def read_retry() -> dict:
        return await _latest_render(cut_id)

    retried = asyncio.run(read_retry())
    assert retried["id"] == new_render_id
    assert retried["kind"] == "final"
    assert retried["attempt"] == 3
    assert retried["status"] == "succeeded"
    assert retried["library_asset_id"]
    state = asyncio.run(_read_state(order_id, cut_id, new_render_id, review_id))
    assert state["cut_status"] == "approved"
    assert state["order_status"] == "completed"
    assert state["review_temp_key"] == ""
    assert blob_exists(review_key) is False
    assert blob_exists(_final_key(order_id, cut_id, 3)) is False
    source_key = f"mixcut:{order_id}:{cut_id}:final"
    assets = _assets_for_source(source_key)
    assert len(assets) == 1
    assert assets[0]["id"] == retried["library_asset_id"]
    assert fake_ok.calls == 1


def test_final_render_ingest_failure_is_retryable_with_stable_source_key(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    review_key = f"mixcut/tmp/review/{uuid.uuid4().hex}.mp4"
    _put_video(review_key)
    cues = [{"start": 0.0, "end": 1.0, "text": "改后字幕"}]
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=cues, review_temp_key=review_key
    )
    real_ingest = worker.ingest_cut_video
    ingest_calls: list[dict] = []

    async def flaky_ingest(*args, **kwargs):
        ingest_calls.append(dict(kwargs))
        if len(ingest_calls) == 1:
            raise MixcutIngestFailed()
        return await real_ingest(*args, **kwargs)

    monkeypatch.setattr(worker, "ingest_cut_video", flaky_ingest, raising=False)
    fake = _BurnFake()

    _run_worker(monkeypatch, final_id, fake)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["final_status"] == "failed"
    assert state["final_error_code"] == "FINALIZE_FAILED"
    assert state["final_error"] == "成片入库失败，请重试"
    assert state["cut_status"] == "failed"
    assert state["order_status"] == "failed"
    assert state["cut_cues"] == cues
    assert state["review_temp_key"] == review_key
    assert blob_exists(review_key) is True
    assert blob_exists(_final_key(order_id, cut_id, 2)) is False
    source_key = f"mixcut:{order_id}:{cut_id}:final"
    assert _assets_for_source(source_key) == []
    assert len(ingest_calls) == 1
    assert ingest_calls[0]["source_suffix"] == "final"

    retry_render = _retry(client, cut_id)
    assert retry_render["kind"] == "final"
    assert retry_render["attempt"] == 3
    new_render_id = retry_render["id"]
    fake_retry = _BurnFake()

    _run_worker(monkeypatch, new_render_id, fake_retry)

    assert len(ingest_calls) == 2
    assert ingest_calls[1]["source_suffix"] == "final"
    retried = asyncio.run(_latest_render(cut_id))
    assert retried["id"] == new_render_id
    assert retried["status"] == "succeeded"
    state = asyncio.run(_read_state(order_id, cut_id, new_render_id, review_id))
    assert state["cut_status"] == "approved"
    assert state["order_status"] == "completed"
    assert state["review_temp_key"] == ""
    assert blob_exists(review_key) is False
    assert blob_exists(_final_key(order_id, cut_id, 3)) is False
    assets = _assets_for_source(source_key)
    assert len(assets) == 1
    assert assets[0]["id"] == retried["library_asset_id"]
    assert blob_exists(assets[0]["storage_key"]) is True


def test_final_render_discarded_when_cancelled_mid_render(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    review_key = f"mixcut/tmp/review/{uuid.uuid4().hex}.mp4"
    _put_video(review_key)
    cues = [{"start": 0.0, "end": 1.0, "text": "改后字幕"}]
    order_id, cut_id, final_id, review_id = _insert_final_setup(
        cues=cues, review_temp_key=review_key
    )
    final_key = _final_key(order_id, cut_id, 2)

    async def cancel_during_render() -> None:
        async with get_session_factory()() as session:
            order = await session.get(MixcutOrder, order_id)
            cut = await session.get(MixcutCut, cut_id)
            render = await session.get(MixcutRender, final_id)
            review = await session.scalar(
                select(MixcutRender)
                .where(
                    MixcutRender.cut_id == cut_id,
                    MixcutRender.kind == "review",
                )
                .order_by(MixcutRender.attempt.desc())
                .limit(1)
            )
            assert order is not None and cut is not None
            assert render is not None and review is not None
            storage = get_storage()
            for row in (review, render):
                if row.temp_key:
                    await storage.delete(row.temp_key)
                    row.temp_key = ""
                    row.temp_size_bytes = 0
            render.status = "discarded"
            cut.status = "discarded"
            order.status = "discarded"
            await session.commit()

    def on_run(command) -> None:
        asyncio.run(cancel_during_render())

    fake = _BurnFake(on_run=on_run)

    _run_worker(monkeypatch, final_id, fake)

    state = asyncio.run(_read_state(order_id, cut_id, final_id, review_id))
    assert state["order_status"] == "discarded"
    assert state["cut_status"] == "discarded"
    assert state["final_status"] == "discarded"
    assert state["final_library_asset_id"] == ""
    assert state["cut_cues"] == cues
    assert state["review_temp_key"] == ""
    assert state["final_temp_key"] == ""
    assert blob_exists(review_key) is False
    assert blob_exists(final_key) is False
    source_key = f"mixcut:{order_id}:{cut_id}:final"
    assert _assets_for_source(source_key) == []
