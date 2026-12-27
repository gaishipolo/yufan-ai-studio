"""柚柚兔素材明细 → 批量拆解：建条目、同步投放快照、去重口径与下载 worker。"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown import yyt_batch
from modules.teardown.models import TeardownItem, TeardownMetricSnapshot, TeardownReport
from modules.teardown.service import TeardownService

VID_PREFIX = "71000000000000000"


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            item_ids = select(TeardownItem.id).where(TeardownItem.title.like("yyt-batch-%"))
            await session.execute(
                delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
            )
            await session.execute(
                delete(TeardownMetricSnapshot).where(
                    TeardownMetricSnapshot.video_id.like(VID_PREFIX + "%")
                )
            )
            await session.execute(
                delete(TeardownItem).where(TeardownItem.title.like("yyt-batch-%"))
            )
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _clean_yyt_batch():
    _wipe()
    yield
    _wipe()


class _FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[Any] = []

    async def enqueue(self, job: Any, delay: float = 0.0) -> str:
        self.jobs.append(job)
        return "job-id"


def _row(video_id: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "videoId": video_id,
        "fileName": f"yyt-batch-素材{video_id[-2:]}",
        "coverPath": "",
        "videoPath": f"public/2026/12/27/{video_id}.mp4",
        "linkUrl": f"https://demo.douyoyo.com/videoDetails?key={video_id}",
        "category": "成片 / 官方号",
        "tags": ["新品"],
        "teamName": "内容团队",
        "groupName": "官方号",
        "authorName": "谢燕霞",
        "materialIds": ["7718441395066372147"],
        "statCost": 120.5,
        "payOrderAmount": 800.0,
        "payOrderCount": 5,
        "roi": 6.64,
        "showCount": 1000,
        "clickCount": 50,
        "clickRate": 5.0,
        "convertCount": 5,
        "convertRate": 0.5,
        "convertCost": 24.1,
        "payOrderCost": 24.1,
        "totalPlay": 666,
        "playOverRate": 33.3,
        "likeCount": 7,
        "commentCount": 2,
        "launchStatus": 1,
        "launchStatusText": "投放中",
        "auditReason": "",
        "createTime": "2026-12-20 10:00:00",
    }
    base.update(over)
    return base


def _body(rows: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "items": rows,
        "startDate": "2026-12-20",
        "endDate": "2026-12-26",
        "authorType": 1,
        "authorId": "67",
        "authorName": "内容团队",
    }
    body.update(over)
    return body


def _seed_item(
    *,
    video_id: str,
    title: str,
    ready: bool,
    report_status: str = "",
) -> str:
    item_id = uuid.uuid4().hex

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title=title,
                    origin="youyou",
                    yyt_video_id=video_id,
                    match_status="manual",
                    ownership_kind="self",
                    storage_key=f"teardown/uploads/{item_id}.mp4" if ready else "",
                    import_status="ready" if ready else "failed",
                    source_meta={"videoId": video_id, "yytVideoPath": f"public/x/{video_id}.mp4"},
                )
            )
            if report_status:
                session.add(
                    TeardownReport(
                        id=uuid.uuid4().hex,
                        item_id=item_id,
                        template_id="tpl-test",
                        template_snapshot={},
                        status=report_status,
                    )
                )
            await session.commit()

    asyncio.run(run())
    return item_id


def test_yyt_batch_creates_item_snapshot_and_enqueues_download(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = _FakeQueue()
    monkeypatch.setattr(yyt_batch, "get_queue", lambda: queue)
    vid = VID_PREFIX + "01"
    resp = client.post(api + "/teardown/creative/yyt-batch", json=_body([_row(vid)]))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["created"] == 1
    assert data["failed"] == 0 and data["skipped"] == 0 and data["retried"] == 0
    out = data["items"][0]
    assert out["videoId"] == vid and out["status"] == "created" and out["itemId"]

    async def load() -> tuple[TeardownItem | None, list[TeardownMetricSnapshot]]:
        async with get_session_factory()() as session:
            item = await session.get(TeardownItem, out["itemId"])
            snaps = list(
                await session.scalars(
                    select(TeardownMetricSnapshot).where(
                        TeardownMetricSnapshot.video_id == vid
                    )
                )
            )
            return item, snaps

    item, snaps = asyncio.run(load())
    assert item is not None
    assert item.yyt_video_id == vid and item.match_status == "manual"
    assert item.ownership_kind == "self"
    assert item.origin == "youyou" and item.source_label == "柚柚兔素材"
    assert item.import_status == "pending"
    assert item.period == "2026-12-20 ~ 2026-12-26"
    meta = item.source_meta or {}
    assert meta["videoId"] == vid
    assert str(meta["yytVideoPath"]).endswith(vid + ".mp4")
    assert len(snaps) == 1
    snap = snaps[0]
    assert snap.source == "yyt" and snap.author_type == 1 and snap.author_id == "67"
    assert snap.period_start == "2026-12-20" and snap.period_end == "2026-12-26"
    assert snap.metrics["cost"] == 120.5 and snap.metrics["roi"] == 6.64
    assert snap.metrics["orders"] == 5 and snap.metrics["play"] == 666
    assert snap.fields["videoId"] == vid
    assert [job.name for job in queue.jobs] == [yyt_batch.JOB_YYT_DOWNLOAD]
    payload = queue.jobs[0].payload
    assert payload["itemId"] == out["itemId"]
    assert payload["videoPath"] == f"public/2026/12/27/{vid}.mp4"
    assert payload["actorId"]


def test_yyt_batch_dedupes_skips_succeeded_and_retries_failed(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = _FakeQueue()
    monkeypatch.setattr(yyt_batch, "get_queue", lambda: queue)
    vid_done = VID_PREFIX + "11"
    vid_failed = VID_PREFIX + "12"
    vid_pending = VID_PREFIX + "13"
    done_id = _seed_item(
        video_id=vid_done, title="yyt-batch-已拆解", ready=True, report_status="succeeded"
    )
    failed_id = _seed_item(
        video_id=vid_failed, title="yyt-batch-待重跑", ready=True, report_status="failed"
    )
    pending_id = _seed_item(
        video_id=vid_pending, title="yyt-batch-待下载", ready=False
    )
    resp = client.post(
        api + "/teardown/creative/yyt-batch",
        json=_body([_row(vid_done), _row(vid_failed), _row(vid_pending)]),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["created"] == 0
    assert data["skipped"] == 1 and data["retried"] == 2 and data["failed"] == 0
    by_vid = {item["videoId"]: item for item in data["items"]}
    assert by_vid[vid_done]["status"] == "skipped" and by_vid[vid_done]["itemId"] == done_id
    assert by_vid[vid_failed]["status"] == "retried"
    assert by_vid[vid_failed]["itemId"] == failed_id
    assert by_vid[vid_pending]["status"] == "retried"
    assert by_vid[vid_pending]["itemId"] == pending_id

    async def check() -> tuple[list[str], TeardownItem | None]:
        async with get_session_factory()() as session:
            statuses = list(
                await session.scalars(
                    select(TeardownReport.status).where(TeardownReport.item_id == failed_id)
                )
            )
            pending = await session.get(TeardownItem, pending_id)
            return statuses, pending

    statuses, pending = asyncio.run(check())
    assert "queued" in statuses, "只有失败报告的条目应重新发起一条拆解"
    assert pending is not None and pending.import_status == "pending"
    assert pending.import_error == ""
    assert [job.payload["itemId"] for job in queue.jobs] == [pending_id]
    # 跳过的已拆解条目没有重复入队；投放快照仍然刷新
    assert queue.jobs[0].payload["videoPath"] == f"public/2026/12/27/{vid_pending}.mp4"

    async def snapshot_videos() -> list[str]:
        async with get_session_factory()() as session:
            return list(
                await session.scalars(
                    select(TeardownMetricSnapshot.video_id).where(
                        TeardownMetricSnapshot.video_id.in_(
                            [vid_done, vid_failed, vid_pending]
                        )
                    )
                )
            )

    assert sorted(asyncio.run(snapshot_videos())) == sorted(
        [vid_done, vid_failed, vid_pending]
    )


def test_yyt_batch_marks_missing_video_path_as_failed(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(yyt_batch, "get_queue", lambda: _FakeQueue())
    vid = VID_PREFIX + "21"
    resp = client.post(
        api + "/teardown/creative/yyt-batch",
        json=_body([_row(vid, videoPath="")]),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["failed"] == 1 and data["created"] == 0
    assert "缺少视频地址" in data["items"][0]["message"]


async def test_process_yyt_download_streams_and_backfills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class FakeSource:
        async def iter_material_video(self, path: str):
            seen["path"] = path
            yield b"abc"
            yield b"def"

    async def fake_backfill(
        self: TeardownService,
        actor: Any,
        item_id: str,
        *,
        local_path: Any,
        file_name: str,
        title: str,
        content_type: str,
        analyze_template_id: str = "",
    ) -> None:
        seen["bytes"] = await asyncio.to_thread(Path(local_path).read_bytes)
        seen["file_name"] = file_name
        seen["actor_id"] = actor.id
        seen["template_id"] = analyze_template_id
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_id)
            assert row is not None
            row.import_status = "ready"
            row.storage_key = f"teardown/uploads/{item_id}.mp4"
            row.duration_sec = 6.0
            await session.commit()

    monkeypatch.setattr(yyt_batch, "get_yyt_materials_source", lambda: FakeSource())
    monkeypatch.setattr(TeardownService, "backfill_item_source", fake_backfill)
    item_id = uuid.uuid4().hex
    video_id = VID_PREFIX + "31"

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="yyt-batch-下载",
                    origin="youyou",
                    yyt_video_id=video_id,
                    import_status="pending",
                    file_name="yyt-batch-下载.mp4",
                )
            )
            await session.commit()

    await seed()
    async with get_session_factory()() as session:
        await yyt_batch.process_yyt_download(
            session,
            {
                "itemId": item_id,
                "videoPath": f"public/2026/12/27/{video_id}.mp4",
                "actorId": "tester",
                "templateId": "tpl-1",
            },
        )
    assert seen["path"] == f"public/2026/12/27/{video_id}.mp4"
    assert seen["bytes"] == b"abcdef"
    assert seen["file_name"] == "yyt-batch-下载.mp4"
    assert seen["actor_id"] == "tester" and seen["template_id"] == "tpl-1"
    async with get_session_factory()() as session:
        row = await session.get(TeardownItem, item_id)
    assert row is not None
    assert row.import_status == "ready"
    meta = row.source_meta or {}
    assert meta.get("mediaMethod") == "yyt素材下载" and meta.get("durationSec") == 6.0


async def test_process_yyt_download_marks_failed_when_stream_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenSource:
        async def iter_material_video(self, path: str):
            raise RuntimeError("upstream 502")
            yield b""  # pragma: no cover - 让函数成为异步生成器

    monkeypatch.setattr(yyt_batch, "get_yyt_materials_source", lambda: BrokenSource())
    item_id = uuid.uuid4().hex

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="yyt-batch-下载失败",
                    origin="youyou",
                    yyt_video_id=VID_PREFIX + "41",
                    import_status="pending",
                )
            )
            await session.commit()

    await seed()
    async with get_session_factory()() as session:
        await yyt_batch.process_yyt_download(
            session,
            {"itemId": item_id, "videoPath": "public/x/a.mp4", "actorId": "tester"},
        )
    async with get_session_factory()() as session:
        row = await session.get(TeardownItem, item_id)
    assert row is not None
    assert row.import_status == "failed"
    assert "原片下载失败" in row.import_error and "upstream 502" in row.import_error
