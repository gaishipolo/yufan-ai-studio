"""剪辑素材库：引用行（reference row）的加入、读取、列表、重复引用与移出。

接口和前端只认引用 id；`libraryAssetId` 只用来打开素材库原片深链。
"""

from __future__ import annotations

import asyncio
from typing import Any, cast

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import upload_image as upload_library_image
from library_support import upload_mixcut_video as upload_image

from modules.mixcut.errors import MixcutFolderMoveInvalid
from modules.mixcut.service import MixcutAssetService

API = "/api/v1"


def _references(client: TestClient, headers: dict[str, str], **params: object) -> list[dict]:
    response = client.get(f"{API}/mixcut/assets", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


def _create_product(client: TestClient, headers: dict[str, str], name: str) -> str:
    response = client.post(f"{API}/mixcut/products", json={"name": name}, headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _create_folder(
    client: TestClient, headers: dict[str, str], product_id: str, name: str
) -> str:
    response = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "name": name},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _add_reference(
    client: TestClient,
    headers: dict[str, str],
    library_asset_id: str,
    *,
    category_id: str = "cat_front",
    tag_ids: list[str] | None = None,
    product_id: str = "",
    folder_id: str = "",
) -> dict:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [library_asset_id],
            "categoryId": category_id,
            "tagIds": tag_ids or [],
            "productId": product_id,
            "folderId": folder_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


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
    # 请求里重复的原片 id 只建一条引用
    assert added.json()["data"] == {"added": 2, "skipped": 1}

    # 只数「未归属产品」的引用：同一会话里别的用例会往 cat_front 里加产品内素材，
    # 这里的 total 断言不能依赖文件执行顺序。
    listed = client.get(
        f"{API}/mixcut/assets",
        params={
            "categoryId": "cat_front",
            "unassignedProduct": True,
            "page": 1,
            "pageSize": 10,
        },
        headers=headers,
    )
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 2
    assert {item["libraryAssetId"] for item in page["items"]} == {first["id"], second["id"]}
    assert all(item["id"] for item in page["items"]), "每条引用都要有稳定的引用 id"
    assert all(item["productId"] == "" and item["folderId"] == "" for item in page["items"])
    assert all(item["valid"] for item in page["items"])
    assert all(item["categoryId"] == "cat_front" for item in page["items"])

    reference = next(item for item in page["items"] if item["libraryAssetId"] == second["id"])
    patched = client.patch(
        f"{API}/mixcut/assets/{reference['id']}",
        json={"categoryId": "cat_mid"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["categoryId"] == "cat_mid"

    remaining = client.get(
        f"{API}/mixcut/assets",
        params={"categoryId": "cat_front", "unassignedProduct": True},
        headers=headers,
    ).json()["data"]
    assert [item["libraryAssetId"] for item in remaining["items"]] == [first["id"]]

    removed = client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"] == {"removed": True}

    original = client.get(f"{API}/library/assets/{first['id']}", headers=headers)
    assert original.status_code == 200, "移出剪辑库不能删除素材库原片"


def test_mixcut_rejects_non_video_assets(client: TestClient) -> None:
    """剪辑素材库只收视频：图片/音频/文本在加入接口就被拒，不等到渲染才失败。"""
    headers = admin_headers(client)
    image = upload_library_image(
        client, API, headers, name="mixcut-not-video.png", color="red"
    )

    response = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [image["id"]], "categoryId": "cat_front"},
        headers=headers,
    )

    assert response.status_code == 422, response.text
    assert response.json()["details"]["assetIds"] == [image["id"]]


def test_mixcut_reference_detail_and_duplicates(client: TestClient) -> None:
    """同一原片可以有多条引用：**不同位置**各一条，标签与类别各归各的。

    同一产品同一文件夹内同一原片唯一（03 加的唯一约束），所以这里用两个产品
    放两条引用；同位置再来一次会跳过而不是报 500。
    """
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_a = _create_product(client, headers, f"引用A-{suffix}")
    product_b = _create_product(client, headers, f"引用B-{suffix}")
    asset = upload_image(client, API, headers, name="mixcut-dup.png", color="green")

    first = _add_reference(
        client, headers, asset["id"], category_id="cat_front", product_id=product_a
    )
    second = _add_reference(
        client, headers, asset["id"], category_id="cat_back", product_id=product_b
    )
    assert (first["added"], second["added"]) == (1, 1)

    refs = _references(client, headers, libraryAssetId=asset["id"])
    assert len(refs) == 2, "同一原片的两条引用都要在列表里"
    assert {item["categoryId"] for item in refs} == {"cat_front", "cat_back"}
    assert len({item["id"] for item in refs}) == 2
    assert {item["productId"] for item in refs} == {product_a, product_b}

    # 同一产品+同一文件夹内再来一条：跳过，不产生重复卡片
    duplicate = _add_reference(
        client, headers, asset["id"], category_id="cat_mid", product_id=product_a
    )
    assert duplicate == {"added": 0, "skipped": 1}
    assert len(_references(client, headers, libraryAssetId=asset["id"])) == 2

    target = next(item for item in refs if item["categoryId"] == "cat_back")
    detail = client.get(f"{API}/mixcut/assets/{target['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["id"] == target["id"]
    assert detail.json()["data"]["libraryAssetId"] == asset["id"]
    assert client.get(f"{API}/mixcut/assets/missing", headers=headers).status_code == 404

    # 删一条引用不影响另一条，也不影响原片
    assert client.delete(f"{API}/mixcut/assets/{target['id']}", headers=headers).status_code == 200
    left = _references(client, headers, libraryAssetId=asset["id"])
    assert [item["id"] for item in left] == [
        next(item["id"] for item in refs if item["categoryId"] == "cat_front")
    ]
    assert client.get(f"{API}/library/assets/{asset['id']}", headers=headers).status_code == 200


def test_mixcut_projection_follows_the_original_not_the_reference(client: TestClient) -> None:
    """原片失效时每条引用都显示失效；投影按原片维护，删一条引用不连累另一条。"""
    import asyncio
    import uuid

    from sqlalchemy import func, select

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAssetProjection

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product = _create_product(client, headers, f"投影-{suffix}")
    front_folder = _create_folder(client, headers, product, "前段")
    back_folder = _create_folder(client, headers, product, "后段")
    asset = upload_image(client, API, headers, name="mixcut-projection.png", color="purple")
    for category, folder_id in (("cat_front", front_folder), ("cat_back", back_folder)):
        _add_reference(
            client,
            headers,
            asset["id"],
            category_id=category,
            product_id=product,
            folder_id=folder_id,
        )

    refs = _references(client, headers, libraryAssetId=asset["id"])
    assert len(refs) == 2
    name = refs[0]["name"]

    async def projection_count() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count()).where(
                        MixcutAssetProjection.library_asset_id == asset["id"]
                    )
                )
                or 0
            )

    assert asyncio.run(projection_count()) == 1, "投影按原片维护，两条引用共用一行"

    trashed = client.delete(f"{API}/library/assets/{asset['id']}", headers=headers)
    assert trashed.status_code == 200, trashed.text
    stale = _references(client, headers, libraryAssetId=asset["id"])
    assert [item["valid"] for item in stale] == [False, False], "原片失效时每条引用都要显示失效"

    # 删掉其中一条引用：另一条还在，投影不能跟着删（否则名称/封面直接没了）
    assert client.delete(f"{API}/mixcut/assets/{refs[0]['id']}", headers=headers).status_code == 200
    survivor = _references(client, headers, libraryAssetId=asset["id"])
    assert [item["id"] for item in survivor] == [refs[1]["id"]]
    assert survivor[0]["valid"] is False
    assert survivor[0]["name"] == name
    assert asyncio.run(projection_count()) == 1

    # 最后一条引用也删掉：投影才清理
    assert client.delete(f"{API}/mixcut/assets/{refs[1]['id']}", headers=headers).status_code == 200
    assert asyncio.run(projection_count()) == 0


def test_mixcut_duplicate_reference_candidates_stay_per_category(client: TestClient) -> None:
    """同一原片在前段/后段各一条引用：两个类别的段候选都能拿到它，标签不互相污染。

    候选按「引用自己的类别 + 标签」过滤（而不是「该原片任意一条引用的类别 + 全部
    标签」）：否则前段引用与后段引用会互相吞并，出现「素材明明加了却选不到」或
    「前段候选带着后段标签」。
    """
    headers = admin_headers(client)

    import uuid

    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"候选产品-{suffix}", "sortOrder": 0},
        headers=headers,
    ).json()["data"]
    front_tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"前段标签-{suffix}", "sortOrder": 50, "categoryId": "cat_front"},
        headers=headers,
    ).json()["data"]
    back_tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"后段标签-{suffix}", "sortOrder": 51, "categoryId": "cat_back"},
        headers=headers,
    ).json()["data"]
    asset = upload_image(
        client, API, headers, name=f"mixcut-dup-cand-{suffix}.png", color=f"#{suffix[:6]}"
    )
    product_id = product["id"]
    front_folder = _create_folder(client, headers, product_id, "前段")
    back_folder = _create_folder(client, headers, product_id, "后段")
    for category, tag, folder_id in (
        ("cat_front", front_tag["id"], front_folder),
        ("cat_back", back_tag["id"], back_folder),
    ):
        _add_reference(
            client,
            headers,
            asset["id"],
            category_id=category,
            tag_ids=[tag],
            product_id=product_id,
            folder_id=folder_id,
        )

    def estimate(category_id: str, tag_ids: list[str]) -> dict:
        response = client.post(
            f"{API}/mixcut/orders/estimate",
            json={
                "productId": product["id"],
                "config": {
                    "segments": [
                        {
                            "key": "s1",
                            "categoryId": category_id,
                            "tagIds": tag_ids,
                        }
                    ]
                },
                "cutCount": 1,
            },
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    assert estimate("cat_front", [])["maxCuts"] == 1, "前段候选要能拿到这条原片"
    assert estimate("cat_back", [])["maxCuts"] == 1, "后段候选也要能拿到同一条原片"
    polluted = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product["id"],
            "config": {
                "segments": [
                    {
                        "key": "s1",
                        "categoryId": "cat_front",
                        "tagIds": [back_tag["id"]],
                    }
                ]
            },
            "cutCount": 1,
        },
        headers=headers,
    )
    assert polluted.status_code == 400, "后段标签不能用于前段范围"
    assert polluted.json()["details"]["tagIds"] == [back_tag["id"]]


