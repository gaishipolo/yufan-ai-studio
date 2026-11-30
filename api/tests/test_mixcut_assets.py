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


def test_mixcut_taxonomy_bulk_and_invalid(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    category = client.post(
        f"{API}/mixcut/categories",
        json={"name": f"测试类别-{suffix}", "sortOrder": 9},
        headers=headers,
    )
    assert category.status_code == 201, category.text
    category_id = category.json()["data"]["id"]
    tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"测试标签-{suffix}", "sortOrder": 9},
        headers=headers,
    )
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]

    asset = upload_image(client, API, headers, name=f"mixcut-bulk-{suffix}.png")
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [asset["id"]], "categoryId": category_id},
        headers=headers,
    )
    assert added.status_code == 201, added.text

    tagged = client.post(
        f"{API}/mixcut/assets/bulk",
        json={
            "libraryAssetIds": [asset["id"]],
            "action": "addTags",
            "tagIds": [tag_id],
        },
        headers=headers,
    )
    assert tagged.status_code == 200, tagged.text
    assert tagged.json()["data"]["affected"] == 1

    filtered = client.get(
        f"{API}/mixcut/assets", params={"tagIds": [tag_id]}, headers=headers
    ).json()["data"]
    assert [item["libraryAssetId"] for item in filtered["items"]] == [asset["id"]]

    blocked = client.delete(f"{API}/mixcut/categories/{category_id}", headers=headers)
    assert blocked.status_code == 409, "被素材使用的类别不能删"

    trashed = client.delete(f"{API}/library/assets/{asset['id']}", headers=headers)
    assert trashed.status_code == 200, trashed.text
    invalid_items = client.get(
        f"{API}/mixcut/assets", params={"invalid": "true"}, headers=headers
    ).json()["data"]["items"]
    assert [item["libraryAssetId"] for item in invalid_items] == [asset["id"]]
    valid_items = client.get(
        f"{API}/mixcut/assets", params={"invalid": "false"}, headers=headers
    ).json()["data"]["items"]
    assert asset["id"] not in {item["libraryAssetId"] for item in valid_items}

    removed = client.delete(f"{API}/mixcut/assets/{asset['id']}", headers=headers)
    assert removed.status_code == 200, removed.text
    assert client.delete(f"{API}/mixcut/tags/{tag_id}", headers=headers).status_code == 200
    assert (
        client.delete(f"{API}/mixcut/categories/{category_id}", headers=headers).status_code == 200
    )


def test_mixcut_framework_crud_and_validation(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    config = {
        "segments": [
            {"key": "s1", "categoryId": "cat_front", "mode": "auto", "tagIds": []},
            {"key": "s2", "categoryId": "cat_back", "mode": "auto", "tagIds": []},
        ],
        "limits": {"assetMaxUsesPerOrder": 2},
    }
    created = client.post(
        f"{API}/mixcut/frameworks",
        json={"name": f"测试框架-{suffix}", "config": config},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    framework = created.json()["data"]
    assert [segment["key"] for segment in framework["config"]["segments"]] == ["s1", "s2"]

    listed = client.get(f"{API}/mixcut/frameworks", headers=headers).json()["data"]
    assert any(item["id"] == framework["id"] for item in listed)

    bad = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"坏框架-{suffix}",
            "config": {
                "segments": [{"key": "s1", "categoryId": "missing", "mode": "auto", "tagIds": []}]
            },
        },
        headers=headers,
    )
    assert bad.status_code == 400, bad.text

    patched = client.patch(
        f"{API}/mixcut/frameworks/{framework['id']}",
        json={"name": f"改名框架-{suffix}"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["name"] == f"改名框架-{suffix}"

    deleted = client.delete(f"{API}/mixcut/frameworks/{framework['id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text


def test_mixcut_framework_order_generation_and_shortage(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    colors = [f"#{uuid.uuid4().hex[:6]}" for _ in range(4)]
    assets = [
        upload_image(client, API, headers, name=f"mixcut-order-{suffix}-{i}.png", color=colors[i])
        for i in range(4)
    ]
    ids = [asset["id"] for asset in assets]
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": ids, "categoryId": "cat_front"},
        headers=headers,
    )
    assert added.status_code == 201, added.text

    config = {
        "segments": [
            {
                "key": "s1",
                "categoryId": "cat_front",
                "mode": "manual",
                "assetIds": ids[:2],
            },
            {
                "key": "s2",
                "categoryId": "cat_front",
                "mode": "manual",
                "assetIds": ids[2:],
            },
        ],
        "limits": {"assetMaxUsesPerOrder": 1},
    }
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={"name": f"下单框架-{suffix}", "config": config},
        headers=headers,
    ).json()["data"]

    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json={"frameworkId": framework["id"], "cutCount": 2, "scopeAssetIds": ids},
        headers=headers,
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 2
    seed = estimate.json()["data"]["previewSeed"]

    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "title": f"测试工单-{suffix}",
            "frameworkId": framework["id"],
            "cutCount": 2,
            "scopeAssetIds": ids,
            "previewSeed": seed,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    assert len(order["cuts"]) == 2
    assert all(len(cut["picks"]) == 2 for cut in order["cuts"])
    used = [pick["assetId"] for cut in order["cuts"] for pick in cut["picks"]]
    assert len(used) == len(set(used)), "上限 1 时同一素材不能在批次里重复"

    listed = client.get(f"{API}/mixcut/orders", headers=headers).json()["data"]
    assert any(item["id"] == order["id"] for item in listed)

    submitted = client.post(f"{API}/mixcut/orders/{order['id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    submitted_order = submitted.json()["data"]
    assert submitted_order["status"] == "rendering"
    assert all(cut["render"]["status"] == "queued" for cut in submitted_order["cuts"])
    render_id = submitted_order["cuts"][0]["render"]["id"]
    assert client.get(f"{API}/mixcut/renders/{render_id}/video", headers=headers).status_code == 404

    not_reviewable = client.post(
        f"{API}/mixcut/cuts/{submitted_order['cuts'][0]['id']}/review",
        json={"decision": "approve"},
        headers=headers,
    )
    assert not_reviewable.status_code == 409
    assert client.get(f"{API}/mixcut/review/orders", headers=headers).json()["data"] == []

    tight = {
        "segments": [
            {"key": f"s{i}", "categoryId": "cat_front", "mode": "manual", "assetIds": [ids[i]]}
            for i in range(3)
        ],
        "limits": {"assetMaxUsesPerOrder": 1},
    }
    tight_framework = client.post(
        f"{API}/mixcut/frameworks",
        json={"name": f"缺口框架-{suffix}", "config": tight},
        headers=headers,
    ).json()["data"]
    shortage = client.post(
        f"{API}/mixcut/orders",
        json={"frameworkId": tight_framework["id"], "cutCount": 2, "scopeAssetIds": ids[:3]},
        headers=headers,
    )
    assert shortage.status_code == 409, shortage.text
    assert shortage.json()["details"]["maxCuts"] == 1


def test_mixcut_permissions_gate_actions(client: TestClient) -> None:
    from library_support import make_user

    admin = admin_headers(client)
    _, user_headers = make_user(client, admin, ["mixcut:asset:read"])

    assert client.get(f"{API}/mixcut/taxonomy", headers=user_headers).status_code == 200
    forbidden = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": ["nope"], "categoryId": "cat_front"},
        headers=user_headers,
    )
    assert forbidden.status_code == 403
    assert client.get(f"{API}/mixcut/orders", headers=user_headers).status_code == 403
