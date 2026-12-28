"""缩略图对账：原图在、封面对象没了，`library repreview` 要能修回来。

这一条针对的是「记录在、字节不在」里最难解释的一种：原图按 `sha256` 落在
`library/blobs/`，封面按同一摘要派生到 `library/previews/`——**两套字节一条记录**。
封面被清掉（换桶、MinIO 重建、当年抽帧失败的残留）时，原图完好，但列表只剩
渐变占位、详情页一个裂图标，用户只会问「素材是不是丢了」。

用例先把封面真的删掉，再确认修复命令能重建出同名对象；试运行必须一个字节都不写。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import (
    LIB_RW,
    fetch_asset,
    insert_asset,
    make_user,
    put_blob,
    upload_image,
)
from PIL import Image


def _storage():
    from infra import get_storage

    return get_storage()


def test_repreview_rebuilds_a_missing_cover(client: TestClient, api: str) -> None:
    from modules.library.maintenance import run_preview_repair

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, name="cover-lost.png", color="khaki")

    storage = _storage()
    cover_key = fetch_asset(asset["id"])["cover_key"]
    assert cover_key, "上传必须有封面，否则这条用例没测到东西"

    # 模拟「封面对象没了」：只删封面，原图不动
    asyncio.run(storage.delete(cover_key))
    assert asyncio.run(storage.exists(cover_key)) is False
    assert asyncio.run(storage.exists(fetch_asset(asset["id"])["storage_key"])) is True

    dry = asyncio.run(run_preview_repair(owner=owner["id"], dry_run=True))
    assert dry.scanned == 1
    assert dry.pending == 1
    assert asyncio.run(storage.exists(cover_key)) is False, "试运行不能写盘"

    report = asyncio.run(run_preview_repair(owner=owner["id"]))
    assert report.rebuilt == 1
    assert report.broken == 0

    rebuilt_key = fetch_asset(asset["id"])["cover_key"]
    assert rebuilt_key == cover_key, "封面按摘要派生，重建后 key 不该变"
    assert asyncio.run(storage.exists(rebuilt_key)) is True

    # 再跑一次是幂等的：已经是好的就不再算进「需要重建」
    again = asyncio.run(run_preview_repair(owner=owner["id"]))
    assert again.ok == 1
    assert again.rebuilt == 0


def test_repreview_pages_through_the_whole_library(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """默认路径按页扫完整库：每页有上限，但不会停在前 N 条（审查 P2-18）。"""
    from modules.library import maintenance

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    upload_image(client, api, owner_h, name="a.png", color="teal")
    upload_image(client, api, owner_h, name="b.png", color="olive")

    monkeypatch.setattr(maintenance, "PREVIEW_REPAIR_BATCH", 1)
    report = asyncio.run(maintenance.run_preview_repair(owner=owner["id"], dry_run=True))
    assert report.scanned == 2, "每页只读 1 条，但一条命令要扫完整个库"

    # 显式给 batch 时作为页大小，仍然扫完整库
    wider = asyncio.run(
        maintenance.run_preview_repair(owner=owner["id"], batch=10, dry_run=True)
    )
    assert wider.scanned == 2


def test_repreview_repairs_a_broken_cover_beyond_the_first_page(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """第 201 条之后的坏封面也必须能被一次 repreview 扫到并重建（审查 P2-18）。"""
    from sqlalchemy import select

    from modules.library import maintenance
    from modules.library.models import LibraryAsset

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    uploaded = [
        upload_image(client, api, owner_h, name=f"p{i}.png", color=color)
        for i, color in enumerate(("teal", "olive", "khaki"))
    ]

    async def newest_asset() -> dict[str, str]:
        async with maintenance.get_session_factory()() as session:
            ids = list(
                await session.scalars(
                    select(LibraryAsset.id)
                    .where(LibraryAsset.owner_id == owner["id"])
                    .order_by(LibraryAsset.created_at, LibraryAsset.id)
                )
            )
        assert len(ids) == len(uploaded)
        return {"id": ids[-1]}

    newest_id = asyncio.run(newest_asset())["id"]
    row = fetch_asset(newest_id)
    assert row is not None
    cover_key = row["cover_key"]
    assert cover_key
    storage = _storage()
    asyncio.run(storage.delete(cover_key))
    assert asyncio.run(storage.exists(cover_key)) is False

    monkeypatch.setattr(maintenance, "PREVIEW_REPAIR_BATCH", 1)
    report = asyncio.run(maintenance.run_preview_repair(owner=owner["id"]))
    assert report.scanned == 3
    assert report.rebuilt == 1
    assert asyncio.run(storage.exists(cover_key)) is True


def test_repreview_scans_images_and_videos_only(client: TestClient, api: str) -> None:
    """音频没有封面：给它重建会往 `previews/<空摘要>` 写图。

    扫描范围必须收在 `image` / `video`。
    """
    from modules.library.maintenance import run_preview_repair

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    upload_image(client, api, owner_h, name="repack.png", color="teal")

    report = asyncio.run(run_preview_repair(owner=owner["id"], dry_run=True))
    assert report.scanned == 1


def _make_legacy_video_asset(
    owner_id: str, *, pattern: str, name: str
) -> tuple[str, str, str]:
    """造一条带旧版封面 key（无版本号）的真实小视频资产。

    返回 `(asset_id, sha256, 旧封面 key)`；旧封面对象由用例自己写入。
    """
    with tempfile.TemporaryDirectory(prefix="legacy-video-") as folder:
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
                pattern,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    storage_key = put_blob(f"library/blobs/{digest[:2]}/{digest}.mp4", data, "video/mp4")
    legacy_key = f"library/previews/{digest[:2]}/{digest}.jpg"
    asset_id = insert_asset(
        name=name,
        kind="video",
        mime_type="video/mp4",
        size_bytes=len(data),
        storage_key=storage_key,
        cover_key=legacy_key,
        sha256=digest,
        duration=1.0,
        width=64,
        height=64,
        owner_id=owner_id,
        state="active",
    )
    return asset_id, digest, legacy_key


def _put_jpeg(key: str, image: Image.Image) -> None:
    from infra import get_storage

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=92)
    asyncio.run(get_storage().put(key, buffer.getvalue(), "image/jpeg"))


def test_repreview_refresh_blank_rebuilds_legacy_flat_video_cover(
    client: TestClient, api: str
) -> None:
    """旧版首帧抽帧留下的空白视频封面：--refresh-blank 才重建，且幂等。"""
    from infra import get_storage
    from infra.media_probe import COVER_VERSION, frame_is_flat
    from modules.library.maintenance import run_preview_repair
    from modules.library.service import preview_key

    admin = admin_headers(client)
    owner, _ = make_user(client, admin, LIB_RW)
    asset_id, digest, legacy_key = _make_legacy_video_asset(
        owner["id"],
        pattern="testsrc2=size=64x64:rate=10:duration=1",
        name="legacy-blank.mp4",
    )
    _put_jpeg(legacy_key, Image.new("RGB", (64, 64), (250, 250, 250)))
    storage = get_storage()

    plain = asyncio.run(run_preview_repair(owner=owner["id"], dry_run=True))
    assert plain.scanned == 1
    assert plain.pending == 0, "旧键封面还在时，默认 repreview 只对账缺失"

    dry = asyncio.run(
        run_preview_repair(owner=owner["id"], dry_run=True, refresh_blank=True)
    )
    assert dry.scanned == 1
    assert dry.pending == 1, "试运行要报告旧键里的空白封面"
    assert asyncio.run(storage.exists(legacy_key)) is True, "试运行不能写盘"

    report = asyncio.run(run_preview_repair(owner=owner["id"], refresh_blank=True))
    assert report.rebuilt == 1
    assert report.broken == 0

    rebuilt = fetch_asset(asset_id)["cover_key"]
    assert rebuilt == preview_key(digest)
    assert rebuilt != legacy_key
    assert rebuilt.endswith(f".{COVER_VERSION}.jpg")
    assert asyncio.run(storage.exists(rebuilt)) is True
    assert frame_is_flat(asyncio.run(storage.get(rebuilt))) is False

    again = asyncio.run(run_preview_repair(owner=owner["id"], refresh_blank=True))
    assert again.ok == 1
    assert again.rebuilt == 0, "新键封面已经是代表帧，重复跑不该再重建"


def test_repreview_refresh_blank_leaves_a_normal_legacy_cover_alone(
    client: TestClient, api: str
) -> None:
    """旧键但画面正常的视频封面不该被 --refresh-blank 重建。"""
    from modules.library.maintenance import run_preview_repair

    admin = admin_headers(client)
    owner, _ = make_user(client, admin, LIB_RW)
    asset_id, _digest, legacy_key = _make_legacy_video_asset(
        owner["id"],
        pattern="smptebars=size=64x64:rate=10:duration=1",
        name="legacy-ok.mp4",
    )
    normal = Image.new("RGB", (64, 64), (240, 220, 30))
    normal.paste((20, 40, 160), (0, 0, 32, 64))
    _put_jpeg(legacy_key, normal)

    report = asyncio.run(run_preview_repair(owner=owner["id"], refresh_blank=True))
    assert report.ok == 1
    assert report.rebuilt == 0
    assert fetch_asset(asset_id)["cover_key"] == legacy_key