def test_mixcut_bulk_remove_cleans_orphan_projection(client: TestClient) -> None:
    """批量删掉同一原片的最后一条引用时，投影也要清理（单删之外的另一条路径）。"""
    import asyncio
    import uuid

    from sqlalchemy import func, select

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAssetProjection

    headers = admin_headers(client)
    asset = upload_image(
        client,
        API,
        headers,
        name=f"mixcut-bulk-orphan-{uuid.uuid4().hex[:8]}.png",
        color=f"#{uuid.uuid4().hex[:6]}",
    )
    product = _create_product(client, headers, f"批量孤儿-{uuid.uuid4().hex[:8]}")
    first_folder = _create_folder(client, headers, product, "一")
    second_folder = _create_folder(client, headers, product, "二")
    for category, folder_id in (("cat_front", first_folder), ("cat_back", second_folder)):
        _add_reference(
            client,
            headers,
            asset["id"],
            category_id=category,
            product_id=product,
            folder_id=folder_id,
        )
    ref_ids = [row["id"] for row in _references(client, headers, libraryAssetId=asset["id"])]
    assert len(ref_ids) == 2

    def projection_count() -> int:
        async def run() -> int:
            async with get_session_factory()() as session:
                return int(
                    await session.scalar(
                        select(func.count()).where(
                            MixcutAssetProjection.library_asset_id == asset["id"]
                        )
                    )
                    or 0
                )

        return asyncio.run(run())

    assert projection_count() == 1

    partial = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [ref_ids[0]], "action": "remove"},
        headers=headers,
    )
    assert partial.status_code == 200, partial.text
    assert partial.json()["data"]["affected"] == 1
    assert projection_count() == 1, "还有引用时投影不能删"

    final = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [ref_ids[1]], "action": "remove"},
        headers=headers,
    )
    assert final.status_code == 200, final.text
    assert final.json()["data"]["affected"] == 1
    assert projection_count() == 0, "最后一条引用被批量删除后，投影要清理"


def test_mixcut_bulk_rejects_missing_reference(client: TestClient) -> None:
    """批量里出现不存在的引用 id：整批 404，并把缺失 id 带回来。"""
    headers = admin_headers(client)
    response = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": ["missing-ref"], "action": "remove"},
        headers=headers,
    )
    assert response.status_code == 404, response.text
    assert "missing-ref" in response.text


def test_mixcut_bulk_set_category_without_category_is_422(client: TestClient) -> None:
    """setCategory 没给类别是「请求不合法」，不是「类别不存在」的 404。"""
    import uuid

    headers = admin_headers(client)
    original = upload_image(
        client,
        API,
        headers,
        name=f"bulk-empty-{uuid.uuid4().hex[:8]}.png",
        # 颜色也要唯一：素材库按内容去重，同色会复用别人的原片，污染它的引用列表。
        color=f"#{uuid.uuid4().hex[:6]}",
    )
    _add_reference(client, headers, original["id"], category_id="cat_front")
    reference_id = _references(client, headers, libraryAssetId=original["id"])[0]["id"]
    response = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [reference_id], "action": "setCategory", "categoryId": ""},
        headers=headers,
    )
    assert response.status_code == 422, response.text


def test_mixcut_assets_require_category_and_known_location(client: TestClient) -> None:
    headers = admin_headers(client)
    asset = upload_image(client, API, headers, name="mixcut-location.png", color="orange")

    # 不传类别 = 暂不分类：允许入库，但不能再带标签。
    no_category = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [asset["id"]]},
        headers=headers,
    )
    assert no_category.status_code == 201, no_category.text
    unclassified = _references(client, headers, libraryAssetId=asset["id"])
    assert [item["categoryId"] for item in unclassified] == [None]
    assert unclassified[0]["tagIds"] == []

    tags_without_category = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "tagIds": ["tag-whatever"],
            "productId": "another-product",
        },
        headers=headers,
    )
    assert tags_without_category.status_code == 422, "未分类素材不能带标签"
    assert tags_without_category.json()["code"] == 42295  # mixcut 的标签/类别不匹配
    assert "未分类" in tags_without_category.json()["message"]

    unknown_product = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "productId": "no-such-product",
        },
        headers=headers,
    )
    assert unknown_product.status_code == 422, unknown_product.text

    folder_without_product = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "folderId": "loose-folder",
        },
        headers=headers,
    )
    assert folder_without_product.status_code == 422, folder_without_product.text

    for reference in unclassified:
        client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)


def test_mixcut_unclassified_assets_are_filterable_and_counted(client: TestClient) -> None:
    """未分类是独立维度：列表能单独筛出来，类别统计与范围汇总都带上它的条数。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_id = _create_product(client, headers, f"未分类产品-{suffix}")
    folder_id = _create_folder(client, headers, product_id, "未分类目录")
    classified = upload_image(
        client, API, headers, name=f"unclassified-a-{suffix}.png", color="red"
    )
    pending = upload_image(
        client, API, headers, name=f"unclassified-b-{suffix}.png", color="blue"
    )
    outside = upload_image(
        client, API, headers, name=f"unclassified-c-{suffix}.png", color="green"
    )
    _add_reference(
        client,
        headers,
        classified["id"],
        category_id="cat_front",
        product_id=product_id,
        folder_id=folder_id,
    )

    before_summary = client.get(f"{API}/mixcut/assets/summary", headers=headers).json()["data"]
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [pending["id"]],
            "productId": product_id,
            "folderId": folder_id,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    # 另一个产品的未分类素材：不能混进本产品的筛选与计数
    assert client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [outside["id"]]},
        headers=headers,
    ).status_code == 201

    scoped = _references(
        client, headers, productId=product_id, unclassified="true", pageSize=100
    )
    assert [item["libraryAssetId"] for item in scoped] == [pending["id"]]
    assert scoped[0]["categoryId"] is None and scoped[0]["tagIds"] == []

    # 传了 categoryId 也以未分类为准：两者互斥，未分类不落到任何具体类别。
    ignored = _references(
        client,
        headers,
        productId=product_id,
        unclassified="true",
        categoryId="cat_front",
        pageSize=100,
    )
    assert [item["libraryAssetId"] for item in ignored] == [pending["id"]]

    taxonomy = client.get(
        f"{API}/mixcut/taxonomy",
        params={"productId": product_id, "invalid": "false"},
        headers=headers,
    ).json()["data"]
    assert taxonomy["unclassified"] == 1
    assert sum(item["assetCount"] for item in taxonomy["categories"]) == 1

    summary = client.get(f"{API}/mixcut/assets/summary", headers=headers).json()["data"]
    assert summary["unclassified"] == before_summary["unclassified"] + 2

    # 手动补类别后就不再是未分类，也不出现在未分类筛选里
    patched = client.patch(
        f"{API}/mixcut/assets/{scoped[0]['id']}",
        json={"categoryId": "cat_mid"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["categoryId"] == "cat_mid"
    assert (
        _references(client, headers, productId=product_id, unclassified="true") == []
    )

    for asset_id in (classified["id"], pending["id"], outside["id"]):
        for reference in _references(client, headers, libraryAssetId=asset_id):
            client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)
    client.delete(f"{API}/mixcut/folders/{folder_id}", headers=headers)
    client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)


def test_mixcut_products_and_folders_are_readable(client: TestClient) -> None:
    """产品墙和目录树的数据源：只读列表带引用数，空库返回空数组。"""
    import asyncio

    from sqlalchemy import update

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAssetProjection, MixcutFolder, MixcutProduct

    headers = admin_headers(client)
    assert client.get(f"{API}/mixcut/products", headers=headers).status_code == 200

    product = MixcutProduct(id="prod_demo", name="演示产品", sort_order=1, archived=False)
    folder = MixcutFolder(
        id="fold_demo", product_id="prod_demo", parent_id="", name="目录 A", sort_order=1
    )

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(product)
            session.add(folder)
            await session.commit()

    asyncio.run(seed())

    products = client.get(f"{API}/mixcut/products", headers=headers).json()["data"]
    demo = next(item for item in products if item["id"] == "prod_demo")
    assert (demo["name"], demo["folderCount"], demo["archived"]) == ("演示产品", 1, False)
    assert demo["createdAt"]

    folders = client.get(
        f"{API}/mixcut/folders", params={"productId": "prod_demo"}, headers=headers
    ).json()["data"]
    assert [(item["id"], item["parentId"], item["name"]) for item in folders] == [
        ("fold_demo", "", "目录 A")
    ]

    asset = upload_image(client, API, headers, name="mixcut-product.png", color="teal")
    placed = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "productId": "prod_demo",
            "folderId": "fold_demo",
        },
        headers=headers,
    )
    assert placed.status_code == 201, placed.text

    placed_refs = _references(client, headers, productId="prod_demo", folderId="fold_demo")
    assert [item["libraryAssetId"] for item in placed_refs] == [asset["id"]]
    assert placed_refs[0]["productId"] == "prod_demo"
    assert placed_refs[0]["folderId"] == "fold_demo"

    # 产品卡预览：把这条引用改成「有封面的有效视频」，列表要带缩略图与统计。
    async def promote_preview() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(MixcutAssetProjection)
                .where(MixcutAssetProjection.library_asset_id == asset["id"])
                .values(
                    kind="video",
                    has_cover=True,
                    valid=True,
                    duration_sec=8,
                    library_state="active",
                )
            )
            await session.commit()

    asyncio.run(promote_preview())
    demo = next(
        item
        for item in client.get(f"{API}/mixcut/products", headers=headers).json()["data"]
        if item["id"] == "prod_demo"
    )
    assert (demo["assetCount"], demo["folderCount"]) == (1, 1)
    assert (demo["videoCount"], demo["imageCount"]) == (1, 0)
    assert demo["totalDurationSec"] == 8
    assert demo["updatedAt"]
    assert len(demo["previewAssets"]) == 1
    preview = demo["previewAssets"][0]
    assert preview["referenceId"] == placed_refs[0]["id"]
    assert preview["durationSec"] == 8
    assert preview["coverUrl"].endswith(f"/mixcut/assets/{placed_refs[0]['id']}/thumbnail")

    # 「未归属 / 未归档」视图：有产品或有文件夹的引用不出现在这两个视图里
    unassigned = _references(client, headers, unassignedProduct=True, pageSize=100)
    assert all(item["productId"] == "" for item in unassigned)
    assert asset["id"] not in {item["libraryAssetId"] for item in unassigned}
    unfiled = _references(client, headers, unfiled=True, pageSize=100)
    assert all(item["folderId"] == "" for item in unfiled)
    assert asset["id"] not in {item["libraryAssetId"] for item in unfiled}

    products_after = client.get(f"{API}/mixcut/products", headers=headers).json()["data"]
    assert next(item for item in products_after if item["id"] == "prod_demo")["assetCount"] == 1
    folders_after = client.get(
        f"{API}/mixcut/folders", params={"productId": "prod_demo"}, headers=headers
    ).json()["data"]
    assert folders_after[0]["assetCount"] == 1


def test_mixcut_folder_counts_include_descendants(client: TestClient) -> None:
    """父目录的素材数包含所有子目录，而不是只算直属引用。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_id = _create_product(client, headers, f"树计数产品-{suffix}")
    root = _create_folder(client, headers, product_id, "根")
    child = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": root, "name": "子"},
        headers=headers,
    ).json()["data"]["id"]
    grandchild = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": child, "name": "孙"},
        headers=headers,
    ).json()["data"]["id"]

    for index, folder_id in enumerate((root, child, grandchild)):
        asset = upload_image(
            client,
            API,
            headers,
            name=f"folder-count-{suffix}-{index}.png",
            color=f"#{suffix[:6]}",
        )
        _add_reference(
            client,
            headers,
            asset["id"],
            product_id=product_id,
            folder_id=folder_id,
        )

    folders = client.get(
        f"{API}/mixcut/folders", params={"productId": product_id}, headers=headers
    ).json()["data"]
    counts = {item["id"]: item["assetCount"] for item in folders}
    assert counts == {root: 3, child: 2, grandchild: 1}

    for reference in _references(client, headers, productId=product_id, pageSize=100):
        client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)
    for folder_id in (grandchild, child, root):
        client.delete(f"{API}/mixcut/folders/{folder_id}", headers=headers)
    client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)


