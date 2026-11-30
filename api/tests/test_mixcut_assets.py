"""剪辑素材库 v1：加入、列表、改类别、移出，且不复制原片。"""

from __future__ import annotations

from fastapi.testclient import TestClient
from library_support import admin_headers, upload_image

API = "/api/v1"


def test_mixcut_assets_lifecycle(client: TestClient) -> None:
    headers = admin_headers(client)
    first = upload_image(client, API, headers, name="mixcut-a.png", color="red")
    second = upload_image(client, API, headers, name="mixcut-b.png", color="blue")

    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [first["id"], second["id"], first["id"]],
            "categoryId": "cat_front",
            "tagIds": [],
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    assert added.json()["data"] == {"added": 2, "skipped": 0}

    again = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [first["id"]], "categoryId": "cat_mid"},
        headers=headers,
    )
    assert again.status_code == 201, again.text
    assert again.json()["data"] == {"added": 0, "skipped": 1}

    listed = client.get(
        f"{API}/mixcut/assets",
        params={"categoryId": "cat_front", "page": 1, "pageSize": 10},
        headers=headers,
    )
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 2
    assert {item["libraryAssetId"] for item in page["items"]} == {first["id"], second["id"]}
    assert all(item["valid"] for item in page["items"])
    assert all(item["categoryId"] == "cat_front" for item in page["items"])

    patched = client.patch(
        f"{API}/mixcut/assets/{second['id']}",
        json={"categoryId": "cat_mid"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["categoryId"] == "cat_mid"

    remaining = client.get(
        f"{API}/mixcut/assets",
        params={"categoryId": "cat_front"},
        headers=headers,
    ).json()["data"]
    assert [item["libraryAssetId"] for item in remaining["items"]] == [first["id"]]

    removed = client.delete(f"{API}/mixcut/assets/{first['id']}", headers=headers)
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"] == {"removed": True}

    original = client.get(f"{API}/library/assets/{first['id']}", headers=headers)
    assert original.status_code == 200, "移出剪辑库不能删除素材库原片"


def test_mixcut_taxonomy_has_default_categories(client: TestClient) -> None:
    headers = admin_headers(client)
    response = client.get(f"{API}/mixcut/taxonomy", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert [item["id"] for item in data["categories"]] == ["cat_front", "cat_mid", "cat_back"]