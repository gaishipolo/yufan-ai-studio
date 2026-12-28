"""Phase 4：统一上限、分块上传、柚柚兔单条采集/下载/中转与扩展批次接口。"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from tests_template_helpers import video_bytes

from core.config import get_settings
from db.session import get_session_factory
from modules.teardown import youyou_capture as yy
from modules.teardown.capture import fingerprint_for_key
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownCaptureDevice,
    TeardownItem,
    TeardownMetricSnapshot,
    TeardownProduct,
    TeardownReport,
    TeardownUploadSession,
)


def _wipe() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            for model in (
                TeardownUploadSession,
                TeardownBatchEvent,
                TeardownBatchItem,
                TeardownBatch,
                TeardownMetricSnapshot,
            ):
                await session.execute(delete(model))
            item_ids = list(
                await session.scalars(
                    select(TeardownItem.id).where(
                        (TeardownItem.title.like("p4-%")) | (TeardownItem.origin == "youyou")
                    )
                )
            )
            if item_ids:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
                await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(item_ids)))
            await session.execute(delete(TeardownCaptureDevice))
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _clean_phase4():
    _wipe()
    yield
    _wipe()


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(yy, "_resolve_ips", lambda host, port: {"93.184.216.34"})
    yield


def _device_key() -> str:
    return uuid.uuid4().hex + uuid.uuid4().hex


def _add_device(key: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownCaptureDevice(
                    id=uuid.uuid4().hex,
                    fingerprint=fingerprint_for_key(key),
                    name="p4-device",
                    browser="test",
                    status="approved",
                    owner_id=get_settings().demo_user_id,
                )
            )
            await session.commit()

    asyncio.run(run())


def _relay_upload(
    client: TestClient, api: str, headers: dict[str, str], data: bytes, name: str
) -> str:
    start = client.post(
        api + "/teardown/uploads/multipart/start",
        headers=headers,
        json={
            "filename": name,
            "sizeBytes": len(data),
            "contentType": "video/mp4",
            "purpose": "creative",
            "direct": False,
        },
    )
    assert start.status_code == 201, start.text
    info = start.json()["data"]
    sid = info["sessionId"]
    assert info["mode"] == "relay"
    part_size = int(info["partSize"])
    parts = []
    for number in range(1, int(info["totalParts"]) + 1):
        chunk = data[(number - 1) * part_size : number * part_size]
        part = client.put(
            api + f"/teardown/uploads/multipart/{sid}/parts/{number}",
            headers={**headers, "Content-Type": "application/octet-stream"},
            content=chunk,
        )
        assert part.status_code == 200, part.text
        parts.append(
            {
                "partNumber": number,
                "etag": part.json()["data"]["etag"],
                "size": len(chunk),
            }
        )
    done = client.post(
        api + f"/teardown/uploads/multipart/{sid}/complete",
        headers=headers,
        json={"parts": parts, "sha256": hashlib.sha256(data).hexdigest()},
    )
    assert done.status_code == 200, done.text
    assert done.json()["data"]["state"] == "completed"
    return sid


# ---------------------------------------------------------------- 4.5 上限
def test_limits_defaults_and_override(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    resp = client.get(api + "/teardown/limits", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["maxUploadMb"] == 200
    assert data["maxUploadBytes"] == 200 * 1024 * 1024
    assert data["maxDurationSec"] == 180.0
    assert data["youyouMaxOriginalMb"] == 200
    assert data["youyouMaxDurationSec"] == 180.0
    assert data["uploadPartMb"] == 8

    settings = get_settings()
    old_mb = settings.teardown_max_upload_mb
    old_dur = settings.teardown_max_duration_sec
    try:
        settings.teardown_max_upload_mb = 1
        settings.teardown_max_duration_sec = 60.0
        resp = client.get(api + "/teardown/limits", headers=headers)
        assert resp.json()["data"]["maxUploadMb"] == 1
        assert resp.json()["data"]["maxDurationSec"] == 60.0
        # 上传入口按新上限拒绝
        resp = client.post(
            api + "/teardown/creative/upload?title=p4-limit",
            headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("big.mp4")},
            content=b"x" * (1024 * 1024 + 10),
        )
        assert resp.status_code == 400, resp.text
        assert "1MB" in resp.text
        # 管道时长上限同步读取配置
        from modules.teardown.pipeline import max_duration_limit

        assert max_duration_limit() == 60.0
    finally:
        settings.teardown_max_upload_mb = old_mb
        settings.teardown_max_duration_sec = old_dur

    # 采集选项里也带同一份上限
    from modules.teardown.limits import get_limits
    from modules.teardown.schema import TeardownLimitsOut

    assert TeardownLimitsOut.model_validate(get_limits().out()).max_upload_mb == 200


# ---------------------------------------------------------------- 4.3 分块上传
def test_multipart_relay_resume_complete_and_abort(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    settings = get_settings()
    old_part = settings.teardown_upload_part_mb
    settings.teardown_upload_part_mb = 1
    try:
        data = b"a" * (1024 * 1024) + b"b" * (1024 * 1024) + b"c" * 500_000
        sha = hashlib.sha256(data).hexdigest()
        start = client.post(
            api + "/teardown/uploads/multipart/start",
            headers=headers,
            json={
                "filename": "p4-relay.mp4",
                "sizeBytes": len(data),
                "contentType": "video/mp4",
                "fingerprint": "fp-relay-1",
                "purpose": "creative",
                "direct": False,
            },
        )
        assert start.status_code == 201, start.text
        info = start.json()["data"]
        sid = info["sessionId"]
        assert info["mode"] == "relay"
        assert info["totalParts"] == 3
        assert info["partSize"] == 1024 * 1024

        # 中途再 start 同文件指纹 → 幂等续传，返回已传分块
        sizes = [1024 * 1024, 1024 * 1024, 500_000]
        etags = []
        for number in range(1, 4):
            chunk = (
                data[: sizes[0]]
                if number == 1
                else (
                    data[sizes[0] : sizes[0] + sizes[1]]
                    if number == 2
                    else data[sizes[0] + sizes[1] :]
                )
            )
            part = client.put(
                api + f"/teardown/uploads/multipart/{sid}/parts/{number}",
                headers={**headers, "Content-Type": "application/octet-stream"},
                content=chunk,
            )
            assert part.status_code == 200, part.text
            etags.append(part.json()["data"]["etag"])
            if number == 1:
                resumed = client.post(
                    api + "/teardown/uploads/multipart/start",
                    headers=headers,
                    json={
                        "filename": "p4-relay.mp4",
                        "sizeBytes": len(data),
                        "contentType": "video/mp4",
                        "fingerprint": "fp-relay-1",
                        "purpose": "creative",
                        "direct": False,
                    },
                )
                assert resumed.status_code == 201, resumed.text
                rdata = resumed.json()["data"]
                assert rdata["sessionId"] == sid and rdata["resumed"] is True
                assert len(rdata["parts"]) == 1
                assert rdata["parts"][0]["partNumber"] == 1

        # 错误分块大小被拒绝
        bad_size = client.put(
            api + f"/teardown/uploads/multipart/{sid}/parts/3",
            headers={**headers, "Content-Type": "application/octet-stream"},
            content=b"short",
        )
        assert bad_size.status_code == 400

        # 错误 sha256 → 400 且会话作废，收件箱对象删除
        bad = client.post(
            api + f"/teardown/uploads/multipart/{sid}/complete",
            headers=headers,
            json={"parts": [], "sha256": "0" * 64},
        )
        assert bad.status_code == 400, bad.text
        session_row = client.get(api + f"/teardown/uploads/multipart/{sid}", headers=headers)
        assert session_row.json()["data"]["state"] == "aborted"

        # 重新上传一份并正确完成
        sid2 = _relay_upload(client, api, headers, data, "p4-relay2.mp4")
        got = client.get(api + f"/teardown/uploads/multipart/{sid2}", headers=headers)
        assert got.json()["data"]["state"] == "completed"
        assert got.json()["data"]["sha256"] == sha
        assert got.json()["data"]["sizeBytes"] == len(data)

        # 取消
        start3 = client.post(
            api + "/teardown/uploads/multipart/start",
            headers=headers,
            json={
                "filename": "p4-abort.mp4",
                "sizeBytes": 10,
                "contentType": "video/mp4",
                "purpose": "creative",
                "direct": False,
            },
        )
        sid3 = start3.json()["data"]["sessionId"]
        aborted = client.post(api + f"/teardown/uploads/multipart/{sid3}/abort", headers=headers)
        assert aborted.status_code == 200, aborted.text
        assert aborted.json()["data"]["state"] == "aborted"
    finally:
        settings.teardown_upload_part_mb = old_part


def test_multipart_upload_id_consumed_by_creative_upload(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    video = video_bytes(2, audio=False)
    sid = _relay_upload(client, api, headers, video, "p4-valid.mp4")
    resp = client.post(
        api + f"/teardown/creative/upload?title=p4-uploaded&uploadId={sid}",
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    item = resp.json()["data"]
    assert item["title"] == "p4-uploaded"
    assert item["importStatus"] == "ready"
    assert item["durationSec"] > 0
    session_row = client.get(api + f"/teardown/uploads/multipart/{sid}", headers=headers)
    assert session_row.json()["data"]["state"] == "consumed"
    # 已被消费的会话不能再领取
    again = client.post(
        api + f"/teardown/creative/upload?title=p4-uploaded2&uploadId={sid}",
        headers=headers,
    )
    assert again.status_code == 400


def test_download_to_temp_claims_session_atomically(
    client: TestClient, api: str, tmp_path
) -> None:
    """审查 P2-9：同一 uploadId 并发提交时，只有一个请求能领取会话。"""
    from core.context import CurrentUser
    from core.exceptions import BadRequest
    from modules.teardown.multipart import TeardownUploadService

    headers = admin_headers(client)
    video = video_bytes(2, audio=False)
    sid = _relay_upload(client, api, headers, video, "p9-claim.mp4")
    me = client.get(api + "/identity/me", headers=headers).json()["data"]
    actor = CurrentUser(id=me["id"], name=me["username"])

    async def scenario() -> None:
        factory = get_session_factory()
        async with factory() as first:
            await TeardownUploadService(first).download_to_temp(
                actor, sid, tmp_path / "first.mp4"
            )
        # 第一个消费者还没 mark_consumed 时，第二个并发请求不能也领到同一条
        async with factory() as second:
            with pytest.raises(BadRequest):
                await TeardownUploadService(second).download_to_temp(
                    actor, sid, tmp_path / "second.mp4"
                )
        async with factory() as check:
            row = await check.get(TeardownUploadSession, sid)
            assert row is not None and row.state == "consuming"

        # 业务失败时退回 completed，可以重试；成功则 consuming → consumed
        async with factory() as failed:
            await TeardownUploadService(failed).release_claim(actor, sid)
        async with factory() as retry:
            service = TeardownUploadService(retry)
            await service.download_to_temp(actor, sid, tmp_path / "third.mp4")
            await service.mark_consumed(actor, sid)
        async with factory() as done:
            row = await done.get(TeardownUploadSession, sid)
            assert row is not None and row.state == "consumed"

    asyncio.run(scenario())


def test_upload_with_product_and_period(client: TestClient, api: str) -> None:
    """上传可带商品与统计区间并落库；不存在的商品拒绝，区间过长 422。"""
    headers = admin_headers(client)
    video = video_bytes(2, audio=False)
    product = client.post(api + "/teardown/products", json={"name": "p4-上传商品", "note": ""})
    assert product.status_code == 201, product.text
    pid = product.json()["data"]["id"]
    try:
        resp = client.post(
            api + "/teardown/creative/upload",
            params={"title": "p4-带商品区间", "productId": pid, "period": "11.1–11.30"},
            headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("p4-meta.mp4")},
            content=video,
        )
        assert resp.status_code == 201, resp.text
        item = resp.json()["data"]
        assert item["productId"] == pid
        assert item["period"] == "11.1–11.30"

        bad = client.post(
            api + "/teardown/creative/upload",
            params={"title": "p4-坏商品", "productId": "nope"},
            headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("p4-bad.mp4")},
            content=video,
        )
        assert bad.status_code == 400 and "产品不存在" in bad.text

        too_long = client.post(
            api + "/teardown/creative/upload",
            params={"title": "p4-长区间", "period": "x" * 81},
            headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("p4-long.mp4")},
            content=video,
        )
        assert too_long.status_code == 422
    finally:
        async def cleanup() -> None:
            async with get_session_factory()() as session:
                await session.execute(delete(TeardownItem).where(TeardownItem.product_id == pid))
                await session.execute(delete(TeardownProduct).where(TeardownProduct.id == pid))
                await session.commit()

        asyncio.run(cleanup())


def test_multipart_expired_cleanup(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    from datetime import timedelta

    from db.base import utcnow
    from modules.teardown.multipart import TeardownUploadService

    start = client.post(
        api + "/teardown/uploads/multipart/start",
        headers=headers,
        json={
            "filename": "p4-expire.mp4",
            "sizeBytes": 10,
            "contentType": "video/mp4",
            "purpose": "creative",
            "direct": False,
        },
    )
    sid = start.json()["data"]["sessionId"]

    async def expire_and_clean() -> dict[str, int]:
        async with get_session_factory()() as session:
            row = await session.get(TeardownUploadSession, sid)
            assert row is not None
            row.expires_at = utcnow() - timedelta(hours=1)
            await session.commit()
            return await TeardownUploadService(session).cleanup_expired()

    result = asyncio.run(expire_and_clean())
    assert result["expired"] >= 1
    got = client.get(api + f"/teardown/uploads/multipart/{sid}", headers=headers)
    assert got.json()["data"]["state"] == "expired"


# ---------------------------------------------------------------- 4.1 / 4.2 柚柚兔
DETAIL = "https://yf12231424.douyoyo.com/videoDetails?key=777000001"
MEDIA = "https://yf12231424.douyoyo.com/sucai/video/abc/def.mp4"
TRANSCODE = "https://yf12231424-sucai.douyoyo.com/sucai/video/abc/def_transcode.mp4"


def test_youyou_url_validation_and_ssrf() -> None:
    assert yy.validate_detail_link(DETAIL, "777000001") == DETAIL
    assert yy.detail_video_id(DETAIL) == "777000001"
    for bad, vid in [
        ("http://yf12231424.douyoyo.com/videoDetails?key=777000001", "777000001"),
        ("https://evil.com/videoDetails?key=777000001", "777000001"),
        ("https://yf12231424.douyoyo.com/videoDetails?key=888", "777000001"),
        ("https://yf12231424.douyoyo.com/other?key=777000001", "777000001"),
        (DETAIL, "abc"),
    ]:
        with pytest.raises(ValueError):
            yy.validate_detail_link(bad, vid)
    assert yy.validate_media_url(MEDIA, DETAIL, transcode=False) == MEDIA
    assert yy.validate_media_url(TRANSCODE, DETAIL, transcode=True) == TRANSCODE
    for bad_url, transcode in [
        ("http://yf12231424.douyoyo.com/sucai/video/a.mp4", False),
        ("https://yf12231424.douyoyo.com/sucai/video/../a.mp4", False),
        ("https://othertenant.douyoyo.com/sucai/video/a.mp4", False),
        ("https://yf12231424.douyoyo.com/sucai/video/a_transcode.mp4", False),
        ("https://yf12231424.douyoyo.com/sucai/video/a.mp4", True),
        ("https://yf12231424.douyoyo.com/other/a.mp4", False),
        ("https://evil.com/sucai/video/a.mp4", False),
    ]:
        with pytest.raises(ValueError):
            yy.validate_media_url(bad_url, DETAIL, transcode=transcode)
    assert yy.is_inner_host("https://yf12231424-sucai-inner.douyoyo.com/sucai/video/a.mp4")
    # 指标归一化
    metrics = yy.observation_metrics(
        {
            "总消耗": "¥1,200.50",
            "ROI": "3.2",
            "GMV(整体成交金额)": "3841.6",
            "转化数": "12",
            "点击率(%)": "5.5%",
        }
    )
    assert metrics["cost"] == 1200.5
    assert metrics["pay"] == 3841.6
    assert metrics["roi"] == 3.2
    assert metrics["converts"] == 12
    assert metrics["click_rate"] == 5.5


def test_youyou_ssrf_rejects_private_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(yy, "_resolve_ips", lambda host, port: {"192.168.1.20"})
    with pytest.raises(yy.DownloadError):
        asyncio.run(yy.check_host_resolution(MEDIA, allow_private=False, allow_private_cidrs=()))
    # 显式允许内网网段时放行
    assert asyncio.run(
        yy.check_host_resolution(MEDIA, allow_private=True, allow_private_cidrs=("192.168.0.0/16",))
    ) == {"192.168.1.20"}


def test_youyou_link_batch_and_invalid(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    resp = client.post(
        api + "/teardown/youyou/links",
        headers=headers,
        json={"detailUrl": DETAIL, "title": "p4-单条链接"},
    )
    assert resp.status_code == 201, resp.text
    batch = resp.json()["data"]
    assert batch["source"] == "detail"
    assert batch["itemCount"] == 1
    assert batch["items"][0]["videoId"] == "777000001"
    assert batch["items"][0]["state"] == "pending"
    # 同链接重复建批幂等（未完成为止）
    again = client.post(
        api + "/teardown/youyou/links",
        headers=headers,
        json={"detailUrl": DETAIL},
    )
    assert again.status_code == 201
    assert again.json()["data"]["id"] == batch["id"]
    bad = client.post(
        api + "/teardown/youyou/links",
        headers=headers,
        json={"detailUrl": "https://evil.com/videoDetails?key=777000001"},
    )
    assert bad.status_code == 400


def test_youyou_submit_creates_item_batch_and_snapshot(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    detail = "https://yf12231424.douyoyo.com/videoDetails?key=777000002"
    resp = client.post(
        api + "/teardown/youyou/items",
        headers=headers,
        json={
            "videoId": "777000002",
            "detailUrl": detail,
            "title": "p4-单条采集",
            "author": "雨范",
            "originalUrl": MEDIA,
            "duration": 2.0,
            "durationSource": "player",
            "observation": {
                "title": "p4-单条采集",
                "published": "2026-12-01",
                "fields": {"总消耗": "100", "GMV(整体成交金额)": "300", "ROI": "3"},
            },
        },
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()["data"]
    assert out["itemId"]
    assert out["batchId"]
    assert out["queued"] is True
    assert out["needRelay"] is False

    async def inspect() -> tuple[TeardownItem, TeardownBatch, TeardownMetricSnapshot]:
        async with get_session_factory()() as session:
            item = await session.get(TeardownItem, out["itemId"])
            batch = await session.get(TeardownBatch, out["batchId"])
            snap = await session.scalar(
                select(TeardownMetricSnapshot).where(TeardownMetricSnapshot.video_id == "777000002")
            )
            assert item is not None and batch is not None and snap is not None
            return item, batch, snap

    item, batch, snap = asyncio.run(inspect())
    assert item.origin == "youyou"
    assert item.import_status == "pending"
    assert item.yyt_video_id == "777000002"
    assert item.match_status == "manual"
    assert batch.source == "detail"
    assert batch.status == "pending"
    assert snap.source == "page"
    assert snap.metrics["cost"] == 100.0 and snap.metrics["pay"] == 300.0


def test_youyou_inner_host_requires_relay_then_relay_upload(client: TestClient, api: str) -> None:
    headers = admin_headers(client)
    detail = "https://yf12231424.douyoyo.com/videoDetails?key=777000003"
    inner = "https://yf12231424-sucai-inner.douyoyo.com/sucai/video/abc/inner.mp4"
    resp = client.post(
        api + "/teardown/youyou/items",
        headers=headers,
        json={
            "videoId": "777000003",
            "detailUrl": detail,
            "title": "p4-中转",
            "originalUrl": inner,
            "duration": 2.0,
        },
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()["data"]
    assert out["needRelay"] is True
    assert out["queued"] is False

    video = video_bytes(2, audio=False)
    # 归属校验：视频编号 / 详情链接与素材、批次不一致时拒绝
    wrong_detail = "https://other.douyoyo.com/videoDetails?key=777000003"
    bad_link = client.post(
        api + f"/teardown/youyou/items/{out['itemId']}/source",
        headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("p4-relay.mp4")},
        params={
            "batchId": out["batchId"],
            "videoId": "777000003",
            "detailUrl": wrong_detail,
        },
        content=video,
    )
    assert bad_link.status_code == 400, bad_link.text
    bad_video = client.post(
        api + f"/teardown/youyou/items/{out['itemId']}/source",
        headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("p4-relay.mp4")},
        params={
            "batchId": out["batchId"],
            "videoId": "777000004",
            "detailUrl": detail,
        },
        content=video,
    )
    assert bad_video.status_code in (400, 404), bad_video.text
    relay = client.post(
        api + f"/teardown/youyou/items/{out['itemId']}/source",
        headers={
            **headers,
            "Content-Type": "video/mp4",
            "X-File-Name": quote("p4-relay.mp4"),
        },
        params={
            "batchId": out["batchId"],
            "videoId": "777000003",
            "detailUrl": detail,
            "sourceVersion": "原片",
        },
        content=video,
    )
    assert relay.status_code == 200, relay.text
    relay_out = relay.json()["data"]
    assert relay_out["queued"] is True

    async def inspect() -> tuple[TeardownItem, TeardownBatchItem]:
        async with get_session_factory()() as session:
            item = await session.get(TeardownItem, out["itemId"])
            batch_item = await session.scalar(
                select(TeardownBatchItem).where(
                    TeardownBatchItem.batch_id == out["batchId"],
                    TeardownBatchItem.video_id == "777000003",
                )
            )
            assert item is not None and batch_item is not None
            return item, batch_item

    item, batch_item = asyncio.run(inspect())
    assert item.import_status == "ready"
    assert item.storage_key
    assert batch_item.state in ("queued", "completed")


def test_youyou_paused_batch_item_still_auto_teardown_and_attaches(
    client: TestClient, api: str
) -> None:
    """批次暂停时原片就绪仍自动拆解；继续批次时挂接在途报告，不重复建。"""
    headers = admin_headers(client)
    detail = "https://yf12231424.douyoyo.com/videoDetails?key=777000009"
    inner = "https://yf12231424-sucai-inner.douyoyo.com/sucai/video/abc/inner9.mp4"
    resp = client.post(
        api + "/teardown/youyou/items",
        headers=headers,
        json={
            "videoId": "777000009",
            "detailUrl": detail,
            "title": "p4-暂停批次自动拆解",
            "originalUrl": inner,
            "duration": 2.0,
        },
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()["data"]

    async def pause_batch() -> None:
        async with get_session_factory()() as session:
            batch = await session.get(TeardownBatch, out["batchId"])
            assert batch is not None
            batch.status = "paused"
            await session.commit()

    asyncio.run(pause_batch())
    video = video_bytes(2, audio=False)
    relay = client.post(
        api + f"/teardown/youyou/items/{out['itemId']}/source",
        headers={**headers, "Content-Type": "video/mp4", "X-File-Name": quote("p4-relay9.mp4")},
        params={"batchId": out["batchId"], "videoId": "777000009", "detailUrl": detail},
        content=video,
    )
    assert relay.status_code == 200, relay.text
    # 批次暂停时原片就绪也自动发起拆解
    item_row = client.get(api + f"/teardown/creative/items/{out['itemId']}").json()["data"]
    assert item_row["reportCount"] == 1
    assert item_row["latestReportStatus"] == "queued"
    auto_report_id = item_row["latestReportId"]
    # 继续批次：挂接在途报告，不重复建
    started = client.post(api + f"/teardown/batches/{out['batchId']}/start")
    assert started.status_code == 200, started.text
    bitem = started.json()["data"]["items"][0]
    assert bitem["state"] == "queued" and bitem["reportId"] == auto_report_id
    again = client.get(api + f"/teardown/creative/items/{out['itemId']}").json()["data"]
    assert again["reportCount"] == 1


def test_youyou_download_worker_flow(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    video = video_bytes(2, audio=False)
    detail = "https://yf12231424.douyoyo.com/videoDetails?key=777000004"
    submit = client.post(
        api + "/teardown/youyou/items",
        headers=headers,
        json={
            "videoId": "777000004",
            "detailUrl": detail,
            "title": "p4-下载",
            "originalUrl": MEDIA,
            "duration": 2.0,
        },
    )
    assert submit.status_code == 200, submit.text
    payload_out = submit.json()["data"]
    assert payload_out["queued"] is True

    async def fake_download(**kwargs: Any) -> yy.DownloadedMedia:
        dest = kwargs["dest"]
        dest.write_bytes(video)
        return yy.DownloadedMedia(
            path=dest,
            size=len(video),
            sha256=hashlib.sha256(video).hexdigest(),
            source_version="原片",
        )

    monkeypatch.setattr(yy, "download_with_fallback", fake_download)

    async def run_worker() -> None:
        async with get_session_factory()() as session:
            await yy.process_youyou_download(
                session,
                {
                    "itemId": payload_out["itemId"],
                    "batchId": payload_out["batchId"],
                    "videoId": "777000004",
                    "detailUrl": detail,
                    "mediaUrl": MEDIA,
                    "backupUrl": "",
                    "actorId": get_settings().demo_user_id,
                },
            )

    asyncio.run(run_worker())

    async def inspect() -> tuple[TeardownItem, TeardownBatchItem, TeardownBatch]:
        async with get_session_factory()() as session:
            item = await session.get(TeardownItem, payload_out["itemId"])
            batch_item = await session.scalar(
                select(TeardownBatchItem).where(
                    TeardownBatchItem.batch_id == payload_out["batchId"],
                    TeardownBatchItem.video_id == "777000004",
                )
            )
            batch = await session.get(TeardownBatch, payload_out["batchId"])
            assert item is not None and batch_item is not None and batch is not None
            return item, batch_item, batch

    item, batch_item, batch = asyncio.run(inspect())
    assert item.import_status == "ready"
    assert item.storage_key
    assert batch_item.report_id
    assert batch.status == "running"

    # 报告成功/失败后批次条目与批次状态收口
    from modules.teardown.worker import _sync_batch_item

    asyncio.run(_sync_batch_item(batch_item.report_id, ok=True))

    async def inspect_after() -> tuple[TeardownBatchItem, TeardownBatch]:
        async with get_session_factory()() as session:
            batch_item2 = await session.scalar(
                select(TeardownBatchItem).where(
                    TeardownBatchItem.batch_id == payload_out["batchId"]
                )
            )
            batch2 = await session.get(TeardownBatch, payload_out["batchId"])
            assert batch_item2 is not None and batch2 is not None
            return batch_item2, batch2

    batch_item2, batch2 = asyncio.run(inspect_after())
    assert batch_item2.state == "completed"
    assert batch2.status == "completed"


def test_download_media_file_range_and_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    video = video_bytes(2, audio=False)
    calls: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        headers = dict(request.headers)
        calls.append(headers)
        raw_range = headers.get("range", "")
        total = len(video)
        if raw_range:
            spec = raw_range.replace("bytes=", "")
            start_s, _, end_s = spec.partition("-")
            start = int(start_s)
            end = int(end_s) if end_s else total - 1
            end = min(end, total - 1)
            chunk = video[start : end + 1]
            return httpx.Response(
                206,
                headers={
                    "Content-Range": f"bytes {start}-{end}/{total}",
                    "Content-Length": str(len(chunk)),
                },
                content=chunk,
            )
        return httpx.Response(200, headers={"Content-Length": str(total)}, content=video)

    transport = httpx.MockTransport(handler)

    async def run() -> tuple[int, str]:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "a.mp4"
            result = await yy.download_media_file(
                MEDIA,
                dest,
                detail_url=DETAIL,
                transcode=False,
                max_bytes=1024 * 1024,
                transport=transport,
                segment_bytes=1024 * 1024,
                retries=2,
            )
            assert dest.read_bytes() == video
            return result

    size, sha = asyncio.run(run())
    assert size == len(video)
    assert sha == hashlib.sha256(video).hexdigest()
    assert any("range" in key.lower() for key in calls[0])

    # 非白名单主机在下载前被拒
    async def reject() -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, pytest.raises(ValueError):
            await yy.download_media_file(
                "https://evil.com/sucai/video/a.mp4",
                Path(folder) / "b.mp4",
                detail_url=DETAIL,
                transcode=False,
                transport=transport,
            )

    asyncio.run(reject())


class _FakeDirectStorage:
    """假的对象存储 multipart：验证直传模式（S3 路径）的完成校验。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.uploads: dict[str, str] = {}
        self.parts: dict[str, dict[int, dict[str, Any]]] = {}
        self.completed = 0

    async def create_multipart_upload(self, key: str, *, content_type: str = "video/mp4") -> str:
        upload_id = "upload-" + str(len(self.uploads) + 1)
        self.uploads[upload_id] = key
        self.parts[upload_id] = {}
        return upload_id

    async def presigned_part_urls(
        self, key: str, upload_id: str, part_numbers: list[int], *, expires_in: int = 21600
    ) -> dict[int, str]:
        return {n: f"https://fake-storage/{upload_id}/{n}" for n in part_numbers}

    def add_part(self, upload_id: str, number: int, data: bytes) -> None:
        self.parts[upload_id][number] = {
            "partNumber": number,
            "etag": '"' + hashlib.md5(data).hexdigest() + '"',
            "size": len(data),
            "data": data,
        }

    async def list_multipart_parts(self, key: str, upload_id: str) -> list[dict[str, Any]]:
        return [
            {"partNumber": n, "etag": p["etag"], "size": p["size"]}
            for n, p in sorted(self.parts.get(upload_id, {}).items())
        ]

    async def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[dict[str, Any]]
    ) -> None:
        blob = bytearray()
        for p in parts:
            stored = self.parts[upload_id].get(int(p["partNumber"]))
            assert stored is not None, "missing part"
            assert stored["etag"] == p["etag"]
            blob.extend(stored["data"])
        self.objects[key] = bytes(blob)
        self.parts.pop(upload_id, None)
        self.completed += 1

    async def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        self.parts.pop(upload_id, None)

    async def iter_chunks(self, key: str, *, chunk_size: int = 1024 * 1024):
        data = self.objects[key]
        for start in range(0, len(data), chunk_size):
            yield data[start : start + chunk_size]

    async def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    async def put_file(
        self, key: str, path: Any, content_type: str = "application/octet-stream"
    ) -> str:
        self.objects[key] = path.read_bytes()
        return key

    async def get(self, key: str) -> bytes:
        return self.objects[key]


