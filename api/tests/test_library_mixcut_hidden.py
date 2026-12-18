"""全局资产库隐藏混剪成片：列表、分面、标签计数、选择器、回收站都不露出。"""

from __future__ import annotations

import asyncio

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import insert_asset


def _facets(client: TestClient, api: str, headers: dict[str, str]) -> dict:
    response = client.get(f"{api}/library/facets", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_general_library_hides_mixcut_cuts_everywhere(
    client: TestClient, api: str
) -> None:
    admin = admin_headers(client)
    mark = suffix()
    tag_resp = client.post(
        f"{api}/library/tags", json={"name": f"隐藏-{mark}"}, headers=admin
    )
    assert tag_resp.status_code == 201, tag_resp.text
    tag_id = tag_resp.json()["data"]["id"]

    before = _facets(client, api, admin)
    name = f"mixcut-hidden-{mark}.mp4"
    asset_id = insert_asset(
        name=name,
        kind="video",
        origin="mixcut",
        mime_type="video/mp4",
        owner_id="u_001",
        state="active",
        storage_key=f"library/blobs/mixcut-hidden-{mark}.mp4",
        size_bytes=10,
    )
    tagged = client.post(
        f"{api}/library/assets/bulk",
        json={"ids": [asset_id], "action": "addTag", "payload": {"tagIds": [tag_id]}},
        headers=admin,
    )
    assert tagged.status_code == 200, tagged.text
    assert tagged.json()["data"]["succeeded"] == 1

    # 分面角标不被隐藏资产撑大
    assert _facets(client, api, admin) == before

    listed = client.get(
        f"{api}/library/assets", params={"keyword": name}, headers=admin
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 0
    assert listed.json()["data"]["items"] == []

    selection = client.get(
        f"{api}/library/selection", params={"keyword": name}, headers=admin
    )
    assert selection.status_code == 200, selection.text
    assert selection.json()["data"]["total"] == 0

    tags = client.get(f"{api}/library/tags", headers=admin)
    assert tags.status_code == 200, tags.text
    mine = [item for item in tags.json()["data"] if item["id"] == tag_id]
    assert mine and mine[0]["assetCount"] == 0

    # 进入回收站后同样不出现在全局回收站，trash 角标也不变
    from db.session import get_session_factory
    from modules.library.models import LibraryAsset

    async def trash() -> None:
        async with get_session_factory()() as session:
            row = await session.get(LibraryAsset, asset_id)
            assert row is not None
            row.state = "trash"
            await session.commit()

    asyncio.run(trash())
    trashed = client.get(
        f"{api}/library/assets",
        params={"state": "trash", "keyword": name},
        headers=admin,
    )
    assert trashed.status_code == 200, trashed.text
    assert trashed.json()["data"]["total"] == 0
    after = _facets(client, api, admin)
    assert after["trash"] == before["trash"]
    assert after["all"] == before["all"]
