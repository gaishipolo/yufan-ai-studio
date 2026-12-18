"""审片页缩略图：成片从视频抽帧并缓存，素材用混剪库引用缩略图。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user
from test_mixcut_review_fixes import (
    _add_images,
    _auto_config,
    _drop_storage,
    _make_small_video,
    _reference_id,
)

API = "/api/v1"


def test_cut_thumbnail_from_pending_video_and_pick_thumbnails(
    client: TestClient, tmp_path: Path
) -> None:
    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    admin = admin_headers(client)
    product, _ = _add_images(client, admin, 1)
    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "config": _auto_config(),
            "cutCount": 1,
            "productId": product,
            "submit": True,
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    cut = order["cuts"][0]
    render_id = str(cut["render"]["id"])
    key = f"mixcut/tmp/test/{render_id}-real.mp4"
    video = tmp_path / "small.mp4"
    _make_small_video(video)
    asyncio.run(get_storage().put_file(key, video, "video/mp4"))

    async def mark() -> None:
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "succeeded"
            render.progress = 100
            render.temp_key = key
            cut_row = await session.get(MixcutCut, cut["id"])
            assert cut_row is not None
            cut_row.status = "pending_review"
            order_row = await session.get(MixcutOrder, order["id"])
            assert order_row is not None
            order_row.status = "pending_review"
            await session.commit()

    asyncio.run(mark())
    try:
        detail = client.get(
            f"{API}/mixcut/orders/{order['id']}", headers=admin
        ).json()["data"]
        out_cut = detail["cuts"][0]
        assert out_cut["thumbnailUrl"] == (
            f"{API}/mixcut/cuts/{cut['id']}/thumbnail"
        )
        pick = out_cut["picks"][0]
        ref = _reference_id(client, admin, pick["assetId"])
        assert pick["thumbnailUrl"] == f"{API}/mixcut/assets/{ref}/thumbnail"

        # 测试里上传的素材不会真的跑 ffmpeg 生成封面：补上 cover_key 与文件
        cover_key = f"library/previews/test-{pick['assetId']}.jpg"
        cover_file = tmp_path / "cover.jpg"
        cover_file.write_bytes(b"\xff\xd8\xff\xd9")
        asyncio.run(get_storage().put_file(cover_key, cover_file, "image/jpeg"))

        async def ensure_cover() -> None:
            from modules.library.models import LibraryAsset

            async with get_session_factory()() as session:
                row = await session.get(LibraryAsset, pick["assetId"])
                assert row is not None
                row.cover_key = cover_key
                await session.commit()

        asyncio.run(ensure_cover())
        pick_thumb = client.get(pick["thumbnailUrl"], headers=admin)
        assert pick_thumb.status_code == 200, pick_thumb.text
        assert pick_thumb.headers["content-type"].startswith("image/jpeg")

        thumb = client.get(
            f"{API}/mixcut/cuts/{cut['id']}/thumbnail", headers=admin
        )
        assert thumb.status_code == 200, thumb.text
        assert thumb.headers["content-type"].startswith("image/jpeg")
        assert thumb.content[:2] == b"\xff\xd8"
        assert asyncio.run(
            get_storage().exists(f"mixcut/thumbs/{render_id}.jpg")
        )

        _other, other_headers = make_user(client, admin, ["mixcut:review"])
        denied = client.get(
            f"{API}/mixcut/cuts/{cut['id']}/thumbnail", headers=other_headers
        )
        assert denied.status_code == 403, denied.text
    finally:
        _drop_storage(key)
