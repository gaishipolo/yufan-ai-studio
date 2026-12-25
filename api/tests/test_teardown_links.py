"""T4.2 抖音分享链接解析/登记与链接条目补片。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import quote

from fastapi.testclient import TestClient
from sqlalchemy import delete

from db.session import get_session_factory
from modules.teardown.links import (
    is_douyin_url,
    parse_share_links,
)


def test_parse_share_links_extracts_douyin_and_rejects_others() -> None:
    text = "\n".join(
        [
            "7.41 复制打开抖音，看看【天火的作品】 https://v.douyin.com/abcXYZ/ 复制此链接",
            "https://www.douyin.com/video/741234567890?from=share。",
            "https://v.douyin.com/abcXYZ/ 重复链接应去重",
            "https://example.com/not-douyin",
            "这里没有链接",
            "https://douyin.com.evil.example/phish",
        ]
    )
    ok, bad = parse_share_links(text)
    assert [link.url for link in ok] == [
        "https://v.douyin.com/abcXYZ/",
        "https://www.douyin.com/video/741234567890?from=share",
    ]
    reasons = [item.reason for item in bad]
    assert any("不是抖音链接" in r and "example.com" in r for r in reasons)
    assert any(r == "没认出链接" for r in reasons)
    assert any("不是抖音链接" in r and "douyin.com.evil.example" in r for r in reasons)
    assert len(bad) == 3

    # 批内超过 20 条：只登记前 20 条，其余明确拒绝
    many = "\n".join(f"https://v.douyin.com/limit{n:02d}/" for n in range(23))
    ok_many, bad_many = parse_share_links(many)
    assert len(ok_many) == 20 and len(bad_many) == 3
    assert all("一次最多登记 20 条" in item.reason for item in bad_many)
    assert parse_share_links("   ") == ([], [])

    assert is_douyin_url("https://v.douyin.com/x/")
    assert is_douyin_url("https://www.iesdouyin.com/share/video/1/")
    assert is_douyin_url("http://m.douyin.com/share/video/1/")
    assert not is_douyin_url("https://douyin.com.evil.example/x")
    assert not is_douyin_url("ftp://v.douyin.com/x")
    assert not is_douyin_url("not-a-url")


def _make_mp4(tmp_path: Path) -> bytes:
    import subprocess

    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    path = tmp_path / "link-backfill.mp4"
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


def test_creative_links_register_dedupe_reject_and_backfill(
    client: TestClient, api: str, tmp_path: Path
) -> None:
    from modules.teardown.models import TeardownReport

    url_a = "https://v.douyin.com/td4linkaaa1/"
    url_b = "https://www.douyin.com/video/td4linkbbb2"
    text = "\n".join(
        [
            "7.41 复制打开抖音，看看【测试作品】 " + url_a + " 复制此链接",
            url_b,
            "https://example.com/other-platform",
            "这一行没有链接",
        ]
    )
    created_ids: list[str] = []
    try:
        resp = client.post(api + "/teardown/creative/links", json={"text": text})
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert [x["sourceUrl"] for x in data["created"]] == [url_a, url_b]
        assert data["already"] == []
        assert len(data["rejected"]) == 2
        assert any("不是抖音链接" in x["reason"] for x in data["rejected"])
        assert any(x["reason"] == "没认出链接" for x in data["rejected"])
        created_ids = [x["itemId"] for x in data["created"]]

        listed = client.get(api + "/teardown/creative/items").json()["data"]
        by_id = {item["id"]: item for item in listed}
        for item_id, url in zip(created_ids, [url_a, url_b], strict=True):
            item = by_id[item_id]
            assert item["origin"] == "link"
            assert item["sourceLabel"] == "链接"
            assert item["sourceUrl"] == url
            assert item["status"] == "pending"
            assert item["importStatus"] == "pending"
            assert item["videoUrl"] == ""
            assert item["durationSec"] == 0

        # 待补片的链接条目不能直接发起拆解
        blocked = client.post(
            api + f"/teardown/items/{created_ids[0]}/reports",
            json={"templateId": "builtin"},
        )
        assert blocked.status_code == 400
        assert "请先上传视频补片" in blocked.json()["message"]

        # 再次提交同一批链接：已存在的进 already，不重复建
        again = client.post(api + "/teardown/creative/links", json={"text": text})
        assert again.status_code == 201, again.text
        again_data = again.json()["data"]
        assert again_data["created"] == []
        assert {x["itemId"] for x in again_data["already"]} == set(created_ids)
        assert len(again_data["rejected"]) == 2

        # 粘贴任意文本长度下限校验
        empty = client.post(api + "/teardown/creative/links", json={"text": "   "})
        assert empty.status_code in (400, 422)

        # 上传视频补片：条目转为 ready，保留链接来源与分类字段
        video = _make_mp4(tmp_path)
        target = created_ids[0]
        backfilled = client.post(
            api + f"/teardown/creative/items/{target}/source",
            params={"title": "补片后的标题"},
            headers={
                "Content-Type": "video/mp4",
                "X-File-Name": quote("补片视频.mp4"),
            },
            content=video,
        )
        assert backfilled.status_code == 200, backfilled.text
        updated = backfilled.json()["data"]
        assert updated["id"] == target
        assert updated["title"] == "补片后的标题"
        assert updated["origin"] == "link"
        assert updated["sourceLabel"] == "链接"
        assert updated["sourceUrl"] == url_a
        assert updated["importStatus"] == "ready"
        assert updated["status"] == "analyzing"
        assert updated["reportCount"] == 1
        assert updated["latestReportStatus"] == "queued"
        assert updated["durationSec"] > 0
        assert updated["playbackStatus"] == "ready"
        assert updated["videoUrl"] != ""

        detail = client.get(api + f"/teardown/creative/items/{target}").json()["data"]
        assert detail["importStatus"] == "ready" and detail["durationSec"] > 0

        # 已补片的条目不能再次补片；另一条未补片的仍可补片（标题缺省用文件名）
        second = client.post(
            api + f"/teardown/creative/items/{target}/source",
            headers={"Content-Type": "video/mp4", "X-File-Name": quote("again.mp4")},
            content=video,
        )
        assert second.status_code == 400
        assert "只有待补片的链接条目" in second.json()["message"]

        other = created_ids[1]
        other_resp = client.post(
            api + f"/teardown/creative/items/{other}/source",
            headers={"Content-Type": "video/mp4", "X-File-Name": quote("第二段视频.mp4")},
            content=video,
        )
        assert other_resp.status_code == 200, other_resp.text
        other_data = other_resp.json()["data"]
        assert other_data["title"] == "第二段视频"
        assert other_data["importStatus"] == "ready"

        # 补片成功即自动发起拆解（队列只入队，不真正跑模型），无需再手动建报告
        detail = client.get(api + f"/teardown/creative/items/{target}").json()["data"]
        assert detail["reportCount"] == 1 and detail["latestReportStatus"] == "queued"
        duplicate_report = client.post(
            api + f"/teardown/items/{target}/reports",
            json={"templateId": "builtin"},
        )
        assert duplicate_report.status_code == 409, duplicate_report.text
    finally:

        async def cleanup_reports() -> None:
            async with get_session_factory()() as session:
                for item_id in created_ids:
                    await session.execute(
                        delete(TeardownReport).where(TeardownReport.item_id == item_id)
                    )
                await session.commit()

        asyncio.run(cleanup_reports())
        for item_id in created_ids:
            client.delete(api + f"/teardown/creative/items/{item_id}")
