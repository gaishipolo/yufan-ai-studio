"""抖音链接自动下载补片：分享页解析、流式下载、worker 入库与失败重试。"""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from db.session import get_session_factory
from infra.queue.base import Job
from modules.teardown import link_download as ld
from modules.teardown.link_download import (
    LINK_DOWNLOAD_JOB_NAME,
    DouyinVideo,
    LinkDownloadError,
    download_douyin_video,
    extract_aweme_id,
    parse_share_page,
    process_link_download,
)

AWEME_ID = "7696533368107781395"
PLAYWM_URL = "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200abc&ratio=720p&line=0"
PLAY_URL = "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200abc&ratio=720p&line=0"
COVER_URL = "https://p3-sign.douyinpic.com/tos-cn-i-dy/cover.jpeg"


def _share_html(*, play_urls: list[str] | None = None) -> str:
    router = {
        "loaderData": {
            "video_layout": {"page": "ignored"},
            "video_(id)/page": {
                "videoInfoRes": {
                    "item_list": [
                        {
                            "aweme_id": AWEME_ID,
                            "desc": "  这款洗衣液\n留香持久  ",
                            "author": {"nickname": "公仔牌衣物清洁旗舰店"},
                            "video": {
                                "duration": 28667,
                                "width": 1080,
                                "height": 1920,
                                "play_addr": {"url_list": play_urls or [PLAYWM_URL]},
                                "bit_rate": [],
                                "cover": {"url_list": [COVER_URL]},
                            },
                        }
                    ]
                }
            },
        }
    }
    raw = json.dumps(router, ensure_ascii=False)
    return f"<html><body><script>window._ROUTER_DATA = {raw}</script></body></html>"


def test_extract_aweme_id_and_parse_share_page() -> None:
    assert extract_aweme_id("https://v.douyin.com/abcXYZ/") == ""
    assert extract_aweme_id("https://www.douyin.com/video/741234567890") == "741234567890"
    assert extract_aweme_id(f"https://www.iesdouyin.com/share/video/{AWEME_ID}/?x=1") == AWEME_ID
    assert extract_aweme_id(f"https://www.douyin.com/?modal_id={AWEME_ID}") == AWEME_ID

    video = parse_share_page(_share_html(), fallback_id=AWEME_ID)
    assert video.aweme_id == AWEME_ID
    assert video.title == "这款洗衣液 留香持久"
    assert video.author == "公仔牌衣物清洁旗舰店"
    assert video.duration_sec == 28.67
    assert video.cover_url == COVER_URL
    # 带水印 playwm 自动换成无水印 play
    assert video.play_urls == [PLAY_URL]
    assert "playwm" not in video.play_urls[0]

    with pytest.raises(LinkDownloadError, match="页面结构已变化"):
        parse_share_page("<html>no router data</html>")
    with pytest.raises(LinkDownloadError, match="不是有效 JSON"):
        parse_share_page("window._ROUTER_DATA = {oops}</script>")
    empty = _share_html().replace('"item_list": [', '"item_list": [], "ignored": [')
    with pytest.raises(LinkDownloadError, match="没有取到视频信息"):
        parse_share_page(empty)
    no_play = json.dumps(
        {
            "loaderData": {
                "video_(id)/page": {
                    "videoInfoRes": {
                        "item_list": [{"aweme_id": AWEME_ID, "desc": "图文", "video": {}}]
                    }
                }
            }
        }
    )
    with pytest.raises(LinkDownloadError, match="没有取到可下载的视频地址"):
        parse_share_page(f"<script>window._ROUTER_DATA = {no_play}</script>")


def test_download_douyin_video_follows_short_link_and_prefers_no_watermark(tmp_path: Path) -> None:
    seen: list[str] = []
    body = b"fake-mp4-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        host = request.url.host
        if host == "v.douyin.com":
            return httpx.Response(
                302,
                headers={"location": f"https://www.iesdouyin.com/share/video/{AWEME_ID}/?region=CN"},
            )
        if host == "www.iesdouyin.com" and request.url.path.startswith("/share/video/"):
            return httpx.Response(200, text=_share_html())
        if host == "aweme.snssdk.com" and request.url.path == "/aweme/v1/play/":
            return httpx.Response(200, headers={"content-type": "video/mp4"}, content=body)
        if request.url.path == "/aweme/v1/playwm/":
            raise AssertionError("不应下载带水印 playwm 地址")
        return httpx.Response(404)

    async def run() -> DouyinVideo:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await download_douyin_video(
                "https://v.douyin.com/pzzCJG496Lk/", tmp_path / "v.mp4", client=client
            )

    video = asyncio.run(run())
    assert (tmp_path / "v.mp4").read_bytes() == body
    assert video.aweme_id == AWEME_ID and video.title == "这款洗衣液 留香持久"
    assert seen[0] == "https://v.douyin.com/pzzCJG496Lk/"
    assert any(u == PLAY_URL for u in seen), seen
    assert not any("playwm" in u for u in seen)


