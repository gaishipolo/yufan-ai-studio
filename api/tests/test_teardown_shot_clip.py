"""逐镜头片段下载：单镜头裁剪、连续多镜头合并、参数校验与真实 ffmpeg 裁剪。"""

from __future__ import annotations

import asyncio
import subprocess
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import imageio_ffmpeg
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient

from db.session import get_session_factory
from infra import get_storage
from modules.teardown import service as service_mod
from modules.teardown.clips import ClipError, cut_clip
from modules.teardown.models import TeardownItem, TeardownReport


def _new_id() -> str:
    return uuid.uuid4().hex


def _shots() -> list[dict[str, Any]]:
    return [
        {"index": 1, "start_sec": 0.0, "end_sec": 2.5},
        {"index": 2, "start_sec": 2.5, "end_sec": 5.0},
        {"index": 3, "start_sec": 5.0, "end_sec": 8.0},
    ]


def _add_item(item_id: str, *, storage_key: str = "", duration_sec: float = 10.0) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="clip-test",
                    duration_sec=duration_sec,
                    storage_key=storage_key or f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                )
            )
            await session.commit()

    asyncio.run(run())


def _add_report(
    report_id: str,
    item_id: str,
    *,
    status: str = "succeeded",
    shots: list[dict[str, Any]] | None = None,
) -> None:
    result = {"shots": shots if shots is not None else _shots()} if status == "succeeded" else None

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="测试模板",
                    template_snapshot={},
                    status=status,
                    stage="done" if status == "succeeded" else "preflight",
                    result=result,
                    warnings=[],
                )
            )
            await session.commit()

    asyncio.run(run())


def _put_source(item_id: str) -> None:
    asyncio.run(
        get_storage().put(f"teardown/uploads/{item_id}.mp4", b"source-video-bytes", "video/mp4")
    )


