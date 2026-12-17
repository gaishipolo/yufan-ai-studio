"""混剪模块限流：缩略图 / 预览流走独立媒体额度，不挤占普通接口的 120/min。

生产 2026-12-17 实测：素材墙一次渲染几十上百张封面，原来全部记在
`mixcut.api`（120/min）同一个桶里，超过后整页缩略图 429。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import jpeg_bytes, put_blob, upload_mixcut_video
from sqlalchemy import select, update

from modules.library.models import LibraryAsset

API = "/api/v1"


@pytest.fixture()
def budget(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """改 RATE_LIMIT_* 并清掉解析缓存；退出时还原。"""
    from core.config import settings
    from core.ratelimit import reset_rate_limits

    def apply(**fields: Any) -> None:
        for name, value in fields.items():
            monkeypatch.setattr(settings, name, value)
        reset_rate_limits()

    yield apply
    reset_rate_limits()


def _reference_with_cover(client: TestClient, headers: dict[str, str]) -> str:
    """造一条有真实封面的混剪视频引用，返回引用 id。"""
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAsset

    video = upload_mixcut_video(client, API, headers, name="rate-limit.mp4")
    cover_key = put_blob(
        "mixcut-tests/rate-limit-cover.jpg", jpeg_bytes("teal"), "image/jpeg"
    )

    async def attach_cover() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(LibraryAsset)
                .where(LibraryAsset.id == video["id"])
                .values(cover_key=cover_key)
            )
            await session.commit()

    asyncio.run(attach_cover())
    response = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [video["id"]], "categoryId": "cat_front", "tagIds": []},
        headers=headers,
    )
    assert response.status_code == 201, response.text

    async def find_reference() -> str:
        async with get_session_factory()() as session:
            reference_id = await session.scalar(
                select(MixcutAsset.id).where(MixcutAsset.library_asset_id == video["id"])
            )
        assert reference_id
        return str(reference_id)

    return asyncio.run(find_reference())


def _reset_counters() -> None:
    from infra import get_cache

    asyncio.run(get_cache().clear())


def test_thumbnails_do_not_spend_the_shared_mixcut_api_budget(
    client: TestClient, budget: Any
) -> None:
    """缩略图走独立的 mixcut.media 桶：素材墙连续取图不会把普通接口的额度打满。"""
    headers = admin_headers(client)
    ref_id = _reference_with_cover(client, headers)
    thumbnail = f"{API}/mixcut/assets/{ref_id}/thumbnail"
    # 基线之外的额度改小，让「混不混桶」在一次用例里就能看出来
    budget(rate_limit_overrides='{"mixcut.api": 3, "mixcut.media": 50}')
    _reset_counters()

    for _ in range(2):
        assert client.get(f"{API}/mixcut/limits", headers=headers).status_code == 200
    for _ in range(5):
        response = client.get(thumbnail, headers=headers)
        assert response.status_code == 200, response.text

    # 普通接口还剩第 3 次：缩略图若混在同一个桶里，这里早已 429
    assert client.get(f"{API}/mixcut/limits", headers=headers).status_code == 200
    blocked = client.get(f"{API}/mixcut/limits", headers=headers)
    assert blocked.status_code == 429
    assert blocked.json()["details"]["scope"] == "mixcut.api"


def test_media_bucket_has_its_own_ceiling_and_covers_stream(
    client: TestClient, budget: Any
) -> None:
    """媒体桶打满只限媒体读取（缩略图 / 预览流共桶），不影响普通接口。"""
    headers = admin_headers(client)
    ref_id = _reference_with_cover(client, headers)
    budget(rate_limit_overrides='{"mixcut.api": 100, "mixcut.media": 3}')
    _reset_counters()

    thumbnail = f"{API}/mixcut/assets/{ref_id}/thumbnail"
    for _ in range(3):
        assert client.get(thumbnail, headers=headers).status_code == 200

    blocked_thumb = client.get(thumbnail, headers=headers)
    assert blocked_thumb.status_code == 429
    assert blocked_thumb.json()["details"]["scope"] == "mixcut.media"

    # 预览流与缩略图共用一个媒体桶：此时也已 429，而不是去挤 mixcut.api
    stream = client.get(f"{API}/mixcut/assets/{ref_id}/stream", headers=headers)
    assert stream.status_code == 429
    assert stream.json()["details"]["scope"] == "mixcut.media"

    # 审片 / 成片播放（/cuts/{id}/video、/renders/{id}/video）同属媒体读取
    cut_video = client.get(f"{API}/mixcut/cuts/cut_missing/video", headers=headers)
    assert cut_video.status_code == 429
    assert cut_video.json()["details"]["scope"] == "mixcut.media"

    # 媒体桶满不影响普通业务接口
    assert client.get(f"{API}/mixcut/limits", headers=headers).status_code == 200