def test_download_rejects_non_douyin_redirect_and_oversize(tmp_path: Path) -> None:
    def redirect_away(request: httpx.Request) -> httpx.Response:
        if request.url.host == "v.douyin.com":
            return httpx.Response(302, headers={"location": "https://evil.example/page"})
        return httpx.Response(200, text="<html>evil</html>")

    async def run_away() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(redirect_away)) as client:
            await download_douyin_video(
                "https://v.douyin.com/evil1/", tmp_path / "x.mp4", client=client
            )

    with pytest.raises(LinkDownloadError, match="非抖音站点"):
        asyncio.run(run_away())

    async def run_not_douyin() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(redirect_away)) as client:
            await download_douyin_video(
                "https://example.com/video/1", tmp_path / "y.mp4", client=client
            )

    with pytest.raises(LinkDownloadError, match="不是抖音链接"):
        asyncio.run(run_not_douyin())

    def oversize(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.iesdouyin.com":
            return httpx.Response(200, text=_share_html())
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"0123456789")

    async def run_big() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(oversize)) as client:
            await download_douyin_video(
                f"https://www.douyin.com/video/{AWEME_ID}",
                tmp_path / "big.mp4",
                client=client,
                max_bytes=5,
            )

    with pytest.raises(LinkDownloadError, match="超过"):
        asyncio.run(run_big())


def _make_mp4(tmp_path: Path) -> bytes:
    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    path = tmp_path / "link-download.mp4"
    result = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=360x640:rate=10",
            "-t",
            "3",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            str(path),
        ],
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 0 and path.is_file(), result.stderr
    return path.read_bytes()


def test_link_download_worker_failure_then_success_and_idempotent(
    client: TestClient, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.teardown import worker as teardown_worker

    url = "https://v.douyin.com/td4autoDL1/"
    created = client.post(api + "/teardown/creative/links", json={"text": url})
    assert created.status_code == 201, created.text
    item_id = created.json()["data"]["created"][0]["itemId"]
    try:
        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        assert detail["importStatus"] == "pending"
        assert detail["sourceMeta"]["download"] == "queued"

        calls: list[str] = []

        async def fake_fail(target: str, dest: Path, **kwargs: object) -> DouyinVideo:
            calls.append(target)
            raise LinkDownloadError("没有取到视频信息：链接可能已失效")

        monkeypatch.setattr(ld, "download_douyin_video", fake_fail)

        async def run_once() -> None:
            async with get_session_factory()() as session:
                await process_link_download(session, {"itemId": item_id})

        asyncio.run(run_once())
        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        assert detail["importStatus"] == "pending"
        assert detail["status"] == "pending"
        assert detail["sourceMeta"]["download"] == "failed"
        assert "链接可能已失效" in detail["importError"]
        assert calls == [url]

        # 重新粘贴同一链接：进入 already，且待补片条目重新入队下载（清空失败原因）
        again = client.post(api + "/teardown/creative/links", json={"text": url})
        assert again.status_code == 201, again.text
        assert [x["itemId"] for x in again.json()["data"]["already"]] == [item_id]
        assert again.json()["data"]["created"] == []
        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        assert detail["sourceMeta"]["download"] == "queued"
        assert detail["importError"] == ""

        video_bytes = _make_mp4(tmp_path)

        async def fake_ok(target: str, dest: Path, **kwargs: object) -> DouyinVideo:
            calls.append(target)
            await asyncio.to_thread(Path(dest).write_bytes, video_bytes)
            return DouyinVideo(
                aweme_id=AWEME_ID,
                title="洗衣液测试视频",
                author="测试旗舰店",
                duration_sec=3.0,
                play_urls=[PLAY_URL],
            )

        monkeypatch.setattr(ld, "download_douyin_video", fake_ok)
        job = Job(name=LINK_DOWNLOAD_JOB_NAME, payload={"itemId": item_id})
        asyncio.run(teardown_worker.link_download(job))
        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        assert detail["importStatus"] == "ready"
        assert detail["status"] == "analyzing"
        assert detail["reportCount"] == 1
        assert detail["latestReportStatus"] == "queued"
        assert detail["title"] == "洗衣液测试视频"
        assert detail["authorName"] == "测试旗舰店"
        assert detail["durationSec"] > 0
        assert detail["sourceMeta"]["download"] == "done"
        assert detail["sourceMeta"]["awemeId"] == AWEME_ID
        assert detail["importError"] == ""
        assert calls == [url, url]

        # 已补片后再次入队/再次粘贴：幂等跳过，不再下载
        asyncio.run(teardown_worker.link_download(job))
        third = client.post(api + "/teardown/creative/links", json={"text": url})
        assert third.status_code == 201, third.text
        assert [x["itemId"] for x in third.json()["data"]["already"]] == [item_id]
        assert calls == [url, url]
        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        assert detail["sourceMeta"]["download"] == "done"
    finally:
        client.delete(api + f"/teardown/creative/items/{item_id}")


def test_repaste_does_not_touch_existing_non_link_item(client: TestClient, api: str) -> None:
    import uuid

    from modules.teardown.models import TeardownItem

    url = "https://v.douyin.com/td4capture1/"
    item_id = "ext" + uuid.uuid4().hex[:12]

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    owner_id="",
                    title="采集待补片视频",
                    origin="extension",
                    source_label="浏览器采集",
                    source_url=url,
                    source_meta={"capture": "failed"},
                    cover_seed="ext-test",
                    import_status="pending",
                    import_error="浏览器没拿到视频",
                )
            )
            await session.commit()

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItem, item_id)
            if row is not None:
                await session.delete(row)
                await session.commit()

    asyncio.run(seed())
    try:
        resp = client.post(api + "/teardown/creative/links", json={"text": url})
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["created"] == []
        assert [x["itemId"] for x in data["already"]] == [item_id]
        detail = client.get(api + f"/teardown/creative/items/{item_id}").json()["data"]
        assert detail["importStatus"] == "pending"
        assert detail["importError"] == "浏览器没拿到视频"
        assert detail["sourceMeta"].get("download") is None
    finally:
        asyncio.run(cleanup())