def test_mixcut_asset_list_sorts_by_name_and_created(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_id = _create_product(client, headers, f"排序产品-{suffix}")
    for name, color in ((f"z-{suffix}.png", "black"), (f"a-{suffix}.png", "white")):
        asset = upload_image(client, API, headers, name=name, color=color)
        _add_reference(client, headers, asset["id"], product_id=product_id)

    def names(sort: str) -> list[str]:
        response = client.get(
            f"{API}/mixcut/assets",
            params={"productId": product_id, "sort": sort, "pageSize": 100},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return [item["name"] for item in response.json()["data"]["items"]]

    assert names("name") == [f"a-{suffix}.png", f"z-{suffix}.png"]
    assert names("createdAt") == [f"z-{suffix}.png", f"a-{suffix}.png"]
    assert (
        client.get(
            f"{API}/mixcut/assets",
            params={"productId": product_id, "sort": "bogus"},
            headers=headers,
        ).status_code
        == 422
    )

    for reference in _references(client, headers, productId=product_id, pageSize=100):
        client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)
    client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)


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
        json={"name": f"测试标签-{suffix}", "sortOrder": 9, "categoryId": category_id},
        headers=headers,
    )
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]

    asset = upload_image(
        client, API, headers, name=f"mixcut-bulk-{suffix}.png", color=f"#{suffix[:6]}"
    )
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [asset["id"]], "categoryId": category_id},
        headers=headers,
    )
    assert added.status_code == 201, added.text
    reference_id = _references(client, headers, libraryAssetId=asset["id"])[0]["id"]

    tagged = client.post(
        f"{API}/mixcut/assets/bulk",
        json={
            "assetIds": [reference_id],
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

    removed = client.delete(f"{API}/mixcut/assets/{reference_id}", headers=headers)
    assert removed.status_code == 200, removed.text
    assert client.delete(f"{API}/mixcut/tags/{tag_id}", headers=headers).status_code == 200
    assert (
        client.delete(f"{API}/mixcut/categories/{category_id}", headers=headers).status_code == 200
    )


def test_mixcut_tags_are_scoped_to_category(client: TestClient) -> None:
    """类别是一级、标签是二级：同名可跨类别，资产只能挂本类别的标签。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    name = f"共用标签-{suffix}"

    def create_tag(category_id: str):
        return client.post(
            f"{API}/mixcut/tags",
            json={"name": name, "categoryId": category_id},
            headers=headers,
        )

    front_tag = create_tag("cat_front")
    back_tag = create_tag("cat_back")
    assert front_tag.status_code == 201, front_tag.text
    assert back_tag.status_code == 201, back_tag.text
    assert create_tag("cat_front").status_code == 409, "同一类别下不能同名"

    taxonomy = client.get(f"{API}/mixcut/taxonomy", headers=headers).json()["data"]
    tags = {item["id"]: item for item in taxonomy["tags"]}
    assert tags[front_tag.json()["data"]["id"]]["categoryId"] == "cat_front"
    assert tags[back_tag.json()["data"]["id"]]["categoryId"] == "cat_back"

    asset = upload_image(
        client, API, headers, name=f"tag-scope-{suffix}.png", color=f"#{suffix[:6]}"
    )
    wrong = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "tagIds": [back_tag.json()["data"]["id"]],
        },
        headers=headers,
    )
    assert wrong.status_code == 422, "后段标签不能打到前段素材"

    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "tagIds": [front_tag.json()["data"]["id"]],
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    reference = _references(client, headers, libraryAssetId=asset["id"])[0]
    assert reference["tagIds"] == [front_tag.json()["data"]["id"]]

    patched = client.patch(
        f"{API}/mixcut/assets/{reference['id']}",
        json={"categoryId": "cat_back"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["tagIds"] == [], "换类别会清空旧类别标签"

    bulk_wrong = client.post(
        f"{API}/mixcut/assets/bulk",
        json={
            "assetIds": [reference["id"]],
            "action": "addTags",
            "tagIds": [front_tag.json()["data"]["id"]],
        },
        headers=headers,
    )
    assert bulk_wrong.status_code == 422, "批量加标签也受类别约束"

    # 类别下仍有标签时不能删类别；先删标签再删类别。
    temp_category = client.post(
        f"{API}/mixcut/categories",
        json={"name": f"临时类别-{suffix}", "sortOrder": 99},
        headers=headers,
    ).json()["data"]
    temp_tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"临时标签-{suffix}", "categoryId": temp_category["id"]},
        headers=headers,
    ).json()["data"]
    assert (
        client.delete(f"{API}/mixcut/categories/{temp_category['id']}", headers=headers).status_code
        == 409
    )
    assert client.delete(f"{API}/mixcut/tags/{temp_tag['id']}", headers=headers).status_code == 200
    assert (
        client.delete(f"{API}/mixcut/categories/{temp_category['id']}", headers=headers).status_code
        == 200
    )


def test_mixcut_taxonomy_counts_follow_scope_and_invalid(client: TestClient) -> None:
    """类别/标签计数必须跟产品、目录和失效范围走，和列表看到的条数一致。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    category_id = client.post(
        f"{API}/mixcut/categories",
        json={"name": f"范围类别-{suffix}", "sortOrder": 9},
        headers=headers,
    ).json()["data"]["id"]
    tag_id = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"范围标签-{suffix}", "sortOrder": 9, "categoryId": category_id},
        headers=headers,
    ).json()["data"]["id"]
    product_id = _create_product(client, headers, f"范围产品-{suffix}")
    folder_id = _create_folder(client, headers, product_id, "范围目录")
    in_product = upload_image(client, API, headers, name=f"scope-a-{suffix}.png", color="red")
    unassigned = upload_image(client, API, headers, name=f"scope-b-{suffix}.png", color="blue")
    _add_reference(
        client,
        headers,
        in_product["id"],
        category_id=category_id,
        tag_ids=[tag_id],
        product_id=product_id,
        folder_id=folder_id,
    )
    _add_reference(
        client,
        headers,
        unassigned["id"],
        category_id=category_id,
        tag_ids=[tag_id],
    )

    def counts(**params: object) -> tuple[int, int]:
        data = client.get(
            f"{API}/mixcut/taxonomy",
            params={"invalid": "false", **params},
            headers=headers,
        ).json()["data"]
        category = next(item for item in data["categories"] if item["id"] == category_id)
        tag = next(item for item in data["tags"] if item["id"] == tag_id)
        return category["assetCount"], tag["assetCount"]

    assert counts(productId=product_id) == (1, 1)
    assert counts(productId=product_id, folderId=folder_id) == (1, 1)
    assert counts(unassignedProduct="true") == (1, 1)
    assert counts(productId=product_id, folderId="other") == (0, 0)

    assert client.delete(
        f"{API}/library/assets/{unassigned['id']}", headers=headers
    ).status_code == 200
    invalid = client.get(
        f"{API}/mixcut/taxonomy",
        params={"unassignedProduct": "true", "invalid": "true"},
        headers=headers,
    ).json()["data"]
    assert next(item for item in invalid["categories"] if item["id"] == category_id)[
        "assetCount"
    ] == 1
    assert next(item for item in invalid["tags"] if item["id"] == tag_id)["assetCount"] == 1
    assert counts(unassignedProduct="true") == (0, 0)

    for asset_id in (in_product["id"], unassigned["id"]):
        for reference in _references(client, headers, libraryAssetId=asset_id):
            client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)
    client.delete(f"{API}/mixcut/folders/{folder_id}", headers=headers)
    client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)
    client.delete(f"{API}/mixcut/tags/{tag_id}", headers=headers)
    client.delete(f"{API}/mixcut/categories/{category_id}", headers=headers)


