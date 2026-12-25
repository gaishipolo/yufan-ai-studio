"""C4 浏览器采集：字段校验、设备配对/授权/撤销、采集入库与补片。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import imageio_ffmpeg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from core.exceptions import BadRequest
from db.base import utcnow
from db.session import get_session_factory
from modules.teardown.capture import (
    build_capture_meta,
    fingerprint_for_key,
    is_valid_device_key,
    normalize_capture_payload,
)
from modules.teardown.models import TeardownCaptureDevice, TeardownItem, TeardownReport


def _key() -> tuple[str, str]:
    key = secrets.token_hex(32)
    return key, fingerprint_for_key(key)


def _device_headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def test_normalize_capture_payload_whitelists_fields() -> None:
    for platform, page_url, video_id, kept in [
        (
            "douyin",
            "https://www.douyin.com/video/7412345678901234567",
            "7412345678901234567",
            "www.douyin.com/video/7412345678901234567",
        ),
        (
            "compass",
            "https://compass.jinritemai.com/detail?material_id=m-1&track=1",
            "m-1",
            "material_id=m-1",
        ),
        (
            "qianchuan",
            "https://qianchuan.jinritemai.com/creative?videoId=v-2&token=secret",
            "v-2",
            "videoId=v-2",
        ),
        (
            "oceanengine",
            "https://cc.oceanengine.com/creative?aweme_id=aw-3",
            "aw-3",
            "aweme_id=aw-3",
        ),
    ]:
        payload = normalize_capture_payload(
            {
                "platform": platform,
                "video_id": video_id,
                "page_url": page_url,
                "title": "  标题  ",
                "author": "作者",
                "metrics": {"likes": "12", "unknown": "x", "views": 345, "comments": True},
            }
        )
        assert payload.platform == platform
        assert payload.video_id == video_id
        assert payload.title == "标题"
        assert payload.metrics == {"likes": "12", "views": "345"}
        assert "track=1" not in payload.page_url and "token=secret" not in payload.page_url
        assert kept in payload.page_url

    compass_detail = normalize_capture_payload(
        {
            "platform": "compass",
            "video_id": "7700822380159077668",
            "page_url": (
                "https://compass.jinritemai.com/shop/chance/rank-video/detail"
                "?video_ref=k1.abc-dEF&video_shop_id=20063741&btm_show_id=x"
            ),
        }
    )
    assert compass_detail.page_url == (
        "https://compass.jinritemai.com/shop/chance/rank-video/detail"
        "?video_ref=k1.abc-dEF&video_shop_id=20063741"
    )

    douyin = normalize_capture_payload(
        {
            "platform": "douyin",
            "video_id": "7412345678901234567",
            "page_url": "https://www.douyin.com/video/7412345678901234567",
            "metrics": {"likes": "9"},
        }
    )
    assert douyin.aweme_id == "7412345678901234567"
    assert douyin.platform_label == "抖音视频"
    meta = build_capture_meta(douyin, device_id="d1", device_name="测试", browser="Chrome")
    assert meta["videoId"] == "7412345678901234567"
    assert meta["metrics"] == "点赞 9"
    assert '"platform":"douyin"' in meta["capture"]

    with pytest.raises(BadRequest):
        normalize_capture_payload(
            {"platform": "weibo", "video_id": "v1", "page_url": "https://weibo.com/1"}
        )
    with pytest.raises(BadRequest):
        normalize_capture_payload(
            {"platform": "douyin", "video_id": "v1", "page_url": "https://evil.example.com/1"}
        )
    with pytest.raises(BadRequest):
        normalize_capture_payload(
            {"platform": "douyin", "video_id": "bad id", "page_url": "https://www.douyin.com/v/1"}
        )

    key = secrets.token_hex(32)
    assert is_valid_device_key(key)
    assert len(fingerprint_for_key(key)) == 64
    assert fingerprint_for_key(key) == hashlib.sha256(key.encode()).hexdigest()
    assert not is_valid_device_key("short")


def _make_mp4(tmp_path: Path) -> bytes:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    path = tmp_path / "capture.mp4"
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


def _cleanup(item_ids: list[str], fingerprints: list[str]) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            if item_ids:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.item_id.in_(item_ids))
                )
                await session.execute(delete(TeardownItem).where(TeardownItem.id.in_(item_ids)))
            if fingerprints:
                await session.execute(
                    delete(TeardownCaptureDevice).where(
                        TeardownCaptureDevice.fingerprint.in_(fingerprints)
                    )
                )
            await session.commit()

    asyncio.run(run())


def test_capture_pairing_item_upload_and_revoke(
    client: TestClient, api: str, tmp_path: Path
) -> None:
    key, fingerprint = _key()
    item_ids: list[str] = []
    fingerprints = [fingerprint]
    try:
        # 1) 未登录的扩展发起配对申请；提交的只有指纹
        created = client.post(
            api + "/teardown/capture/devices/requests",
            json={"fingerprint": fingerprint, "name": "测试编辑器", "browser": "Edge 130"},
        )
        assert created.status_code == 201, created.text
        request_data = created.json()["data"]
        request_id = request_data["requestId"]
        assert request_data["status"] == "pending"

        # 未授权时 /me 返回 pending，采集接口拒绝
        me = client.get(api + "/teardown/capture/me", headers=_device_headers(key))
        assert me.status_code == 200, me.text
        assert me.json()["data"]["status"] == "pending"
        blocked = client.post(
            api + "/teardown/capture/items",
            headers=_device_headers(key),
            json={
                "platform": "douyin",
                "videoId": "7412345678901234567",
                "pageUrl": "https://www.douyin.com/video/7412345678901234567",
            },
        )
        assert blocked.status_code == 401

        # 2) 创意库登录用户批准配对
        detail = client.get(api + f"/teardown/capture/devices/requests/{request_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["data"]["fingerprint"] == fingerprint
        approved = client.post(
            api + f"/teardown/capture/devices/requests/{request_id}/approve"
        )
        assert approved.status_code == 200, approved.text
        device = approved.json()["data"]
        device_id = device["id"]
        assert device["status"] == "approved"

        me_ok = client.get(api + "/teardown/capture/me", headers=_device_headers(key))
        assert me_ok.status_code == 200, me_ok.text
        assert me_ok.json()["data"]["status"] == "approved"

        options = client.get(api + "/teardown/capture/options", headers=_device_headers(key))
        assert options.status_code == 200, options.text
        assert "products" in options.json()["data"]

        # 3) 登记采集条目：字段归一化、来源与指标入库
        payload: dict[str, Any] = {
            "platform": "douyin",
            "videoId": "7412345678901234567",
            "pageUrl": (
                "https://www.douyin.com/video/7412345678901234567"
                "?from=copy&modal_id=7412345678901234567"
            ),
            "title": "采集测试视频",
            "author": "作者甲",
            "metrics": {"likes": "12", "comments": "3", "rank": "5", "unknown": "x"},
        }
        resp = client.post(
            api + "/teardown/capture/items", headers=_device_headers(key), json=payload
        )
        assert resp.status_code == 200, resp.text
        item = resp.json()["data"]
        item_id = item["id"]
        item_ids.append(item_id)
        assert item["origin"] == "extension"
        assert item["sourceLabel"] == "浏览器采集"
        assert item["importStatus"] == "pending"
        assert item["status"] == "pending"
        assert item["sourceUrl"] == (
            "https://www.douyin.com/video/7412345678901234567"
            "?modal_id=7412345678901234567"
        )
        assert item["platform"] == "douyin"
        meta = item["sourceMeta"]
        assert meta["platform"] == "douyin"
        assert meta["videoId"] == "7412345678901234567"
        assert meta["metrics"] == "点赞 12 · 评论 3"
        assert meta["ranking"] == "榜单名次 5"
        snapshot = json.loads(meta["capture"])
        assert snapshot["metrics"] == {"likes": "12", "comments": "3", "rank": "5"}
        assert "unknown" not in snapshot["metrics"]

        # 同账号同平台同视频编号重复采集：不新建，刷新指标快照
        payload["metrics"] = {"likes": "99"}
        again = client.post(
            api + "/teardown/capture/items", headers=_device_headers(key), json=payload
        )
        assert again.status_code == 200, again.text
        again_item = again.json()["data"]
        assert again_item["id"] == item_id
        assert again_item["sourceMeta"]["metrics"] == "点赞 99"
        assert again_item["sourceMeta"]["ranking"] == ""
        listed = client.get(api + "/teardown/creative/items").json()["data"]
        assert sum(1 for x in listed if x["id"] == item_id) == 1

        # 未补片前不能拆解
        blocked_report = client.post(
            api + f"/teardown/items/{item_id}/reports", json={"templateId": "builtin"}
        )
        assert blocked_report.status_code == 400
        assert "采集条目还没有视频" in blocked_report.json()["message"]

        # 4) 上传采集视频补片（复用上传/转码链路）
        video = _make_mp4(tmp_path)
        uploaded = client.post(
            api + f"/teardown/capture/items/{item_id}/source",
            headers={
                **_device_headers(key),
                "Content-Type": "video/mp4",
                "X-File-Name": quote("采集视频.mp4"),
            },
            content=video,
        )
        assert uploaded.status_code == 200, uploaded.text
        ready = uploaded.json()["data"]
        assert ready["origin"] == "extension"
        assert ready["sourceLabel"] == "浏览器采集"
        assert ready["importStatus"] == "ready"
        assert ready["durationSec"] > 0
        assert ready["videoUrl"] != ""
        assert ready["title"] == "采集测试视频"

        # 补片完成即自动发起拆解，不需要手动点一键拆解
        assert ready["reportCount"] == 1
        assert ready["latestReportStatus"] == "queued"
        duplicate = client.post(
            api + f"/teardown/items/{item_id}/reports", json={"templateId": "builtin"}
        )
        assert duplicate.status_code == 409, duplicate.text

        # 5) 列表与撤销：撤销后设备立即失效
        devices = client.get(api + "/teardown/capture/devices")
        assert devices.status_code == 200, devices.text
        assert any(x["id"] == device_id for x in devices.json()["data"])
        revoked = client.delete(api + f"/teardown/capture/devices/{device_id}")
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["data"]["status"] == "revoked"
        me_revoked = client.get(api + "/teardown/capture/me", headers=_device_headers(key))
        assert me_revoked.status_code == 200
        assert me_revoked.json()["data"]["status"] == "revoked"
        after_revoke = client.post(
            api + "/teardown/capture/items",
            headers=_device_headers(key),
            json={
                "platform": "douyin",
                "videoId": "7412345678901234999",
                "pageUrl": "https://www.douyin.com/video/7412345678901234999",
            },
        )
        assert after_revoke.status_code == 401
    finally:
        _cleanup(item_ids, fingerprints)


def test_capture_request_reject_expiry_and_platform_hosts(client: TestClient, api: str) -> None:
    key_a, fp_a = _key()
    key_b, fp_b = _key()
    fingerprints = [fp_a, fp_b]
    try:
        created = client.post(
            api + "/teardown/capture/devices/requests",
            json={"fingerprint": fp_a, "name": "设备A", "browser": "Chrome"},
        )
        request_id = created.json()["data"]["requestId"]
        rejected = client.post(api + f"/teardown/capture/devices/requests/{request_id}/reject")
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["data"]["ok"] is True
        me = client.get(api + "/teardown/capture/me", headers=_device_headers(key_a))
        assert me.json()["data"]["status"] == "revoked"
        again = client.post(
            api + "/teardown/capture/devices/requests",
            json={"fingerprint": fp_a, "name": "设备A", "browser": "Chrome"},
        )
        assert again.status_code == 409

        # 过期申请不能批准；原 pending 行可被重新申请刷新
        created_b = client.post(
            api + "/teardown/capture/devices/requests",
            json={"fingerprint": fp_b, "name": "设备B", "browser": "Chrome"},
        )
        request_b = created_b.json()["data"]["requestId"]

        async def expire() -> None:
            async with get_session_factory()() as session:
                await session.execute(
                    update(TeardownCaptureDevice)
                    .where(TeardownCaptureDevice.id == request_b)
                    .values(expires_at=utcnow() - timedelta(minutes=1))
                )
                await session.commit()

        asyncio.run(expire())
        detail = client.get(api + f"/teardown/capture/devices/requests/{request_b}")
        assert detail.json()["data"]["status"] == "expired"
        expired_approve = client.post(
            api + f"/teardown/capture/devices/requests/{request_b}/approve"
        )
        assert expired_approve.status_code == 400
        refreshed = client.post(
            api + "/teardown/capture/devices/requests",
            json={"fingerprint": fp_b, "name": "设备B", "browser": "Edge"},
        )
        assert refreshed.status_code == 201
        detail2 = client.get(api + f"/teardown/capture/devices/requests/{request_b}")
        assert detail2.json()["data"]["status"] == "pending"

        # 平台与页面域名不匹配：服务端二次校验拒绝
        # 用已批准的设备测试（fp_b 批准后）
        client.post(api + f"/teardown/capture/devices/requests/{request_b}/approve")
        bad = client.post(
            api + "/teardown/capture/items",
            headers=_device_headers(key_b),
            json={
                "platform": "douyin",
                "videoId": "7412345678901234568",
                "pageUrl": "https://compass.jinritemai.com/detail?material_id=7412345678901234568",
            },
        )
        assert bad.status_code == 400
    finally:
        async def cleanup() -> None:
            async with get_session_factory()() as session:
                await session.execute(
                    delete(TeardownCaptureDevice).where(
                        TeardownCaptureDevice.fingerprint.in_(fingerprints)
                    )
                )
                await session.commit()

        asyncio.run(cleanup())