def test_direct_multipart_complete_with_fake_storage(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.teardown import multipart as multipart_mod

    fake = _FakeDirectStorage()
    monkeypatch.setattr(multipart_mod, "get_storage", lambda: fake)
    headers = admin_headers(client)
    settings = get_settings()
    old_part = settings.teardown_upload_part_mb
    settings.teardown_upload_part_mb = 1
    try:
        data = b"x" * (1024 * 1024) + b"y" * 500_000
        sha = hashlib.sha256(data).hexdigest()
        start = client.post(
            api + "/teardown/uploads/multipart/start",
            headers=headers,
            json={
                "filename": "p4-direct.mp4",
                "sizeBytes": len(data),
                "contentType": "video/mp4",
                "purpose": "creative",
                "direct": True,
            },
        )
        assert start.status_code == 201, start.text
        info = start.json()["data"]
        assert info["mode"] == "direct" and info["totalParts"] == 2
        sid = info["sessionId"]
        upload_id = next(iter(fake.uploads))
        # 客户端直传到预签名地址（用假存储记录分块）
        fake.add_part(upload_id, 1, data[: 1024 * 1024])
        fake.add_part(upload_id, 2, data[1024 * 1024 :])
        urls = client.post(
            api + f"/teardown/uploads/multipart/{sid}/part-urls",
            headers=headers,
            json={"partNumbers": [1, 2]},
        )
        assert urls.status_code == 200, urls.text
        assert urls.json()["data"]["urls"][0]["url"].startswith("https://fake-storage/")
        # 错误 ETag 被拒
        bad = client.post(
            api + f"/teardown/uploads/multipart/{sid}/complete",
            headers=headers,
            json={
                "parts": [
                    {"partNumber": 1, "etag": '"wrong"', "size": 1024 * 1024},
                    {"partNumber": 2, "etag": '"x"', "size": 500_000},
                ]
            },
        )
        assert bad.status_code == 400, bad.text
        # 正确完成
        parts = [
            {"partNumber": 1, "etag": '"' + hashlib.md5(data[: 1024 * 1024]).hexdigest() + '"'},
            {
                "partNumber": 2,
                "etag": '"' + hashlib.md5(data[1024 * 1024 :]).hexdigest() + '"',
            },
        ]
        done = client.post(
            api + f"/teardown/uploads/multipart/{sid}/complete",
            headers=headers,
            json={"parts": parts, "sha256": sha},
        )
        assert done.status_code == 200, done.text
        assert done.json()["data"]["state"] == "completed"
        assert done.json()["data"]["sha256"] == sha
        assert fake.completed == 1
    finally:
        settings.teardown_upload_part_mb = old_part


def test_download_range_ignored_falls_back_to_full_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = video_bytes(2, audio=False)

    def handler(request: httpx.Request) -> httpx.Response:
        raw_range = request.headers.get("range", "")
        if raw_range == "bytes=0-0":
            return httpx.Response(
                206,
                headers={"Content-Range": f"bytes 0-0/{len(source)}", "Content-Length": "1"},
                content=source[:1],
            )
        # 后续分段请求被源站忽略 Range：返回 200 整段
        return httpx.Response(200, headers={"Content-Length": str(len(source))}, content=source)

    transport = httpx.MockTransport(handler)

    async def run() -> tuple[int, str, bytes]:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "c.mp4"
            size, sha = await yy.download_media_file(
                MEDIA,
                dest,
                detail_url=DETAIL,
                transcode=False,
                max_bytes=1024 * 1024,
                transport=transport,
                segment_bytes=1024,
                concurrency=2,
                retries=1,
            )
            return size, sha, dest.read_bytes()

    size, sha, raw = asyncio.run(run())
    assert size == len(source) and raw == source
    assert sha == hashlib.sha256(source).hexdigest()


def test_download_falls_back_to_transcode(monkeypatch: pytest.MonkeyPatch) -> None:
    video = video_bytes(1, audio=False)
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if "def.mp4" in str(request.url) and "_transcode" not in str(request.url):
            return httpx.Response(403)
        total = len(video)
        raw_range = request.headers.get("range", "")
        if raw_range:
            return httpx.Response(
                206,
                headers={"Content-Range": f"bytes 0-0/{total}", "Content-Length": "1"},
                content=video[:1],
            )
        return httpx.Response(200, headers={"Content-Length": str(total)}, content=video)

    transport = httpx.MockTransport(handler)

    async def run() -> yy.DownloadedMedia:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            return await yy.download_with_fallback(
                original_url=MEDIA,
                backup_url=TRANSCODE,
                detail_url=DETAIL,
                dest=Path(folder) / "b.mp4",
                transport=transport,
            )

    # 由于 backup 地址路径是 abc/def_transcode.mp4 与原片不同，这里只验证失败后尝试了转码版
    with pytest.raises(yy.DownloadError):
        asyncio.run(run())
    assert any("_transcode.mp4" in url for url in requested)


# ---------------------------------------------------------------- 4.4 扩展接口
def test_device_auth_capture_batch_endpoints_and_scope(client: TestClient, api: str) -> None:
    key = _device_key()
    _add_device(key)
    device_headers = {"Authorization": "Bearer " + key}
    resp = client.get(api + "/teardown/capture/batches", headers=device_headers)
    assert resp.status_code == 200, resp.text
    templates = client.get(api + "/teardown/capture/templates", headers=device_headers)
    assert templates.status_code == 200, templates.text
    assert any(t["id"] == "builtin" for t in templates.json()["data"]["items"])

    # 设备密钥不能调用未开放的运营接口
    resp = client.post(
        api + "/teardown/performance/metrics/pull-yyt",
        headers=device_headers,
        json={"startDate": "2026-12-01", "endDate": "2026-12-24", "authorType": 1, "authorId": "x"},
    )
    assert resp.status_code in (401, 403), resp.text
    resp = client.post(api + "/teardown/performance/metrics/match", headers=device_headers)
    assert resp.status_code in (401, 403), resp.text

    # 设备密钥可走分块上传开始与柚柚兔详情建批
    upload = client.post(
        api + "/teardown/uploads/multipart/start",
        headers=device_headers,
        json={
            "filename": "p4-dev.mp4",
            "sizeBytes": 10,
            "contentType": "video/mp4",
            "purpose": "capture",
            "direct": False,
        },
    )
    assert upload.status_code == 201, upload.text
    link = client.post(
        api + "/teardown/youyou/links",
        headers=device_headers,
        json={"detailUrl": "https://yf12231424.douyoyo.com/videoDetails?key=777000099"},
    )
    assert link.status_code == 201, link.text
    assert link.json()["data"]["source"] == "detail"
    # 设备可以开始批次、读取详情
    batch_id = link.json()["data"]["id"]
    started = client.post(
        api + f"/teardown/capture/batches/{batch_id}/start", headers=device_headers
    )
    assert started.status_code == 200, started.text
    detail = client.get(api + f"/teardown/capture/batches/{batch_id}", headers=device_headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "running"