def test_mixcut_asset_summary_reports_special_scopes(client: TestClient) -> None:
    """产品墙特殊卡：全部引用 / 未归属 / 未归档 / 失效按同一口径计数。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    before = client.get(f"{API}/mixcut/assets/summary", headers=headers).json()["data"]
    product_id = _create_product(client, headers, f"汇总产品-{suffix}")
    folder_id = _create_folder(client, headers, product_id, "汇总目录")
    filed = upload_image(client, API, headers, name=f"summary-a-{suffix}.png", color="green")
    unassigned = upload_image(client, API, headers, name=f"summary-b-{suffix}.png", color="purple")
    _add_reference(
        client,
        headers,
        filed["id"],
        product_id=product_id,
        folder_id=folder_id,
    )
    _add_reference(client, headers, unassigned["id"])

    after = client.get(f"{API}/mixcut/assets/summary", headers=headers).json()["data"]
    assert after["allReferences"] == before["allReferences"] + 2
    assert after["unassigned"] == before["unassigned"] + 1
    assert after["unfiled"] == before["unfiled"] + 1

    assert client.delete(
        f"{API}/library/assets/{unassigned['id']}", headers=headers
    ).status_code == 200
    invalid = client.get(f"{API}/mixcut/assets/summary", headers=headers).json()["data"]
    assert invalid["invalid"] == before["invalid"] + 1
    assert invalid["allReferences"] == after["allReferences"] - 1
    assert invalid["unassigned"] == after["unassigned"] - 1
    assert invalid["unfiled"] == after["unfiled"] - 1

    for asset_id in (filed["id"], unassigned["id"]):
        for reference in _references(client, headers, libraryAssetId=asset_id):
            client.delete(f"{API}/mixcut/assets/{reference['id']}", headers=headers)
    client.delete(f"{API}/mixcut/folders/{folder_id}", headers=headers)
    client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)


def test_mixcut_framework_crud_and_validation(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    config = {
        "segments": [
            {"key": "s1", "categoryId": "cat_front", "tagIds": []},
            {"key": "s2", "categoryId": "cat_back", "tagIds": []},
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
    assert framework["config"]["schemaVersion"] == 2
    assert [segment["key"] for segment in framework["config"]["segments"]] == ["s1", "s2"]
    assert "mode" not in framework["config"]["segments"][0]
    assert "assetIds" not in framework["config"]["segments"][0]

    listed = client.get(f"{API}/mixcut/frameworks", headers=headers).json()["data"]
    assert any(item["id"] == framework["id"] for item in listed)

    bad = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"坏框架-{suffix}",
            "config": {
                "segments": [{"key": "s1", "categoryId": "missing", "tagIds": []}]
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
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"下单产品-{suffix}", "sortOrder": 0},
        headers=headers,
    ).json()["data"]
    colors = [f"#{uuid.uuid4().hex[:6]}" for _ in range(4)]
    assets = [
        upload_image(client, API, headers, name=f"mixcut-order-{suffix}-{i}.png", color=colors[i])
        for i in range(4)
    ]
    ids = [asset["id"] for asset in assets]
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": ids,
            "categoryId": "cat_front",
            "productId": product["id"],
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text

    config = {
        "segments": [
            {"key": "s1", "categoryId": "cat_front", "tagIds": []},
            {"key": "s2", "categoryId": "cat_front", "tagIds": []},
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
        json={"productId": product["id"], "frameworkId": framework["id"], "cutCount": 2},
        headers=headers,
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["maxCuts"] == 2
    per_segment = estimate.json()["data"]["segments"]
    assert [(item["segmentKey"], item["candidateCount"]) for item in per_segment] == [
        ("s1", 4),
        ("s2", 4),
    ], "估算要按段回候选数（去重后的原片数）"
    assert all(item["shortage"] == 0 for item in per_segment)
    seed = estimate.json()["data"]["previewSeed"]

    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "title": f"测试工单-{suffix}",
            "productId": product["id"],
            "frameworkId": framework["id"],
            "cutCount": 2,
            "previewSeed": seed,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    assert order["productId"] == product["id"]
    assert len(order["cuts"]) == 2
    assert all(len(cut["picks"]) == 2 for cut in order["cuts"])
    used = [pick["assetId"] for cut in order["cuts"] for pick in cut["picks"]]
    assert len(used) == len(set(used)), "上限 1 时同一素材不能在批次里重复"
    assert order["segmentCounts"] == [
        {"segmentKey": "s1", "libraryAssetCount": 4},
        {"segmentKey": "s2", "libraryAssetCount": 4},
    ], "快照落库后详情只回每段候选数，不回大池"

    listed = client.get(f"{API}/mixcut/orders", headers=headers).json()["data"]["items"]
    assert any(item["id"] == order["id"] for item in listed)

    edited = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"title": f"改过工单-{suffix}", "cutCount": 1},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["cutCount"] == 1
    assert len(edited.json()["data"]["cuts"]) == 1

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
            {"key": f"s{i}", "categoryId": "cat_front", "tagIds": []}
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
        json={"productId": product["id"], "frameworkId": tight_framework["id"], "cutCount": 2},
        headers=headers,
    )
    assert shortage.status_code == 409, shortage.text
    assert shortage.json()["details"]["maxCuts"] == 1
    assert shortage.json()["details"]["shortages"][0]["missing"] == 1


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


def test_mixcut_render_review_approve_lands_in_library(client: TestClient) -> None:
    import asyncio
    import subprocess
    import tempfile
    import uuid
    from pathlib import Path

    import imageio_ffmpeg

    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"链路产品-{suffix}", "sortOrder": 0},
        headers=headers,
    ).json()["data"]
    colors = [f"#{uuid.uuid4().hex[:6]}" for _ in range(2)]
    assets = [
        upload_image(client, API, headers, name=f"mixcut-flow-{suffix}-{i}.png", color=colors[i])
        for i in range(2)
    ]
    ids = [asset["id"] for asset in assets]
    client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": ids,
            "categoryId": "cat_front",
            "productId": product["id"],
        },
        headers=headers,
    )
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"链路框架-{suffix}",
            "config": {
                "segments": [
                    {"key": "s1", "categoryId": "cat_front", "tagIds": []},
                    {"key": "s2", "categoryId": "cat_front", "tagIds": []},
                ],
                "limits": {"assetMaxUsesPerOrder": 1},
            },
        },
        headers=headers,
    ).json()["data"]
    order = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product["id"], "frameworkId": framework["id"], "cutCount": 1},
        headers=headers,
    ).json()["data"]
    submitted = client.post(
        f"{API}/mixcut/orders/{order['id']}/submit", headers=headers
    ).json()["data"]
    cut = submitted["cuts"][0]
    render_id = cut["render"]["id"]

    async def mark_rendered() -> None:
        with tempfile.TemporaryDirectory(prefix="mixcut-flow-") as folder:
            output = Path(folder) / "out.mp4"
            await asyncio.to_thread(
                subprocess.run,
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=64x64:rate=10:duration=0.5",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(output),
                ],
                check=True,
                capture_output=True,
            )
            key = f"mixcut/tmp/test/{render_id}.mp4"
            await get_storage().put_file(key, output, "video/mp4")
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "succeeded"
            render.progress = 100
            render.temp_key = key
            current_cut = await session.get(MixcutCut, cut["id"])
            assert current_cut is not None
            current_cut.status = "pending_review"
            current_order = await session.get(MixcutOrder, order["id"])
            assert current_order is not None
            current_order.status = "pending_review"
            await session.commit()

    asyncio.run(mark_rendered())

    approved = client.post(
        f"{API}/mixcut/orders/{order['id']}/review/approve-all",
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["results"][0]["ok"] is True
    data = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers).json()["data"]
    assert data["cuts"][0]["status"] == "approved"
    library_id = data["cuts"][0]["render"]["libraryAssetId"]
    assert data["status"] == "completed"
    assert library_id
    library = client.get(f"{API}/library/assets/{library_id}", headers=headers)
    assert library.status_code == 200, library.text
    asset = library.json()["data"]
    assert asset["state"] == "active"
    # 混剪成片是独立来源：不是 AI 生成（generated），也不是用户上传。
    assert asset["origin"] == "mixcut"
    assert asset["archive"]["sourceKey"].startswith("mixcut:")


def test_mixcut_reviewers_only_include_review_permission(client: TestClient) -> None:
    from library_support import make_user

    admin = admin_headers(client)
    reviewer, _ = make_user(client, admin, ["mixcut:review"])
    rows = client.get(f"{API}/mixcut/reviewers", headers=admin).json()["data"]
    ids = {row["id"] for row in rows}
    assert reviewer["id"] in ids


def test_mixcut_active_order_blocks_library_purge_and_cancel_releases(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"引用产品-{suffix}", "sortOrder": 0},
        headers=headers,
    ).json()["data"]
    asset = upload_image(
        client, API, headers, name=f"mixcut-ref-{suffix}.png", color=f"#{uuid.uuid4().hex[:6]}"
    )
    client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "productId": product["id"],
        },
        headers=headers,
    )
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"引用框架-{suffix}",
            "config": {
                "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
                "limits": {"assetMaxUsesPerOrder": 1},
            },
        },
        headers=headers,
    ).json()["data"]
    order = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product["id"], "frameworkId": framework["id"], "cutCount": 1},
        headers=headers,
    ).json()["data"]
    client.post(f"{API}/mixcut/orders/{order['id']}/submit", headers=headers)

    trashed = client.delete(f"{API}/library/assets/{asset['id']}", headers=headers)
    assert trashed.status_code == 200, trashed.text
    blocked = client.delete(f"{API}/library/trash/{asset['id']}", headers=headers)
    assert blocked.status_code == 409, "进行中的混剪工单必须挡住彻底删除"

    cancelled = client.post(f"{API}/mixcut/orders/{order['id']}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "discarded"

    released = client.delete(f"{API}/library/trash/{asset['id']}", headers=headers)
    assert released.status_code == 200, released.text


def test_mixcut_temp_gc_removes_old_renders(client: TestClient) -> None:
    import asyncio
    import tempfile
    import uuid
    from datetime import timedelta
    from pathlib import Path

    from db.base import utcnow
    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.maintenance import reclaim_temp_renders
    from modules.mixcut.models import MixcutRender

    key = f"mixcut/tmp/gc/{uuid.uuid4().hex}.mp4"

    async def run() -> str:
        with tempfile.TemporaryDirectory(prefix="mixcut-gc-") as folder:
            path = Path(folder) / "x.mp4"
            path.write_bytes(b"x")
            await get_storage().put_file(key, path, "video/mp4")
        async with get_session_factory()() as session:
            row = MixcutRender(
                cut_id="cut_gc",
                order_id="order_gc",
                attempt=1,
                status="succeeded",
                progress=100,
                temp_key=key,
                error_code="",
                error="",
                library_asset_id="",
            )
            session.add(row)
            await session.flush()
            row.updated_at = utcnow() - timedelta(hours=25)
            await session.commit()
            return row.id

    render_id = asyncio.run(run())
    asyncio.run(reclaim_temp_renders())

    async def check() -> tuple[bool, str]:
        async with get_session_factory()() as session:
            row = await session.get(MixcutRender, render_id)
            assert row is not None
            return await get_storage().exists(key), row.temp_key

    exists, temp_key = asyncio.run(check())
    assert exists is False
    assert temp_key == ""


def test_mixcut_reject_discard_closes_order(client: TestClient) -> None:
    import asyncio
    import subprocess
    import tempfile
    import uuid
    from pathlib import Path

    import imageio_ffmpeg

    from db.session import get_session_factory
    from infra import get_storage
    from modules.mixcut.models import MixcutCut, MixcutOrder, MixcutRender

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"驳回产品-{suffix}", "sortOrder": 0},
        headers=headers,
    ).json()["data"]
    asset = upload_image(
        client, API, headers, name=f"mixcut-reject-{suffix}.png", color=f"#{uuid.uuid4().hex[:6]}"
    )
    client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "productId": product["id"],
        },
        headers=headers,
    )
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"驳回框架-{suffix}",
            "config": {
                "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
                "limits": {"assetMaxUsesPerOrder": 1},
            },
        },
        headers=headers,
    ).json()["data"]
    order = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product["id"], "frameworkId": framework["id"], "cutCount": 1},
        headers=headers,
    ).json()["data"]
    submitted = client.post(
        f"{API}/mixcut/orders/{order['id']}/submit", headers=headers
    ).json()["data"]
    cut = submitted["cuts"][0]
    render_id = cut["render"]["id"]

    async def mark_rendered() -> None:
        with tempfile.TemporaryDirectory(prefix="mixcut-reject-") as folder:
            output = Path(folder) / "out.mp4"
            await asyncio.to_thread(
                subprocess.run,
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=64x64:rate=10:duration=0.5",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(output),
                ],
                check=True,
                capture_output=True,
            )
            key = f"mixcut/tmp/test/{render_id}.mp4"
            await get_storage().put_file(key, output, "video/mp4")
        async with get_session_factory()() as session:
            render = await session.get(MixcutRender, render_id)
            assert render is not None
            render.status = "succeeded"
            render.progress = 100
            render.temp_key = key
            current_cut = await session.get(MixcutCut, cut["id"])
            assert current_cut is not None
            current_cut.status = "pending_review"
            current_order = await session.get(MixcutOrder, order["id"])
            assert current_order is not None
            current_order.status = "pending_review"
            await session.commit()

    asyncio.run(mark_rendered())
    rejected = client.post(
        f"{API}/mixcut/cuts/{cut['id']}/review",
        json={"decision": "reject", "reason": "素材不对", "onReject": "discard"},
        headers=headers,
    )
    assert rejected.status_code == 200, rejected.text
    data = rejected.json()["data"]
    assert data["status"] == "discarded"
    assert data["cuts"][0]["status"] == "discarded"


def test_mixcut_product_lifecycle_and_delete_guard(client: TestClient) -> None:
    """产品 CRUD：重名拒绝；被目录/引用使用的产品只能归档，清空后才能硬删。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    name = f"产品-{suffix}"
    created = client.post(
        f"{API}/mixcut/products",
        json={"name": name, "sortOrder": 2},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    product = created.json()["data"]
    product_id = product["id"]
    assert (product["name"], product["sortOrder"], product["archived"]) == (name, 2, False)

    duplicate = client.post(
        f"{API}/mixcut/products", json={"name": name}, headers=headers
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["details"] == {"name": name}

    renamed = client.patch(
        f"{API}/mixcut/products/{product_id}",
        json={"name": f"{name}-改", "sortOrder": 5},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["data"]["name"] == f"{name}-改"

    folder = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "name": "归档目录", "sortOrder": 1},
        headers=headers,
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["data"]["id"]

    asset = upload_image(client, API, headers, name=f"product-{suffix}.png", color="#334455")
    placed = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "productId": product_id,
            "folderId": folder_id,
        },
        headers=headers,
    )
    assert placed.status_code == 201, placed.text
    reference_id = _references(client, headers, productId=product_id)[0]["id"]

    blocked = client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["details"] == {
        "kind": "product",
        "assetCount": 1,
        "folderCount": 1,
        "orderCount": 0,
    }

    archived = client.patch(
        f"{API}/mixcut/products/{product_id}",
        json={"archived": True},
        headers=headers,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["data"]["archived"] is True
    assert (
        client.delete(f"{API}/mixcut/products/{product_id}", headers=headers).status_code
        == 409
    ), "归档不能绕过删除守卫"

    assert client.delete(f"{API}/mixcut/assets/{reference_id}", headers=headers).status_code == 200
    emptied = client.delete(f"{API}/mixcut/folders/{folder_id}", headers=headers)
    assert emptied.status_code == 200, emptied.text
    removed = client.delete(f"{API}/mixcut/products/{product_id}", headers=headers)
    assert removed.status_code == 200, removed.text
    products = client.get(f"{API}/mixcut/products", headers=headers).json()["data"]
    assert product_id not in {item["id"] for item in products}


def test_mixcut_folder_tree_guards_name_depth_and_cycles(client: TestClient) -> None:
    """目录树：同父级重名拒绝、深度走运维上限、移动拒绝成环、只删空目录。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_id = client.post(
        f"{API}/mixcut/products",
        json={"name": f"目录产品-{suffix}"},
        headers=headers,
    ).json()["data"]["id"]

    root = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "name": "根目录"},
        headers=headers,
    )
    assert root.status_code == 201, root.text
    root_id = root.json()["data"]["id"]

    duplicate = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "name": "根目录"},
        headers=headers,
    )
    assert duplicate.status_code == 409, duplicate.text

    child = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": root_id, "name": "根目录"},
        headers=headers,
    )
    assert child.status_code == 201, "不同父级允许同名"
    child_id = child.json()["data"]["id"]

    renamed = client.patch(
        f"{API}/mixcut/folders/{child_id}",
        json={"name": "子目录", "sortOrder": 4},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["data"]["name"], renamed.json()["data"]["sortOrder"]) == (
        "子目录",
        4,
    )

    # 默认深度上限 8：根目录 = 1，一路建到第 8 层，第 9 层必须拒绝。
    cursor = root_id
    deepest_id = root_id
    for depth in range(2, 9):
        step = client.post(
            f"{API}/mixcut/folders",
            json={"productId": product_id, "parentId": cursor, "name": f"层{depth}"},
            headers=headers,
        )
        assert step.status_code == 201, step.text
        cursor = step.json()["data"]["id"]
        deepest_id = cursor

    too_deep = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": deepest_id, "name": "层9"},
        headers=headers,
    )
    assert too_deep.status_code == 422, too_deep.text
    assert too_deep.json()["details"] == {"depth": 9, "maxDepth": 8}

    cycle = client.patch(
        f"{API}/mixcut/folders/{root_id}",
        json={"parentId": deepest_id},
        headers=headers,
    )
    assert cycle.status_code == 422, cycle.text
    assert cycle.json()["details"]["reason"] == "不能移动到自己的子目录"

    # 空目录可删；有子目录的拒绝并列出占用的子目录名。
    empty = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": root_id, "name": "空目录"},
        headers=headers,
    ).json()["data"]
    assert client.delete(f"{API}/mixcut/folders/{empty['id']}", headers=headers).status_code == 200

    non_empty = client.delete(f"{API}/mixcut/folders/{root_id}", headers=headers)
    assert non_empty.status_code == 409, non_empty.text
    details = non_empty.json()["details"]
    assert details["kind"] == "folder"
    assert "子目录" in details["childFolders"]
    assert details["assetCount"] == 0

    # 有引用也不能删；details 里给出引用数。
    asset = upload_image(
        client, API, headers, name=f"folder-{suffix}.png", color=f"#{suffix[:6]}"
    )
    placed = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [asset["id"]],
            "categoryId": "cat_front",
            "productId": product_id,
            "folderId": child_id,
        },
        headers=headers,
    )
    assert placed.status_code == 201, placed.text
    occupied = client.delete(f"{API}/mixcut/folders/{child_id}", headers=headers)
    assert occupied.status_code == 409, occupied.text
    assert occupied.json()["details"]["assetCount"] == 1


def test_mixcut_folder_move_checks_root_uniqueness_and_allows_valid_target(
    client: TestClient,
) -> None:
    """移动目录：目标父级重名（含产品根目录）走 40999，合法父级成功。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_id = client.post(
        f"{API}/mixcut/products",
        json={"name": f"移动产品-{suffix}"},
        headers=headers,
    ).json()["data"]["id"]

    def create(name: str, parent_id: str = "") -> dict:
        payload: dict[str, object] = {"productId": product_id, "name": name}
        if parent_id:
            payload["parentId"] = parent_id
        response = client.post(f"{API}/mixcut/folders", json=payload, headers=headers)
        assert response.status_code == 201, response.text
        return response.json()["data"]

    # 根目录已有「外套」；A/B 两个根目录下各挂一个同名子目录。
    root_target = create("外套")
    folder_a = create("A")
    folder_b = create("B")
    child_a = create("外套", folder_a["id"])
    child_b = create("外套", folder_b["id"])

    # 把 B 的同名子目录移到根目录 → 与根目录的「外套」重名：40999，而不是 DB 约束的 40900。
    to_root = client.patch(
        f"{API}/mixcut/folders/{child_b['id']}",
        json={"parentId": ""},
        headers=headers,
    )
    assert to_root.status_code == 409, to_root.text
    assert to_root.json()["code"] == 40999, to_root.text
    assert to_root.json()["message"], "重名要给出可读文案"
    parents = {
        item["id"]: item["parentId"]
        for item in client.get(
            f"{API}/mixcut/folders", params={"productId": product_id}, headers=headers
        ).json()["data"]
    }
    assert parents[child_b["id"]] == folder_b["id"], "重名失败不能留下半个移动"

    # 移到另一个合法父目录：成功，parentId 跟着变。
    moved = client.patch(
        f"{API}/mixcut/folders/{child_b['id']}",
        json={"parentId": root_target["id"]},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["parentId"] == root_target["id"]

    # 无重名时移回根目录也成功。
    loose = create("内衬", folder_b["id"])
    back = client.patch(
        f"{API}/mixcut/folders/{loose['id']}",
        json={"parentId": ""},
        headers=headers,
    )
    assert back.status_code == 200, back.text
    assert back.json()["data"]["parentId"] == ""
    assert child_a["parentId"] == folder_a["id"], "A 下的同名子目录没有被动过"


def test_mixcut_products_include_archived_filter(client: TestClient) -> None:
    """产品列表默认包含归档；includeArchived=false 只回未归档。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    active_id = client.post(
        f"{API}/mixcut/products", json={"name": f"在用-{suffix}"}, headers=headers
    ).json()["data"]["id"]
    archived_id = client.post(
        f"{API}/mixcut/products", json={"name": f"归档-{suffix}"}, headers=headers
    ).json()["data"]["id"]
    archived = client.patch(
        f"{API}/mixcut/products/{archived_id}", json={"archived": True}, headers=headers
    )
    assert archived.status_code == 200, archived.text

    def list_ids(**params: object) -> set[str]:
        response = client.get(f"{API}/mixcut/products", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return {item["id"] for item in response.json()["data"]}

    default_ids = list_ids()
    assert {active_id, archived_id} <= default_ids, "默认保持 01/02 的产品墙语义：含归档"
    assert list_ids(includeArchived="true") == default_ids

    filtered_ids = list_ids(includeArchived="false")
    assert active_id in filtered_ids
    assert archived_id not in filtered_ids


def test_mixcut_bulk_set_product_and_move_folder(client: TestClient) -> None:
    """批量设产品会清掉不属于新产品的目录；跨产品移动目录被明确拒绝。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_a = client.post(
        f"{API}/mixcut/products", json={"name": f"A-{suffix}"}, headers=headers
    ).json()["data"]["id"]
    product_b = client.post(
        f"{API}/mixcut/products", json={"name": f"B-{suffix}"}, headers=headers
    ).json()["data"]["id"]
    folder_a1 = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_a, "name": "A1"},
        headers=headers,
    ).json()["data"]["id"]
    folder_b1 = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_b, "name": "B1"},
        headers=headers,
    ).json()["data"]["id"]

    assets = [
        upload_image(
            client,
            API,
            headers,
            name=f"bulk-loc-{suffix}-{index}.png",
            color=f"#{suffix[:4]}{index}{index}",
        )
        for index in range(2)
    ]
    for asset in assets:
        added = client.post(
            f"{API}/mixcut/assets",
            json={"libraryAssetIds": [asset["id"]], "categoryId": "cat_front"},
            headers=headers,
        )
        assert added.status_code == 201, added.text
    reference_ids = [
        _references(client, headers, libraryAssetId=asset["id"])[0]["id"] for asset in assets
    ]

    assigned = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": reference_ids, "action": "setProduct", "productId": product_a},
        headers=headers,
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["data"]["affected"] == 2
    rows = _references(client, headers, productId=product_a, pageSize=100)
    assert {item["id"] for item in rows} >= set(reference_ids)
    assert all(item["folderId"] == "" for item in rows if item["id"] in reference_ids)

    moved = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": reference_ids, "action": "moveFolder", "folderId": folder_a1},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    rows = _references(client, headers, folderId=folder_a1, pageSize=100)
    assert {item["id"] for item in rows} == set(reference_ids)

    same_product = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": reference_ids, "action": "setProduct", "productId": product_a},
        headers=headers,
    )
    assert same_product.status_code == 200, same_product.text
    assert {
        item["id"]
        for item in _references(client, headers, folderId=folder_a1, pageSize=100)
    } == set(reference_ids), "设成同一产品时保留原目录"

    switched = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": reference_ids, "action": "setProduct", "productId": product_b},
        headers=headers,
    )
    assert switched.status_code == 200, switched.text
    in_b = _references(client, headers, productId=product_b, pageSize=100)
    assert {item["id"] for item in in_b} >= set(reference_ids)
    assert all(item["folderId"] == "" for item in in_b if item["id"] in reference_ids), (
        "换产品后不能留在旧产品的目录里"
    )

    cross_product = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": reference_ids, "action": "moveFolder", "folderId": folder_a1},
        headers=headers,
    )
    assert cross_product.status_code == 422, cross_product.text
    assert cross_product.json()["details"]["reason"] == "文件夹必须与素材同产品"

    moved_b = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": reference_ids, "action": "moveFolder", "folderId": folder_b1},
        headers=headers,
    )
    assert moved_b.status_code == 200, moved_b.text
    assert {
        item["id"]
        for item in _references(client, headers, folderId=folder_b1, pageSize=100)
    } == set(reference_ids)