def _fake_cut(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake(
        source: Path,
        destination: Path,
        *,
        start_sec: float,
        end_sec: float,
        timeout: float = 180.0,
    ) -> None:
        calls.append(
            {
                "source": source,
                "source_bytes": source.read_bytes(),
                "destination": destination,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "timeout": timeout,
            }
        )
        destination.write_bytes(b"fake-clip-bytes")

    monkeypatch.setattr(service_mod, "cut_clip", fake)
    return calls


def test_single_shot_clip_downloads_mp4(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id)
    _put_source(item_id)
    _add_report(report_id, item_id)
    calls = _fake_cut(monkeypatch)

    resp = client.get(
        api + f"/teardown/creative/items/{item_id}/shot-clips",
        params={"reportId": report_id, "shots": "2"},
        headers=admin_headers(client),
    )
    assert resp.status_code == 200, resp.text
    assert resp.content == b"fake-clip-bytes"
    assert resp.headers["content-type"].startswith("video/mp4")
    disposition = unquote(resp.headers["content-disposition"])
    assert "镜头2.mp4" in disposition
    assert len(calls) == 1
    assert calls[0]["source_bytes"] == b"source-video-bytes"
    assert calls[0]["start_sec"] == 2.5 and calls[0]["end_sec"] == 5.0
    # 响应发送后的后台清理：临时片段与临时目录都不残留
    assert not calls[0]["destination"].exists()
    assert not calls[0]["destination"].parent.exists()


def test_consecutive_shots_merge_into_one_clip(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id)
    _put_source(item_id)
    _add_report(report_id, item_id)
    calls = _fake_cut(monkeypatch)

    # 顺序打乱 + 重复编号也按集合归并，合并范围 = 首镜头起点到末镜头终点
    resp = client.get(
        api + f"/teardown/creative/items/{item_id}/shot-clips",
        params={"reportId": report_id, "shots": "3,1,2,1"},
        headers=admin_headers(client),
    )
    assert resp.status_code == 200, resp.text
    assert unquote(resp.headers["content-disposition"]).endswith("镜头1-3.mp4")
    assert len(calls) == 1
    assert calls[0]["start_sec"] == 0.0 and calls[0]["end_sec"] == 8.0


def test_non_consecutive_shots_rejected(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id)
    _put_source(item_id)
    _add_report(report_id, item_id)
    calls = _fake_cut(monkeypatch)

    resp = client.get(
        api + f"/teardown/creative/items/{item_id}/shot-clips",
        params={"reportId": report_id, "shots": "1,3"},
        headers=admin_headers(client),
    )
    assert resp.status_code == 400
    assert "只能合并连续的镜头" in resp.text
    assert calls == []


def test_clip_query_and_report_validation(client: TestClient, api: str) -> None:
    item_id, report_id = _new_id(), _new_id()
    other_item, other_report = _new_id(), _new_id()
    _add_item(item_id)
    _put_source(item_id)
    _add_report(report_id, item_id)
    _add_item(other_item)
    _add_report(other_report, other_item)
    headers = admin_headers(client)
    url = api + f"/teardown/creative/items/{item_id}/shot-clips"

    bad_shot = client.get(url, params={"reportId": report_id, "shots": "abc"}, headers=headers)
    assert bad_shot.status_code == 400
    zero_shot = client.get(url, params={"reportId": report_id, "shots": "0"}, headers=headers)
    assert zero_shot.status_code == 400
    missing_shot = client.get(url, params={"reportId": report_id, "shots": "9"}, headers=headers)
    assert missing_shot.status_code == 400 and "镜头 9 不存在" in missing_shot.text
    wrong_report = client.get(
        url, params={"reportId": other_report, "shots": "1"}, headers=headers
    )
    assert wrong_report.status_code == 404
    unknown_report = client.get(
        url, params={"reportId": "missing-report", "shots": "1"}, headers=headers
    )
    assert unknown_report.status_code == 404


def test_unfinished_report_and_latest_report_fallback(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id, queued_report, ok_report = _new_id(), _new_id(), _new_id()
    _add_item(item_id)
    _put_source(item_id)
    _add_report(queued_report, item_id, status="running")
    headers = admin_headers(client)
    url = api + f"/teardown/creative/items/{item_id}/shot-clips"

    not_ready = client.get(
        url, params={"reportId": queued_report, "shots": "1"}, headers=headers
    )
    assert not_ready.status_code == 400
    assert "尚未完成" in not_ready.text
    no_report = client.get(url, params={"shots": "1"}, headers=headers)
    assert no_report.status_code == 400 and "还没有已完成" in no_report.text

    _add_report(ok_report, item_id, shots=[{"index": 1, "start_sec": 1.0, "end_sec": 2.0}])
    calls = _fake_cut(monkeypatch)
    ok = client.get(url, params={"shots": "1"}, headers=headers)
    assert ok.status_code == 200, ok.text
    assert calls[0]["start_sec"] == 1.0 and calls[0]["end_sec"] == 2.0


def test_clip_without_source_is_rejected(client: TestClient, api: str) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id, storage_key="", duration_sec=10.0)

    async def clear_key() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_id)
            assert row is not None
            row.storage_key = ""
            await session.commit()

    asyncio.run(clear_key())
    _add_report(report_id, item_id)
    resp = client.get(
        api + f"/teardown/creative/items/{item_id}/shot-clips",
        params={"reportId": report_id, "shots": "1"},
        headers=admin_headers(client),
    )
    assert resp.status_code == 400
    assert "没有可用的原片" in resp.text


def test_clip_ffmpeg_failure_returns_503(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id, report_id = _new_id(), _new_id()
    _add_item(item_id)
    _put_source(item_id)
    _add_report(report_id, item_id)

    def boom(*args: Any, **kwargs: Any) -> None:
        raise ClipError("裁剪镜头失败：bad input")

    monkeypatch.setattr(service_mod, "cut_clip", boom)
    resp = client.get(
        api + f"/teardown/creative/items/{item_id}/shot-clips",
        params={"reportId": report_id, "shots": "1"},
        headers=admin_headers(client),
    )
    assert resp.status_code == 503
    assert "裁剪镜头失败" in resp.text


def test_cut_clip_real_ffmpeg_trims_source(tmp_path: Path) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    source = tmp_path / "source.mp4"
    generated = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x64:rate=10:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert generated.returncode == 0, generated.stderr
    output = tmp_path / "clip.mp4"
    cut_clip(source, output, start_sec=0.4, end_sec=1.4, timeout=60)
    assert output.is_file() and output.stat().st_size > 0
    decoded = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output), "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert decoded.returncode == 0, decoded.stderr
    assert not list(tmp_path.glob("*.tmp.mp4"))
    with pytest.raises(ClipError):
        cut_clip(source, tmp_path / "bad.mp4", start_sec=1.0, end_sec=1.0)
