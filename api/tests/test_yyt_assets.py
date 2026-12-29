"""柚柚兔成片素材缓存：首次拉取落对象存储、命中缓存不重复下载、源路径变化重拉与路由取件。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.exceptions import NotFound
from db.base import utcnow
from db.session import get_session_factory
from modules.teardown.models import TeardownItem, TeardownReport
from modules.yyt import assets, models
from modules.yyt import service as yyt_service

VIDEO_ID = "9000000000000000001"
VIDEO_PATH = "public/2026/12/12/a.mp4"
COVER_PATH = "public/2026/12/12/a.jpg"
VIDEO_BYTES = b"0123456789abcdef"
COVER_BYTES = b"\xff\xd8\xff\xe0fake-jpeg"


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.puts: list[tuple[str, str]] = []

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        self.objects[key] = (data, content_type)
        self.puts.append((key, content_type))
        return "mem://" + key

    async def get(self, key: str) -> bytes:
        return self.objects[key][0]

    async def exists(self, key: str) -> bool:
        return key in self.objects

    async def size(self, key: str) -> int | None:
        return len(self.objects[key][0]) if key in self.objects else None

    def local_path(self, key: str) -> None:
        del key
        return None

    def iter_chunks(self, key: str, *, chunk_size: int = 1024 * 1024) -> AsyncIterator[bytes]:
        del chunk_size

        async def gen() -> AsyncIterator[bytes]:
            yield self.objects[key][0]

        return gen()

    def iter_range(
        self, key: str, *, start: int = 0, end: int | None = None, chunk_size: int = 1024 * 1024
    ) -> AsyncIterator[bytes]:
        del chunk_size

        async def gen() -> AsyncIterator[bytes]:
            data = self.objects[key][0]
            yield data[start:] if end is None else data[start : end + 1]

        return gen()


class FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def aread(self) -> bytes:
        return self._data

    async def aclose(self) -> None:
        return None


class FakeClient:
    async def aclose(self) -> None:
        return None


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(TeardownReport))
            await session.execute(delete(TeardownItem))
            await session.execute(delete(models.YytVideoAsset))
            await session.execute(delete(models.YytVideoDaily))
            await session.execute(delete(models.YytVideoDim))
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _clean_assets(client: TestClient) -> Iterator[None]:
    del client
    _wipe()
    yield
    _wipe()


def _seed_dim(video_path: str = VIDEO_PATH, cover_path: str = COVER_PATH) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                models.YytVideoDim(
                    video_id=VIDEO_ID,
                    file_name="A视频",
                    video_path=video_path,
                    cover_path=cover_path,
                    first_seen_date="2026-12-20",
                    last_seen_date="2026-12-20",
                )
            )
            await session.commit()

    asyncio.run(run())


def _patch_upstream(
    monkeypatch: pytest.MonkeyPatch, storage: FakeStorage
) -> dict[str, int]:
    calls = {"video": 0, "cover": 0}

    async def fake_open(
        path: str, range_header: str | None = None
    ) -> tuple[FakeClient, FakeResponse]:
        del range_header
        assert path == VIDEO_PATH or path.startswith("public/")
        calls["video"] += 1
        return FakeClient(), FakeResponse(VIDEO_BYTES)

    async def fake_cover(path: str) -> tuple[bytes, str]:
        assert path == COVER_PATH or path.startswith("public/")
        calls["cover"] += 1
        return COVER_BYTES, "image/jpeg"

    monkeypatch.setattr(yyt_service, "open_material_video", fake_open)
    monkeypatch.setattr(yyt_service, "fetch_material_cover", fake_cover)
    monkeypatch.setattr(assets, "get_storage", lambda: storage)
    return calls


def test_first_fetch_caches_video_and_cover_then_reuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_dim()
    storage = FakeStorage()
    calls = _patch_upstream(monkeypatch, storage)

    async def run() -> tuple[assets.CachedAsset, assets.CachedAsset, assets.CachedAsset]:
        async with get_session_factory()() as session:
            first_video = await assets.ensure_video_asset(session, VIDEO_ID)
            first_cover = await assets.ensure_cover_asset(session, VIDEO_ID)
            again_video = await assets.ensure_video_asset(session, VIDEO_ID)
            return first_video, first_cover, again_video

    video, cover, again = asyncio.run(run())
    assert video.key == again.key and again.size == len(VIDEO_BYTES)
    assert video.mime == "video/mp4" and cover.mime == "image/jpeg"
    assert calls == {"video": 1, "cover": 1}
    assert storage.objects[video.key] == (VIDEO_BYTES, "video/mp4")
    assert storage.objects[cover.key] == (COVER_BYTES, "image/jpeg")
    assert video.key.startswith("yyt/analytics/video/" + VIDEO_ID + "-")

    async def read_asset() -> tuple[str, int, str, int]:
        async with get_session_factory()() as session:
            row = await session.get(models.YytVideoAsset, VIDEO_ID)
            assert row is not None
            return row.video_source_path, row.video_size, row.cover_source_path, row.cover_size

    assert asyncio.run(read_asset()) == (VIDEO_PATH, len(VIDEO_BYTES), COVER_PATH, len(COVER_BYTES))


def test_asset_refetches_when_source_path_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_dim()
    storage = FakeStorage()
    calls = _patch_upstream(monkeypatch, storage)

    async def run() -> tuple[assets.CachedAsset, assets.CachedAsset]:
        async with get_session_factory()() as session:
            first = await assets.ensure_video_asset(session, VIDEO_ID)
            dim = await session.get(models.YytVideoDim, VIDEO_ID)
            assert dim is not None
            dim.video_path = "public/2026/12/13/b.mp4"
            await session.commit()
            second = await assets.ensure_video_asset(session, VIDEO_ID)
            return first, second

    first, second = asyncio.run(run())
    assert calls["video"] == 2
    assert first.key != second.key
    assert len(storage.objects) == 2


def test_missing_video_raises_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = FakeStorage()
    _patch_upstream(monkeypatch, storage)

    async def run() -> None:
        async with get_session_factory()() as session:
            await assets.ensure_video_asset(session, "no-such-video")

    with pytest.raises(NotFound):
        asyncio.run(run())


def test_media_routes_serve_cached_bytes_and_range(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_dim()
    storage = FakeStorage()
    calls = _patch_upstream(monkeypatch, storage)

    first = client.get(api + "/yyt/analytics/videos/" + VIDEO_ID + "/video")
    assert first.status_code == 200, first.text
    assert first.content == VIDEO_BYTES
    assert first.headers["accept-ranges"] == "bytes"

    ranged = client.get(
        api + "/yyt/analytics/videos/" + VIDEO_ID + "/video",
        headers={"Range": "bytes=4-7"},
    )
    assert ranged.status_code == 206
    assert ranged.content == VIDEO_BYTES[4:8]
    assert ranged.headers["content-range"] == f"bytes 4-7/{len(VIDEO_BYTES)}"

    bad = client.get(
        api + "/yyt/analytics/videos/" + VIDEO_ID + "/video",
        headers={"Range": "bytes=999-1000"},
    )
    assert bad.status_code == 416

    cover = client.get(api + "/yyt/analytics/videos/" + VIDEO_ID + "/cover")
    assert cover.status_code == 200
    assert cover.content == COVER_BYTES
    assert cover.headers["content-type"].startswith("image/jpeg")

    # 多次请求只下载一次上游
    assert calls == {"video": 1, "cover": 1}

    missing = client.get(api + "/yyt/analytics/videos/not-exist/video")
    assert missing.status_code == 404


def test_detail_exposes_cached_flags_and_invalidates_on_path_change(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_dim()
    storage = FakeStorage()
    _patch_upstream(monkeypatch, storage)

    async def seed_daily() -> None:
        async with get_session_factory()() as session:
            session.add(
                models.YytVideoDaily(
                    stat_date="2026-12-20",
                    video_id=VIDEO_ID,
                    video_name="A视频",
                    video_path=VIDEO_PATH,
                    cover_path=COVER_PATH,
                    fetched_at=utcnow(),
                )
            )
            await session.commit()

    asyncio.run(seed_daily())
    params = {
        "startDate": "2026-12-20",
        "endDate": "2026-12-20",
        "rowDim": "video",
        "rowValue": VIDEO_ID,
    }

    def read_item() -> dict[str, object]:
        resp = client.get(api + "/yyt/analytics/detail", params=params)
        assert resp.status_code == 200, resp.text
        items = resp.json()["data"]["items"]
        assert len(items) == 1
        return dict(items[0])

    before = read_item()
    assert before["videoCached"] is False and before["coverCached"] is False

    assert client.get(api + "/yyt/analytics/videos/" + VIDEO_ID + "/video").status_code == 200
    assert client.get(api + "/yyt/analytics/videos/" + VIDEO_ID + "/cover").status_code == 200
    after = read_item()
    assert after["videoCached"] is True and after["coverCached"] is True

    # 源路径变化（成片换文件）后缓存标记失效，需要重新拉取
    async def change_source() -> None:
        async with get_session_factory()() as session:
            dim = await session.get(models.YytVideoDim, VIDEO_ID)
            row = await session.get(models.YytVideoDaily, ("2026-12-20", VIDEO_ID))
            assert dim is not None and row is not None
            dim.video_path = "public/2026/12/13/b.mp4"
            row.video_path = "public/2026/12/13/b.mp4"
            await session.commit()

    asyncio.run(change_source())
    changed = read_item()
    assert changed["videoCached"] is False and changed["coverCached"] is True


def test_detail_links_latest_succeeded_teardown_report(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_dim()
    storage = FakeStorage()
    _patch_upstream(monkeypatch, storage)

    async def seed() -> tuple[str, str]:
        async with get_session_factory()() as session:
            session.add(
                models.YytVideoDaily(
                    stat_date="2026-12-20",
                    video_id=VIDEO_ID,
                    video_name="A视频",
                    video_path=VIDEO_PATH,
                    cover_path=COVER_PATH,
                    fetched_at=utcnow(),
                )
            )
            item = TeardownItem(
                title="A视频拆解",
                yyt_video_id=VIDEO_ID,
                origin="youyou",
                match_status="manual",
            )
            session.add(item)
            await session.flush()
            ok_report = TeardownReport(
                item_id=item.id, template_id="tpl-1", template_snapshot={}, status="succeeded"
            )
            session.add(ok_report)
            await session.flush()
            failed_report = TeardownReport(
                item_id=item.id,
                template_id="tpl-1",
                template_snapshot={},
                status="failed",
                created_at=utcnow(),
            )
            session.add(failed_report)
            await session.commit()
            return item.id, ok_report.id

    item_id, report_id = asyncio.run(seed())
    resp = client.get(
        api + "/yyt/analytics/detail",
        params={
            "startDate": "2026-12-20",
            "endDate": "2026-12-20",
            "rowDim": "video",
            "rowValue": VIDEO_ID,
        },
    )
    assert resp.status_code == 200, resp.text
    row = resp.json()["data"]["items"][0]
    assert row["teardownItemId"] == item_id
    assert row["teardownReportId"] == report_id
    assert row["teardownReportStatus"] == "succeeded"


def test_video_reuses_teardown_storage_and_detail_marks_cached(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_dim()
    storage = FakeStorage()
    calls = _patch_upstream(monkeypatch, storage)
    storage.objects["teardown/items/it-1/orig.mp4"] = (b"TEARDOWN-ORIG", "video/mp4")

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                models.YytVideoDaily(
                    stat_date="2026-12-20",
                    video_id=VIDEO_ID,
                    video_name="A视频",
                    video_path=VIDEO_PATH,
                    cover_path=COVER_PATH,
                    fetched_at=utcnow(),
                )
            )
            session.add(
                TeardownItem(
                    id="it-teardown-1",
                    title="A视频拆解",
                    yyt_video_id=VIDEO_ID,
                    storage_key="teardown/items/it-1/orig.mp4",
                    playback_key="teardown/items/it-1/playback.mp4",
                    import_status="ready",
                )
            )
            await session.commit()

    asyncio.run(seed())
    resp = client.get(
        api + "/yyt/analytics/detail",
        params={
            "startDate": "2026-12-20",
            "endDate": "2026-12-20",
            "rowDim": "video",
            "rowValue": VIDEO_ID,
        },
    )
    assert resp.status_code == 200, resp.text
    row = resp.json()["data"]["items"][0]
    # 拆解库已有视频也算已缓存（打开侧栏直接显示封面）
    assert row["videoCached"] is True
    assert row["teardownItemId"] == "it-teardown-1"

    async def cache() -> assets.CachedAsset:
        async with get_session_factory()() as session:
            return await assets.ensure_video_asset(session, VIDEO_ID)

    first = asyncio.run(cache())
    # playback_key 对象不存在时退回 storage_key；直接复用拆解库对象，不复制到本系统缓存
    assert first.key == "teardown/items/it-1/orig.mp4"
    assert first.size == len(b"TEARDOWN-ORIG")
    assert storage.objects[first.key][0] == b"TEARDOWN-ORIG"
    assert calls["video"] == 0
    assert storage.puts == []
    again = asyncio.run(cache())
    assert again.key == first.key
    assert storage.puts == []
    assert calls["video"] == 0

    async def asset_row() -> models.YytVideoAsset | None:
        async with get_session_factory()() as session:
            return await session.get(models.YytVideoAsset, VIDEO_ID)

    assert asyncio.run(asset_row()) is None


def test_video_prefers_teardown_playback_key_without_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_dim()
    storage = FakeStorage()
    calls = _patch_upstream(monkeypatch, storage)
    storage.objects["teardown/items/it-2/playback.mp4"] = (b"PLAYBACK", "video/mp4")
    storage.objects["teardown/items/it-2/orig.mp4"] = (b"ORIGINAL", "video/mp4")

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id="it-2",
                    title="A视频拆解",
                    yyt_video_id=VIDEO_ID,
                    storage_key="teardown/items/it-2/orig.mp4",
                    playback_key="teardown/items/it-2/playback.mp4",
                    import_status="ready",
                )
            )
            await session.commit()

    asyncio.run(seed())

    async def cache() -> assets.CachedAsset:
        async with get_session_factory()() as session:
            return await assets.ensure_video_asset(session, VIDEO_ID)

    asset = asyncio.run(cache())
    assert asset.key == "teardown/items/it-2/playback.mp4"
    assert asset.size == len(b"PLAYBACK")
    assert storage.puts == []
    assert calls["video"] == 0


def test_cover_reuses_teardown_cover_without_copy(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_dim()
    storage = FakeStorage()
    calls = _patch_upstream(monkeypatch, storage)
    storage.objects["teardown/covers/it-cover-1.jpg"] = (b"TDCOVER", "image/jpeg")

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id="it-cover-1",
                    title="A视频拆解",
                    yyt_video_id=VIDEO_ID,
                    storage_key="teardown/items/it-cover-1/orig.mp4",
                    import_status="ready",
                )
            )
            await session.commit()

    asyncio.run(seed())
    resp = client.get(api + "/yyt/analytics/videos/" + VIDEO_ID + "/cover")
    assert resp.status_code == 200, resp.text
    assert resp.content == b"TDCOVER"
    assert resp.headers["content-type"].startswith("image/jpeg")
    assert calls["cover"] == 0
    assert storage.puts == []

    async def asset_row() -> models.YytVideoAsset | None:
        async with get_session_factory()() as session:
            return await session.get(models.YytVideoAsset, VIDEO_ID)

    assert asyncio.run(asset_row()) is None