def test_mixcut_taxonomy_manage_gates_product_and_folder_writes(client: TestClient) -> None:
    """产品/文件夹的增删改受 mixcut:taxonomy:manage 守护；能读素材库的用户仍可浏览。"""
    from library_support import make_user

    admin = admin_headers(client)
    _, reader = make_user(client, admin, ["mixcut:asset:read"])

    assert client.get(f"{API}/mixcut/products", headers=reader).status_code == 200
    assert client.get(f"{API}/mixcut/folders", headers=reader).status_code == 200
    assert (
        client.post(
            f"{API}/mixcut/products", json={"name": "越权产品"}, headers=reader
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/mixcut/folders",
            json={"productId": "nope", "name": "越权目录"},
            headers=reader,
        ).status_code
        == 403
    )
    assert client.patch(f"{API}/mixcut/products/nope", json={}, headers=reader).status_code == 403
    assert client.delete(f"{API}/mixcut/folders/nope", headers=reader).status_code == 403


def test_mixcut_assets_copy_move_and_unique_location(client: TestClient) -> None:
    """复制=新引用（克隆类别/标签，产品目录取目标）；移动落位；同位置重复跳过。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_a = _create_product(client, headers, f"复制A-{suffix}")
    product_b = _create_product(client, headers, f"复制B-{suffix}")
    folder_a1 = _create_folder(client, headers, product_a, "A1")
    folder_a2 = _create_folder(client, headers, product_a, "A2")
    folder_b1 = _create_folder(client, headers, product_b, "B1")
    tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"复制标签-{suffix}", "sortOrder": 60, "categoryId": "cat_mid"},
        headers=headers,
    ).json()["data"]

    asset = upload_image(client, API, headers, name=f"copy-{suffix}.png", color="black")
    _add_reference(
        client,
        headers,
        asset["id"],
        category_id="cat_mid",
        tag_ids=[tag["id"]],
        product_id=product_a,
        folder_id=folder_a1,
    )
    source = _references(client, headers, folderId=folder_a1)[0]

    def copy(ids: list[str], product_id: str, folder_id: str):
        return client.post(
            f"{API}/mixcut/assets/copy",
            json={"assetIds": ids, "productId": product_id, "folderId": folder_id},
            headers=headers,
        )

    copied = copy([source["id"]], product_a, folder_a2)
    assert copied.status_code == 200, copied.text
    assert copied.json()["data"] == {"copied": 1, "skipped": 0}
    clone = _references(client, headers, folderId=folder_a2)[0]
    assert clone["id"] != source["id"], "复制出来的是新的引用 id"
    assert clone["libraryAssetId"] == asset["id"], "只建引用，不复制字节"
    assert (clone["categoryId"], clone["tagIds"]) == ("cat_mid", [tag["id"]]), (
        "类别与标签从源引用克隆"
    )
    assert (clone["productId"], clone["folderId"]) == (product_a, folder_a2)
    assert _references(client, headers, folderId=folder_a1)[0]["id"] == source["id"], (
        "复制不改源引用"
    )

    repeated = copy([source["id"]], product_a, folder_a2)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["data"] == {"copied": 0, "skipped": 1}
    assert len(_references(client, headers, folderId=folder_a2)) == 1, "同位置不出现重复卡片"

    cross = copy([source["id"]], product_b, "")
    assert cross.status_code == 200, cross.text
    assert cross.json()["data"] == {"copied": 1, "skipped": 0}
    in_b_root = _references(client, headers, productId=product_b, folderId="")
    assert [item["libraryAssetId"] for item in in_b_root] == [asset["id"]]
    assert in_b_root[0]["id"] not in {source["id"], clone["id"]}

    def move(ids: list[str], product_id: str, folder_id: str):
        return client.post(
            f"{API}/mixcut/assets/move",
            json={"assetIds": ids, "productId": product_id, "folderId": folder_id},
            headers=headers,
        )

    moved = move([in_b_root[0]["id"]], product_b, folder_b1)
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"] == {"moved": 1, "skipped": 0}
    assert _references(client, headers, folderId=folder_b1)[0]["id"] == in_b_root[0]["id"]

    # 目标位置已有同一原片：移动跳过、源引用留在原地；复制同样跳过
    conflict = move([clone["id"]], product_b, folder_b1)
    assert conflict.status_code == 200, conflict.text
    assert conflict.json()["data"] == {"moved": 0, "skipped": 1}
    assert _references(client, headers, folderId=folder_a2)[0]["id"] == clone["id"]

    missing = move(["no-such-reference"], product_a, folder_a2)
    assert missing.status_code == 404, missing.text
    assert missing.json()["details"]["assetIds"] == ["no-such-reference"]
    assert copy(["no-such-reference"], product_a, folder_a2).status_code == 404

    # 删一张卡片只删这条引用：其他位置的引用和素材库原片都不受影响
    assert client.delete(f"{API}/mixcut/assets/{source['id']}", headers=headers).status_code == 200
    remaining = _references(client, headers, libraryAssetId=asset["id"])
    assert {item["id"] for item in remaining} == {clone["id"], in_b_root[0]["id"]}
    assert client.get(f"{API}/library/assets/{asset['id']}", headers=headers).status_code == 200


def test_mixcut_folder_copy_copies_structure_and_references(client: TestClient) -> None:
    """复制目录 = 新目录树 + 其中引用的新引用；可跨产品，引用 id 全部换新。"""
    import uuid

    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    product_a = _create_product(client, headers, f"目录A-{suffix}")
    product_b = _create_product(client, headers, f"目录B-{suffix}")
    root = _create_folder(client, headers, product_a, "外套")
    child_response = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_a, "parentId": root, "name": "内衬"},
        headers=headers,
    )
    assert child_response.status_code == 201, child_response.text
    child = child_response.json()["data"]["id"]
    tag = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"目录标签-{suffix}", "sortOrder": 61, "categoryId": "cat_front"},
        headers=headers,
    ).json()["data"]

    outer = upload_image(client, API, headers, name=f"folder-outer-{suffix}.png", color="silver")
    inner = upload_image(client, API, headers, name=f"folder-inner-{suffix}.png", color="maroon")
    _add_reference(
        client, headers, outer["id"], category_id="cat_front",
        tag_ids=[tag["id"]], product_id=product_a, folder_id=root,
    )
    _add_reference(
        client, headers, inner["id"], category_id="cat_back",
        product_id=product_a, folder_id=child,
    )
    source_refs = _references(client, headers, productId=product_a, pageSize=100)

    def copy_folder(folder_id: str, product_id: str, parent_id: str = ""):
        return client.post(
            f"{API}/mixcut/folders/{folder_id}/copy",
            json={"productId": product_id, "parentId": parent_id},
            headers=headers,
        )

    copied = copy_folder(root, product_a)
    assert copied.status_code == 201, copied.text
    payload = copied.json()["data"]
    assert payload["folder"]["name"] == "外套（副本）"
    assert (payload["copiedFolders"], payload["copiedAssets"], payload["skipped"]) == (2, 2, 0)
    new_root = payload["folder"]["id"]
    assert payload["folder"]["assetCount"] == 1

    folders = client.get(
        f"{API}/mixcut/folders", params={"productId": product_a}, headers=headers
    ).json()["data"]
    new_child = next(
        item for item in folders if item["parentId"] == new_root and item["name"] == "内衬"
    )
    new_refs = _references(client, headers, productId=product_a, pageSize=100)
    assert len(new_refs) == len(source_refs) + 2
    originals = {item["id"] for item in source_refs}
    created = [item for item in new_refs if item["id"] not in originals]
    assert {item["libraryAssetId"] for item in created} == {outer["id"], inner["id"]}
    assert {item["folderId"] for item in created} == {new_root, new_child["id"]}
    assert all(item["id"] not in originals for item in created), "新目录里的引用是新的引用 id"
    copied_outer = next(item for item in created if item["libraryAssetId"] == outer["id"])
    assert (copied_outer["categoryId"], copied_outer["tagIds"]) == ("cat_front", [tag["id"]])
    assert copied_outer["folderId"] == new_root
    still_source = _references(client, headers, productId=product_a, pageSize=100)
    assert {item["id"] for item in still_source} >= originals, "复制不删源目录里的引用"

    second = copy_folder(root, product_a)
    assert second.status_code == 201, second.text
    assert second.json()["data"]["folder"]["name"] == "外套（副本 2）"
    before_cross = len(_references(client, headers, productId=product_a, pageSize=100))

    cross = copy_folder(root, product_b)
    assert cross.status_code == 201, cross.text
    cross_payload = cross.json()["data"]
    assert cross_payload["folder"]["name"] == "外套"
    cross_refs = _references(client, headers, productId=product_b, pageSize=100)
    assert {item["libraryAssetId"] for item in cross_refs} == {outer["id"], inner["id"]}
    assert all(item["productId"] == product_b for item in cross_refs), (
        "跨产品复制在目标产品下建引用"
    )
    assert all(item["id"] not in originals for item in cross_refs)
    assert len(_references(client, headers, productId=product_a, pageSize=100)) == before_cross, (
        "跨产品复制不动源产品"
    )

    # 深度守卫：根目录（高度 1）复制到第 7 层下面会超过上限（默认 8）
    chain_parent = ""
    for index in range(1, 8):
        response = client.post(
            f"{API}/mixcut/folders",
            json={"productId": product_b, "parentId": chain_parent, "name": f"深{index}"},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        chain_parent = response.json()["data"]["id"]
    too_deep = copy_folder(root, product_b, chain_parent)
    assert too_deep.status_code == 422, too_deep.text
    assert too_deep.json()["details"]["maxDepth"] == 8


def test_copy_folder_into_own_subtree_is_rejected(client: TestClient) -> None:
    """复制到自己的子目录会造出一个无限递归的目录树：直接 422。"""
    import uuid

    headers = admin_headers(client)
    product_id = _create_product(client, headers, f"复制成环-{uuid.uuid4().hex[:8]}")
    root = _create_folder(client, headers, product_id, "根")
    child_response = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": root, "name": "子"},
        headers=headers,
    )
    assert child_response.status_code == 201, child_response.text
    child = child_response.json()["data"]["id"]

    response = client.post(
        f"{API}/mixcut/folders/{root}/copy",
        json={"productId": product_id, "parentId": child},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert "自己的子目录" in response.json()["details"]["reason"]


def test_mixcut_copy_and_move_require_manage_permissions(client: TestClient) -> None:
    """复制/移动素材与复制目录都要 asset:manage；只读与仅词表管理员都 403。"""
    from library_support import make_user

    admin = admin_headers(client)
    _, reader = make_user(client, admin, ["mixcut:asset:read"])
    _, taxonomy_manager = make_user(client, admin, ["mixcut:taxonomy:manage"])
    copy_assets = client.post(
        f"{API}/mixcut/assets/copy",
        json={"assetIds": ["any"]},
        headers=reader,
    )
    assert copy_assets.status_code == 403, copy_assets.text
    assert (
        client.post(
            f"{API}/mixcut/assets/move",
            json={"assetIds": ["any"]},
            headers=reader,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/mixcut/folders/any/copy",
            json={},
            headers=reader,
        ).status_code
        == 403
    )
    # 复制目录会创建素材引用：只认 asset:manage，词表管理员不再放行。
    assert (
        client.post(
            f"{API}/mixcut/folders/any/copy",
            json={},
            headers=taxonomy_manager,
        ).status_code
        == 403
    )
    _, asset_manager = make_user(client, admin, ["mixcut:asset:manage"])
    assert (
        client.post(
            f"{API}/mixcut/folders/any/copy",
            json={},
            headers=asset_manager,
        ).status_code
        == 404
    )

# --------------------------------------------------------------------------- #
# 目录祖先链（移动/复制共用的上溯 helper）
# --------------------------------------------------------------------------- #
class _ParentChainSession:
    """按调用顺序吐出父级：helper 级用例不往库里写任何脏数据。"""

    def __init__(self, parents: list[str | None]) -> None:
        self.parents = list(parents)
        self.reads = 0

    async def scalar(self, _statement: Any) -> str | None:
        self.reads += 1
        return self.parents.pop(0)


def _ancestor_chain(parents: list[str | None], folder_id: str) -> list[str]:
    session = _ParentChainSession(parents)
    service = MixcutAssetService(cast(Any, session))
    chain = asyncio.run(service._folder_ancestors(folder_id))
    # 只读到链尾就停：每次上溯一级一次查询，没有多余的读取。
    assert session.reads == len(chain)
    return chain


def test_folder_ancestor_chain_lists_self_then_parents() -> None:
    """链首是自身、根目录的 `""` 不进链：调用方靠「自身在链里」判目标是否子树。"""
    assert _ancestor_chain(["b", ""], "a") == ["a", "b"]


def test_folder_ancestor_chain_rejects_an_already_cyclic_parent_link() -> None:
    """库里父子关系已经成环（脏数据）：422 收口，不能把请求挂在死循环上。"""
    with pytest.raises(MixcutFolderMoveInvalid) as caught:
        _ancestor_chain(["b", "a"], "a")
    assert "成环" in caught.value.details["reason"]


# --------------------------------------------------------------------------- #
# 某位置已引用的原片 id（选择器按目标位置排除已添加项）
# --------------------------------------------------------------------------- #


def _referenced_ids(
    client: TestClient,
    headers: dict[str, str],
    product_id: str = "",
    folder_id: str = "",
) -> dict:
    response = client.get(
        f"{API}/mixcut/referenced-library-ids",
        params={"productId": product_id, "folderId": folder_id},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_mixcut_referenced_library_ids_match_exact_location(
    client: TestClient,
) -> None:
    """按**精确** product+folder 返回已引用原片：不同目录/产品互不串味。

    空串分别是「未归属产品 / 未归档」的哨兵，与 `MixcutAsset` 的存法一致；
    这两个组合本身也是合法目标。
    """
    headers = admin_headers(client)
    mark = suffix()
    product = _create_product(client, headers, f"引用位置-{mark}")
    other_product = _create_product(client, headers, f"引用位置-另一个-{mark}")
    folder = _create_folder(client, headers, product, "已归档")
    other_folder = _create_folder(client, headers, product, "另一个目录")
    elsewhere = _create_folder(client, headers, other_product, "别的产品")

    first = upload_image(client, API, headers, name="loc-a.mp4", color="red")
    second = upload_image(client, API, headers, name="loc-b.mp4", color="blue")
    third = upload_image(client, API, headers, name="loc-c.mp4", color="green")
    fourth = upload_image(client, API, headers, name="loc-d.mp4", color="black")
    fifth = upload_image(client, API, headers, name="loc-e.mp4", color="white")

    _add_reference(client, headers, first["id"], product_id=product, folder_id=folder)
    _add_reference(client, headers, second["id"], product_id=product, folder_id=other_folder)
    _add_reference(client, headers, third["id"], product_id=product, folder_id="")
    _add_reference(client, headers, fifth["id"], product_id=other_product, folder_id=elsewhere)
    _add_reference(client, headers, fourth["id"], product_id="", folder_id="")

    at_folder = _referenced_ids(client, headers, product, folder)
    assert at_folder["libraryAssetIds"] == [first["id"]]
    assert at_folder["total"] == len(at_folder["libraryAssetIds"]) == 1

    # 同一产品的另一个目录、产品根目录、别的产品都是不同位置
    assert _referenced_ids(client, headers, product, other_folder)["libraryAssetIds"] == [
        second["id"]
    ]
    assert _referenced_ids(client, headers, product, "")["libraryAssetIds"] == [
        third["id"]
    ]
    assert _referenced_ids(
        client, headers, other_product, elsewhere
    )["libraryAssetIds"] == [fifth["id"]]

    # 未归属产品 + 未归档：空串组合合法；不能混进产品根目录那条
    unassigned = _referenced_ids(client, headers, "", "")
    assert fourth["id"] in unassigned["libraryAssetIds"]
    assert third["id"] not in unassigned["libraryAssetIds"]
    assert unassigned["total"] == len(unassigned["libraryAssetIds"])

    # 同一位置重复加入会被跳过，结果仍然只有一条（去重）
    skipped = _add_reference(
        client, headers, first["id"], product_id=product, folder_id=folder
    )
    assert skipped == {"added": 0, "skipped": 1}
    assert _referenced_ids(client, headers, product, folder)["libraryAssetIds"] == [
        first["id"]
    ]


def test_mixcut_referenced_library_ids_empty_and_sorted(client: TestClient) -> None:
    """无引用返回 []/0；多条引用按 id 稳定排序（前端逐页对照不会抖）。"""
    headers = admin_headers(client)
    mark = suffix()
    product = _create_product(client, headers, f"引用排序-{mark}")
    folder = _create_folder(client, headers, product, "素材")

    assert _referenced_ids(client, headers, product, folder) == {
        "libraryAssetIds": [],
        "total": 0,
    }
    # 不存在的位置（含不存在的目录 id）也不报错：只读查询，空集即可
    assert _referenced_ids(client, headers, product, "no-such-folder") == {
        "libraryAssetIds": [],
        "total": 0,
    }

    uploaded = [
        upload_image(client, API, headers, name=f"sort-{index}.mp4", color=color)["id"]
        for index, color in enumerate(("red", "blue", "green"))
    ]
    for asset_id in uploaded:
        _add_reference(client, headers, asset_id, product_id=product, folder_id=folder)

    result = _referenced_ids(client, headers, product, folder)
    assert result["libraryAssetIds"] == sorted(uploaded)
    assert result["total"] == 3


def test_mixcut_referenced_library_ids_needs_manage_permission(
    client: TestClient,
) -> None:
    """与 `POST /mixcut/assets` 同权限：只有读权限的账号拿不到已添加集合。"""
    from library_support import make_user

    admin = admin_headers(client)
    _, read_headers = make_user(client, admin, ["mixcut:asset:read"])

    forbidden = client.get(f"{API}/mixcut/referenced-library-ids", headers=read_headers)
    assert forbidden.status_code == 403, forbidden.text
    assert client.get(f"{API}/mixcut/referenced-library-ids", headers=admin).status_code == 200


def test_readable_asset_id_query_matches_readable_ids(client: TestClient) -> None:
    """SQL 判据 `readable_clause` 必须与 Python 的 `readable_ids` 逐行对账。

    矩阵：owner / team / group / case / 封装继承 可读；personal（非本人）/ draft /
    trash 不可读。SQLite 只做本地快跑，通过依据是专用 PG 上的这份用例
    （CI 的 `postgres-mixcut` job 跑本文件）。
    """
    from library_support import insert_asset, make_group, make_user

    from core.context import CurrentUser
    from core.ports.library_lookup import get_library_lookup
    from db.session import get_session_factory
    from modules.library.models import LibraryAssetGroup, LibraryPackItem

    admin = admin_headers(client)
    owner, _ = make_user(client, admin, [])
    other, _ = make_user(client, admin, [])
    group = make_group(client, admin, [owner["id"], other["id"]])

    a_personal = insert_asset(
        owner_id=owner["id"], visibility="personal", state="active"
    )
    a_team = insert_asset(owner_id=owner["id"], visibility="team", state="active")
    a_group = insert_asset(owner_id=owner["id"], visibility="group", state="active")
    a_case = insert_asset(
        owner_id=owner["id"], visibility="personal", state="active", purpose="case"
    )
    a_draft = insert_asset(owner_id=owner["id"], visibility="personal", state="draft")
    a_trash = insert_asset(owner_id=owner["id"], visibility="personal", state="trash")
    pack_member = insert_asset(
        owner_id=owner["id"], visibility="personal", state="active"
    )
    pack = insert_asset(
        owner_id=owner["id"], kind="pack", visibility="team", state="active"
    )
    all_ids = [
        a_personal,
        a_team,
        a_group,
        a_case,
        a_draft,
        a_trash,
        pack_member,
    ]

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(LibraryAssetGroup(asset_id=a_group, group_id=group["id"]))
            session.add(LibraryPackItem(pack_id=pack, asset_id=pack_member, position=0))
            await session.commit()

            actor = CurrentUser(id=other["id"], name=other["username"])
            lookup = get_library_lookup()

            stmt = await lookup.readable_asset_id_query(session, actor)
            sql_ids = set(await session.scalars(stmt)) & set(all_ids)
            python_ids = await lookup.readable_ids(session, actor, all_ids)

            assert sql_ids == python_ids
            assert sql_ids == {a_team, a_group, a_case, pack_member}
            assert a_personal not in sql_ids
            assert a_draft not in sql_ids
            assert a_trash not in sql_ids

    asyncio.run(run())


def _visibility_segment(
    *, include: list[str] | None = None, exclude: list[str] | None = None
) -> dict:
    return {
        "key": "s1",
        "categoryId": "cat_front",
        "tagIds": [],
        "folderIds": [],
        "includeAssetIds": include or [],
        "excludeAssetIds": exclude or [],
    }


def _visibility_config(segment: dict) -> dict:
    return {"segments": [segment], "limits": {"assetMaxUsesPerOrder": 1}}


def _video_asset(
    owner_id: str, name: str, *, visibility: str = "personal", cover_key: str = ""
) -> str:
    from library_support import insert_asset

    return insert_asset(
        name=name,
        kind="video",
        mime_type="video/mp4",
        size_bytes=1024,
        cover_key=cover_key,
        duration=2.0,
        width=64,
        height=64,
        has_audio=False,
        owner_id=owner_id,
        visibility=visibility,
        state="active",
    )


def _visibility_users(
    client: TestClient, admin: dict[str, str]
) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    from library_support import make_user

    owner, owner_headers = make_user(
        client,
        admin,
        ["mixcut:asset:read", "mixcut:asset:manage", "mixcut:order:create"],
    )
    _, other_headers = make_user(
        client,
        admin,
        ["mixcut:asset:read", "mixcut:order:create"],
    )
    return owner, owner_headers, other_headers


def test_mixcut_pool_includes_assets_owned_by_other_users(client: TestClient) -> None:
    """混剪素材库全员可见：B 能使用 A 的私有原片估算、建单与查看池明细（2026-12-17 决策）。"""
    admin = admin_headers(client)
    owner, owner_headers, other_headers = _visibility_users(client, admin)
    product = _create_product(client, admin, f"全员可见-{suffix()}")
    asset_id = _video_asset(owner["id"], f"private-{suffix()}.mp4")
    _add_reference(client, owner_headers, asset_id, product_id=product)
    config = _visibility_config(_visibility_segment())

    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json={"productId": product, "config": config, "cutCount": 1},
        headers=other_headers,
    )
    assert estimate.status_code == 200, estimate.text
    data = estimate.json()["data"]
    assert data["segments"][0]["candidateCount"] == 1
    assert data["maxCuts"] >= 1

    preview = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _visibility_segment()},
        headers=other_headers,
    )
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()["data"]
    assert preview_data["scopeCount"] == 1
    assert preview_data["eligibleCount"] == 1
    assert [item["libraryAssetId"] for item in preview_data["scopeAssets"]] == [asset_id]

    created = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product, "config": config, "cutCount": 1},
        headers=other_headers,
    )
    assert created.status_code in (200, 201), created.text


def test_mixcut_pool_preview_includes_all_active_assets(client: TestClient) -> None:
    """pool-preview 对 A 私有与 team 原片一视同仁，都出现在范围明细里。"""
    admin = admin_headers(client)
    owner, owner_headers, other_headers = _visibility_users(client, admin)
    product = _create_product(client, admin, f"池预览-{suffix()}")
    private_id = _video_asset(owner["id"], f"private-{suffix()}.mp4")
    shared_id = _video_asset(owner["id"], f"shared-{suffix()}.mp4", visibility="team")
    _add_reference(client, owner_headers, private_id, product_id=product)
    _add_reference(client, owner_headers, shared_id, product_id=product)

    preview = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _visibility_segment()},
        headers=other_headers,
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    assert data["scopeCount"] == 2
    assert data["eligibleCount"] == 2
    assert {item["libraryAssetId"] for item in data["scopeAssets"]} == {private_id, shared_id}


def test_mixcut_manual_include_accepts_other_users_asset(client: TestClient) -> None:
    """手动补充不再因资产库不可读被拒：B 可以补充 A 的私有原片，exclude 也正常。"""
    admin = admin_headers(client)
    owner, owner_headers, other_headers = _visibility_users(client, admin)
    product = _create_product(client, admin, f"手动补充-{suffix()}")
    asset_id = _video_asset(owner["id"], f"private-{suffix()}.mp4")
    _add_reference(client, owner_headers, asset_id, product_id=product)

    allowed = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product,
            "config": _visibility_config(_visibility_segment(include=[asset_id])),
            "cutCount": 1,
        },
        headers=other_headers,
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["data"]["segments"][0]["candidateCount"] == 1

    excluded = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product,
            "config": _visibility_config(_visibility_segment(exclude=[asset_id])),
            "cutCount": 1,
        },
        headers=other_headers,
    )
    assert excluded.status_code == 200, excluded.text


def test_mixcut_estimate_empty_pool_when_original_trashed(client: TestClient) -> None:
    """原片进了回收站：候选池不含它（引用行还在也一样），estimate 返回空池而不是 500。"""
    import asyncio

    from sqlalchemy import update

    from db.session import get_session_factory
    from modules.library.models import LibraryAsset

    admin = admin_headers(client)
    owner, owner_headers, other_headers = _visibility_users(client, admin)
    product = _create_product(client, admin, f"空池-{suffix()}")
    asset_id = _video_asset(owner["id"], f"private-{suffix()}.mp4")
    _add_reference(client, owner_headers, asset_id, product_id=product)

    async def trash() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(LibraryAsset).where(LibraryAsset.id == asset_id).values(state="trash")
            )
            await session.commit()

    asyncio.run(trash())
    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product,
            "config": _visibility_config(_visibility_segment()),
            "cutCount": 1,
        },
        headers=other_headers,
    )
    assert estimate.status_code == 200, estimate.text
    data = estimate.json()["data"]
    segment = data["segments"][0]
    assert segment["candidateCount"] == 0
    assert segment["maxCuts"] == 0
    assert segment["minDurationSec"] is None
    assert segment["maxDurationSec"] is None
    assert data["minDurationSec"] is None
    assert data["maxDurationSec"] is None


def test_mixcut_products_previews_include_all_mixcut_assets(client: TestClient) -> None:
    """产品墙预览与引用列表对同样有 mixcut:asset:read 的账号一致，封面走混剪专用缩略图端点。"""
    admin = admin_headers(client)
    owner, owner_headers, other_headers = _visibility_users(client, admin)
    product = _create_product(client, admin, f"预览一致-{suffix()}")
    asset_id = _video_asset(
        owner["id"],
        f"preview-{suffix()}.mp4",
        cover_key="library/covers/preview-test.jpg",
    )
    _add_reference(client, owner_headers, asset_id, product_id=product)

    def product_out(headers: dict[str, str]) -> dict[str, Any]:
        response = client.get(f"{API}/mixcut/products", headers=headers)
        assert response.status_code == 200, response.text
        items = response.json()["data"]
        return next(item for item in items if item["id"] == product)

    mine = product_out(owner_headers)
    assert len(mine["previewAssets"]) == 1
    assert mine["assetCount"] == 1

    theirs = product_out(other_headers)
    assert len(theirs["previewAssets"]) == 1
    assert theirs["assetCount"] == 1
    preview = theirs["previewAssets"][0]
    assert preview["coverUrl"].endswith(
        f"/mixcut/assets/{preview['referenceId']}/thumbnail"
    )

    listed = client.get(
        f"{API}/mixcut/assets", params={"productId": product}, headers=other_headers
    )
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 1
    assert [item["libraryAssetId"] for item in page["items"]] == [asset_id]
    item = page["items"][0]
    assert item["coverUrl"].endswith(f"/mixcut/assets/{item['id']}/thumbnail")
    assert item["streamUrl"].endswith(f"/mixcut/assets/{item['id']}/stream")


def test_mixcut_referenced_media_readable_by_other_mixcut_user(client: TestClient) -> None:
    """B 有 mixcut:asset:read 即可读 A 私有原片的混剪缩略图/派生流；资产库 ACL 与引用定位不变。"""
    from library_support import insert_asset, make_user, put_blob

    from modules.library.service import clip_key

    admin = admin_headers(client)
    owner, owner_headers, other_headers = _visibility_users(client, admin)
    product = _create_product(client, admin, f"媒体-{suffix()}")
    digest = "a" * 64
    cover_key = f"mixcut-media/cover-{digest[:8]}.jpg"
    put_blob("mixcut-media/source-secret.mp4", b"original-video", "video/mp4")
    put_blob(cover_key, b"cover-bytes", "image/jpeg")
    put_blob(clip_key(digest), b"derived-video", "video/mp4")
    asset_id = insert_asset(
        name=f"media-{suffix()}.mp4",
        kind="video",
        mime_type="video/mp4",
        owner_id=owner["id"],
        visibility="personal",
        state="active",
        storage_key="mixcut-media/source-secret.mp4",
        cover_key=cover_key,
        sha256=digest,
        size_bytes=14,
        duration=2.0,
        width=64,
        height=64,
    )
    _add_reference(client, owner_headers, asset_id, product_id=product)
    ref = _references(client, owner_headers, libraryAssetId=asset_id)[0]

    thumb = client.get(f"{API}/mixcut/assets/{ref['id']}/thumbnail", headers=other_headers)
    assert thumb.status_code == 200, thumb.text
    assert thumb.headers["content-type"].startswith("image/jpeg")
    assert thumb.content == b"cover-bytes"

    stream = client.get(f"{API}/mixcut/assets/{ref['id']}/stream", headers=other_headers)
    assert stream.status_code == 200, stream.text
    assert stream.content == b"derived-video"

    # 资产库自己的权限不动：B 直接走资产库接口仍被拒（无 library:read 403，有权限也会被 ACL 挡）；
    # 混剪通道只按引用 id 定位
    direct = client.get(f"{API}/library/assets/{asset_id}/thumbnail", headers=other_headers)
    assert direct.status_code in (403, 404)
    wrong = client.get(f"{API}/mixcut/assets/{asset_id}/stream", headers=other_headers)
    assert wrong.status_code == 404

    # 没有任何混剪权限的账号仍拿不到混剪媒体
    _, no_perm = make_user(client, admin, [])
    denied = client.get(f"{API}/mixcut/assets/{ref['id']}/thumbnail", headers=no_perm)
    assert denied.status_code == 403

    # 任务中心 / 审片卡片：只有审片权限的账号也能取缩略图（封面），视频流仍只给素材读
    _, reviewer = make_user(client, admin, ["mixcut:review"])
    thumb_by_reviewer = client.get(
        f"{API}/mixcut/assets/{ref['id']}/thumbnail", headers=reviewer
    )
    assert thumb_by_reviewer.status_code == 200, thumb_by_reviewer.text
    stream_by_reviewer = client.get(
        f"{API}/mixcut/assets/{ref['id']}/stream", headers=reviewer
    )
    assert stream_by_reviewer.status_code == 403


def test_mixcut_segment_counts_follow_config_order(client: TestClient) -> None:
    """segmentCounts 按该单 config.segments 的顺序输出，而不是字典序。

    段 key 可以是随机的（`s_${random}`），字典序与界面段顺序无关；快照表没有
    顺序列，GROUP BY 在 PG 下也不保证返回顺序。这里用 6 个逆字典序 key 的配置
    钉住「按 config 顺序」：只加 SQL ORDER BY 或完整回退都会返回字典序而失败。
    """
    headers = admin_headers(client)
    product = _create_product(client, headers, f"段序产品-{suffix()}")
    ids = [
        upload_image(client, API, headers, name=f"seg-order-{suffix()}-{i}.mp4")["id"]
        for i in range(6)
    ]
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": ids, "categoryId": "cat_front", "productId": product},
        headers=headers,
    )
    assert added.status_code == 201, added.text

    # 配置顺序与字典序相反：当前实现（GROUP BY 无 ORDER BY）在 SQLite 上按字典序
    # 返回 seg_01..seg_06，本断言会失败；PG 复用库下 HashAggregate 更不保证顺序。
    keys = ["seg_06", "seg_05", "seg_04", "seg_03", "seg_02", "seg_01"]
    config = {
        "segments": [{"key": key, "categoryId": "cat_front", "tagIds": []} for key in keys],
        "limits": {"assetMaxUsesPerOrder": 1},
    }
    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json={"productId": product, "config": config, "cutCount": 1},
        headers=headers,
    )
    assert estimate.status_code == 200, estimate.text
    assert [item["segmentKey"] for item in estimate.json()["data"]["segments"]] == keys

    created = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product, "config": config, "cutCount": 1},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    expected = [{"segmentKey": key, "libraryAssetCount": 6} for key in keys]
    assert order["segmentCounts"] == expected

    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["segmentCounts"] == expected

    listed = client.get(f"{API}/mixcut/orders", headers=headers)
    assert listed.status_code == 200, listed.text
    row = next(item for item in listed.json()["data"]["items"] if item["id"] == order["id"])
    assert row["segmentCounts"] == expected