def test_repaste_requeues_only_stale_downloading_item(client: TestClient, api: str) -> None:
    from datetime import UTC, datetime, timedelta

    from modules.teardown.models import TeardownItem

    fresh_url = "https://v.douyin.com/td4staleFr1/"
    stale_url = "https://v.douyin.com/td4staleOld1/"
    fresh_id = "lnk" + "a" * 12
    stale_id = "lnk" + "b" * 12
    now = datetime.now(UTC)

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=fresh_id,
                    owner_id="",
                    title="正在下载的新条目",
                    origin="link",
                    source_label="链接",
                    source_url=fresh_url,
                    source_meta={"link": fresh_url, "download": "downloading"},
                    cover_seed="lnk-fresh",
                    import_status="pending",
                    updated_at=now,
                )
            )
            session.add(
                TeardownItem(
                    id=stale_id,
                    owner_id="",
                    title="卡住的旧条目",
                    origin="link",
                    source_label="链接",
                    source_url=stale_url,
                    source_meta={"link": stale_url, "download": "downloading"},
                    cover_seed="lnk-stale",
                    import_status="pending",
                    import_error="上次下载中断",
                    updated_at=now - timedelta(minutes=30),
                )
            )
            await session.commit()

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            for item_id in (fresh_id, stale_id):
                row = await session.get(TeardownItem, item_id)
                if row is not None:
                    await session.delete(row)
            await session.commit()

    asyncio.run(seed())
    try:
        fresh = client.post(api + "/teardown/creative/links", json={"text": fresh_url})
        assert fresh.status_code == 201, fresh.text
        assert [x["itemId"] for x in fresh.json()["data"]["already"]] == [fresh_id]
        fresh_detail = client.get(api + f"/teardown/creative/items/{fresh_id}").json()["data"]
        assert fresh_detail["sourceMeta"]["download"] == "downloading"

        stale = client.post(api + "/teardown/creative/links", json={"text": stale_url})
        assert stale.status_code == 201, stale.text
        assert [x["itemId"] for x in stale.json()["data"]["already"]] == [stale_id]
        stale_detail = client.get(api + f"/teardown/creative/items/{stale_id}").json()["data"]
        assert stale_detail["sourceMeta"]["download"] == "queued"
        assert stale_detail["importError"] == ""
    finally:
        asyncio.run(cleanup())


def test_process_link_download_ignores_missing_item() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await process_link_download(session, {})
            await process_link_download(session, {"itemId": "not-exist"})

    asyncio.run(run())
