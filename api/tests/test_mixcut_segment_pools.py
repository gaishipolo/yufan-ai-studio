"""段级候选池与冻结（ticket 04）。

一段的候选池 = 工单产品 + 段类别（硬边界）+ 文件夹子树 / 标签（软边界），
按素材库原片去重，下单时冻结进快照。这里全部走 HTTP 接口验证外部行为：

- 硬边界：别的产品、别的类别都不进池；
- 软边界：文件夹含子树、标签组内 OR、空标签不过滤、两者取交集；
- 去重：同一原片多条引用只算一条，快照按 `(order, segment, library_asset_id)` 唯一；
- 快照：落库后加素材/改目录不影响已下的工单，列表只回每段计数；
- 上限与子树开关：只从运维配置访问器读，改值即时生效。
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import upload_image as upload_library_image
from library_support import upload_mixcut_video as upload_image
from sqlalchemy.exc import IntegrityError

from modules.mixcut import scope_config as sc

API = "/api/v1"


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _seed_library_assets(count: int, *, owner_id: str, label: str) -> list[str]:
    """直接造一批可用原片（素材库行），给「池子比 limit 大」的用例用。

    上传接口有 20 条/分钟的闸门，250 条走不了 HTTP；这里只跳过「造原片」这一步，
    引用仍然走 `POST /mixcut/assets` —— 要验的是池子解析，不是上传。
    """
    from db.session import get_session_factory
    from modules.library.models import LibraryAsset

    async def run() -> list[str]:
        async with get_session_factory()() as session:
            rows = [
                LibraryAsset(
                    name=f"seed-{label}-{index:03d}.mp4",
                    kind="video",
                    mime_type="video/mp4",
                    size_bytes=1024,
                    duration=1.0,
                    width=64,
                    height=64,
                    has_audio=False,
                    owner_id=owner_id,
                    visibility="personal",
                    state="active",
                )
                for index in range(count)
            ]
            session.add_all(rows)
            await session.commit()
            return [row.id for row in rows]

    return asyncio.run(run())


def _add_many(
    client: TestClient,
    headers: dict[str, str],
    library_ids: list[str],
    *,
    product_id: str,
    folder_id: str = "",
) -> None:
    """批量建引用：接口一次最多 200 个原片 id。"""
    for start in range(0, len(library_ids), 100):
        _add(
            client,
            headers,
            library_ids[start : start + 100],
            product_id=product_id,
            folder_id=folder_id,
        )


def _product(client: TestClient, headers: dict[str, str], label: str = "产品") -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"{label}-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _folder(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    name: str,
    parent_id: str = "",
) -> str:
    response = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": parent_id, "name": name},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _tag(
    client: TestClient,
    headers: dict[str, str],
    label: str = "标签",
    category_id: str = "cat_front",
) -> str:
    response = client.post(
        f"{API}/mixcut/tags",
        json={
            "name": f"{label}-{_suffix()}",
            "sortOrder": 60,
            "categoryId": category_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _upload(client: TestClient, headers: dict[str, str], count: int, label: str) -> list[str]:
    suffix = _suffix()
    return [
        upload_image(
            client,
            API,
            headers,
            name=f"pool-{label}-{suffix}-{index}.png",
            color=f"#{uuid.uuid4().hex[:6]}",
        )["id"]
        for index in range(count)
    ]


def _add(
    client: TestClient,
    headers: dict[str, str],
    library_ids: list[str],
    *,
    product_id: str,
    category_id: str = "cat_front",
    folder_id: str = "",
    tag_ids: list[str] | None = None,
) -> None:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": library_ids,
            "categoryId": category_id,
            "productId": product_id,
            "folderId": folder_id,
            "tagIds": tag_ids or [],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _segment(
    key: str = "s1",
    *,
    category_id: str = "cat_front",
    tag_ids: list[str] | None = None,
    folder_ids: list[str] | None = None,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
) -> dict:
    return {
        "key": key,
        "categoryId": category_id,
        "tagIds": tag_ids or [],
        "folderIds": folder_ids or [],
        "includeAssetIds": include or [],
        "excludeAssetIds": exclude or [],
    }


def _order_body(
    product_id: str,
    segments: list[dict],
    *,
    cut_count: int = 1,
    limits: dict | None = None,
    reuse_order_id: str | None = None,
) -> dict:
    body: dict = {
        "productId": product_id,
        "config": {
            "segments": segments,
            "limits": limits or {"assetMaxUsesPerOrder": 1},
        },
        "cutCount": cut_count,
    }
    if reuse_order_id:
        body["reuseOrderId"] = reuse_order_id
    return body


def _estimate(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    segments: list[dict],
    *,
    cut_count: int = 1,
    limits: dict | None = None,
) -> dict:
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(
            product_id, segments, cut_count=cut_count, limits=limits
        ),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _create(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    segments: list[dict],
    *,
    cut_count: int = 1,
    limits: dict | None = None,
    reuse_order_id: str | None = None,
) -> dict:
    response = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product_id,
            segments,
            cut_count=cut_count,
            limits=limits,
            reuse_order_id=reuse_order_id,
        ),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


# --------------------------------------------------------------------------- #
# 硬边界：产品 + 类别
# --------------------------------------------------------------------------- #
def test_product_and_category_are_hard_boundaries(client: TestClient) -> None:
    headers = admin_headers(client)
    product_a = _product(client, headers, "硬边界A")
    product_b = _product(client, headers, "硬边界B")

    a_front = _upload(client, headers, 1, "a-front")
    a_back = _upload(client, headers, 1, "a-back")
    b_front = _upload(client, headers, 1, "b-front")
    _add(client, headers, a_front, product_id=product_a, category_id="cat_front")
    _add(client, headers, a_back, product_id=product_a, category_id="cat_back")
    _add(client, headers, b_front, product_id=product_b, category_id="cat_front")

    assert _estimate(client, headers, product_a, [_segment()])["segments"][0][
        "candidateCount"
    ] == 1, "别的产品的 cat_front 不能进池"
    assert _estimate(
        client, headers, product_a, [_segment(category_id="cat_back")]
    )["segments"][0]["candidateCount"] == 1
    assert _estimate(client, headers, product_b, [_segment()])["segments"][0][
        "candidateCount"
    ] == 1

    unknown = client.post(
        f"{API}/mixcut/orders/estimate",
        json={"productId": "missing", "config": {"segments": [_segment()]}, "cutCount": 1},
        headers=headers,
    )
    assert unknown.status_code == 404, unknown.text


def test_unclassified_assets_stay_out_of_segment_pools(client: TestClient) -> None:
    """未分类素材不进类别候选池：不能估算进池，也不能被手动补充进段范围。"""
    headers = admin_headers(client)
    product = _product(client, headers, "未分类池")
    classified = _upload(client, headers, 1, "classified")
    pending = _upload(client, headers, 1, "unclassified")
    _add(client, headers, classified, product_id=product, category_id="cat_front")
    created = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": pending, "productId": product},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    estimate = _estimate(client, headers, product, [_segment()])
    assert estimate["segments"][0]["candidateCount"] == 1, "未分类素材不算候选"
    assert estimate["maxCuts"] == 1

    preview = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment()},
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    ids = {
        item["libraryAssetId"]
        for item in preview.json()["data"]["scopeAssets"]
        + preview.json()["data"]["outsideAssets"]
    }
    assert pending[0] not in ids
    assert classified[0] in ids

    manual = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, [_segment(include=pending)]),
        headers=headers,
    )
    assert manual.status_code == 400, "未分类素材不能手动补充进段范围"


def _insert_reference(
    product_id: str, category_id: str, library_asset_id: str, owner_id: str
) -> str:
    """直接落一条剪辑库引用：加入接口现在只收视频，图片引用只能这样造。"""
    from core.ports.library_lookup import get_library_lookup
    from db.session import get_session_factory
    from modules.mixcut.models import MixcutAsset
    from modules.mixcut.service import refresh_asset_projections

    async def run() -> str:
        async with get_session_factory()() as session:
            row = MixcutAsset(
                library_asset_id=library_asset_id,
                product_id=product_id,
                folder_id="",
                category_id=category_id,
                created_by=owner_id,
            )
            session.add(row)
            await session.flush()
            await refresh_asset_projections(
                session, get_library_lookup(), [library_asset_id]
            )
            await session.commit()
            return row.id

    return asyncio.run(run())


def test_non_video_references_stay_out_of_segment_pools(client: TestClient) -> None:
    """剪辑素材库只收视频：历史遗留的图片引用不进候选池，计数也要对得上。

    加入接口现在直接拒非视频，但规则之前入库的图片引用还在库里。候选池不能收
    它们 —— 估算说有几条候选，真建单时就得能挑出几条；计数与明细不能各说各话。
    """
    headers = admin_headers(client)
    owner_id = _admin_id(client, headers)
    product = _product(client, headers, "只收视频")

    video_id = _upload(client, headers, 1, "video")[0]
    _add(client, headers, [video_id], product_id=product, category_id="cat_front")
    image = upload_library_image(
        client,
        API,
        headers,
        name=f"legacy-image-{_suffix()}.png",
        color=f"#{uuid.uuid4().hex[:6]}",
    )
    _insert_reference(product, "cat_front", image["id"], owner_id)

    estimate = _estimate(client, headers, product, [_segment()])
    assert estimate["segments"][0]["candidateCount"] == 1, "图片引用不算候选"

    preview = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment()},
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    assert data["scopeCount"] == 1, "范围内总数不能把图片算进去"
    assert data["eligibleCount"] == 1, "可补充范围的总大小同样只算视频"
    assert {item["libraryAssetId"] for item in data["scopeAssets"]} == {video_id}

    limited = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment(), "limit": 1},
        headers=headers,
    )
    assert limited.status_code == 200, limited.text
    limited_data = limited.json()["data"]
    assert [item["libraryAssetId"] for item in limited_data["scopeAssets"]] == [video_id], (
        "图片不能占掉窗口名额：limit=1 时也要拿到那条视频"
    )

    manual = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, [_segment(include=[image["id"]])]),
        headers=headers,
    )
    assert manual.status_code == 400, manual.text
    assert manual.json()["details"]["assetIds"] == [image["id"]], (
        "手动补充一条图片要被点名拒绝，不能悄悄把它算进范围"
    )


def test_order_requires_a_product(client: TestClient) -> None:
    headers = admin_headers(client)
    missing = client.post(
        f"{API}/mixcut/orders",
        json={"config": {"segments": [_segment()]}, "cutCount": 1},
        headers=headers,
    )
    assert missing.status_code == 422, "产品是工单必选项，缺了要在入参就被拦住"


def test_framework_is_product_agnostic_and_reusable(client: TestClient) -> None:
    """框架只存配方：工单产品不进框架，同一份框架可以拿到别的产品上复用。"""
    headers = admin_headers(client)
    framework = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"跨产品框架-{_suffix()}",
            # 旧字段与工单级字段混进来：必须被剥掉，而不是存进配方
            "config": {
                "segments": [
                    {
                        "key": "s1",
                        "categoryId": "cat_front",
                        "tagIds": [],
                        "mode": "manual",
                        "assetIds": ["lib_legacy"],
                        "folderIds": ["folder_legacy"],
                    }
                ],
                "limits": {"assetMaxUsesPerOrder": 1},
                "productId": "prod_legacy",
            },
        },
        headers=headers,
    )
    assert framework.status_code == 201, framework.text
    config = framework.json()["data"]["config"]
    assert config["schemaVersion"] == 2
    assert "productId" not in config
    segment = config["segments"][0]
    assert "mode" not in segment and "assetIds" not in segment
    assert "folderIds" not in segment, "框架不存文件夹，才能跨产品复用"

    orders: list[tuple[str, set[str], dict]] = []
    for label in ("甲", "乙"):
        product = _product(client, headers, f"复用{label}")
        ids = _upload(client, headers, 2, f"reuse-{label}")
        _add(client, headers, ids, product_id=product)
        created = client.post(
            f"{API}/mixcut/orders",
            json={
                "productId": product,
                "frameworkId": framework.json()["data"]["id"],
                "cutCount": 1,
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        order = created.json()["data"]
        assert order["productId"] == product
        assert order["frameworkId"] == framework.json()["data"]["id"]
        assert order["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 2}]
        orders.append((product, set(ids), order))

    assert len(orders) == 2, "同一份框架在两个产品上各出一单"
    for product, ids, order in orders:
        picked = {pick["assetId"] for cut in order["cuts"] for pick in cut["picks"]}
        assert len(picked) == 1, "一条成片一段只挑一块"
        assert picked <= ids, f"产品 {product} 的候选池不能串进别的产品的素材"
        assert order["config"]["segments"][0]["key"] == "s1"


# --------------------------------------------------------------------------- #
# 软边界：文件夹子树 + 标签
# --------------------------------------------------------------------------- #
def test_folder_scope_includes_descendants_and_intersects_with_tags(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "软边界")
    root = _folder(client, headers, product, "根目录")
    child = _folder(client, headers, product, "子目录", parent_id=root)
    other = _folder(client, headers, product, "另一棵")
    tag_a = _tag(client, headers, "标签A")
    tag_b = _tag(client, headers, "标签B")

    root_only = _upload(client, headers, 1, "root")
    in_child = _upload(client, headers, 1, "child")
    elsewhere = _upload(client, headers, 1, "other")
    untagged = _upload(client, headers, 1, "untagged")
    _add(client, headers, root_only, product_id=product, folder_id=root, tag_ids=[tag_a])
    _add(client, headers, in_child, product_id=product, folder_id=child, tag_ids=[tag_b])
    _add(client, headers, elsewhere, product_id=product, folder_id=other, tag_ids=[tag_a])
    _add(client, headers, untagged, product_id=product, folder_id=root)

    def count(**kwargs) -> int:
        return _estimate(client, headers, product, [_segment(**kwargs)])["segments"][0][
            "candidateCount"
        ]

    assert count() == 4, "不选文件夹/标签 = 整个产品该类别"
    assert count(folder_ids=[root]) == 3, "父目录要连带子目录"
    assert count(folder_ids=[child]) == 1
    assert count(folder_ids=[root, other]) == 4, "多选 = 子树并集"
    assert count(folder_ids=[root], tag_ids=[tag_a]) == 1, "文件夹与标签取交集"
    assert count(tag_ids=[tag_a, tag_b]) == 3, "标签多选是组内 OR"
    assert count(tag_ids=[tag_a]) == 2


def test_subtree_switch_comes_from_ops_config(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "子树开关")
    root = _folder(client, headers, product, "根")
    child = _folder(client, headers, product, "子", parent_id=root)
    _add(client, headers, _upload(client, headers, 1, "r"), product_id=product, folder_id=root)
    _add(client, headers, _upload(client, headers, 1, "c"), product_id=product, folder_id=child)

    assert _estimate(
        client, headers, product, [_segment(folder_ids=[root])]
    )["segments"][0]["candidateCount"] == 2

    # 改运维配置不需要改调用方：访问器下一次调用就读到新值
    monkeypatch.setenv(sc.DESCENDANTS_KEY, "false")
    assert sc.get_scope_limits().folder_include_descendants is False
    assert _estimate(
        client, headers, product, [_segment(folder_ids=[root])]
    )["segments"][0]["candidateCount"] == 1, "关掉默认子树后只算目录本身"


def test_single_segment_pool_limit_falls_back_to_ops_config(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "上限")
    ids = _upload(client, headers, 3, "limit")
    _add(client, headers, ids, product_id=product)

    monkeypatch.setenv(sc.POOL_KEY, "2")
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json={"productId": product, "config": {"segments": [_segment()]}, "cutCount": 1},
        headers=headers,
    )
    assert response.status_code == 413, response.text
    message = response.json()
    assert message["details"]["count"] == 3
    assert message["details"]["maxPool"] == 2
    assert message["details"]["hardCount"] == 3, "去掉软边界还是超限：提示别说错方向"

    created = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product, "config": {"segments": [_segment()]}, "cutCount": 1},
        headers=headers,
    )
    assert created.status_code == 413, "超限时不能悄悄截断池子"
    listed = client.get(f"{API}/mixcut/orders", headers=headers).json()["data"]["items"]
    assert not any(item["productId"] == product for item in listed)


# --------------------------------------------------------------------------- #
# 去重与快照
# --------------------------------------------------------------------------- #
def test_duplicate_references_collapse_to_one_library_asset(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "去重")
    root = _folder(client, headers, product, "根")
    child = _folder(client, headers, product, "子", parent_id=root)
    shared, other = _upload(client, headers, 2, "dup")

    _add(client, headers, [shared], product_id=product, folder_id=root)
    _add(client, headers, [shared], product_id=product, folder_id=child)
    _add(client, headers, [other], product_id=product, folder_id=root)

    estimate = _estimate(client, headers, product, [_segment(folder_ids=[root])])
    assert estimate["segments"][0]["candidateCount"] == 2, "同一原片两条引用只算一条"

    order = _create(client, headers, product, [_segment(folder_ids=[root])])
    assert order["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 2}]

    async def snapshot_rows() -> list[tuple[str, str]]:
        from sqlalchemy import select

        from db.session import get_session_factory
        from modules.mixcut.models import MixcutSegmentPool

        async with get_session_factory()() as session:
            rows = (
                await session.execute(
                    select(
                        MixcutSegmentPool.library_asset_id,
                        MixcutSegmentPool.mixcut_asset_id,
                    ).where(MixcutSegmentPool.order_id == order["id"])
                )
            ).all()
            return [(str(row[0]), str(row[1])) for row in rows]

    import asyncio

    rows = asyncio.run(snapshot_rows())
    assert sorted(library_id for library_id, _ in rows) == sorted([shared, other])
    assert all(reference_id for _, reference_id in rows), "快照要记代表引用 id"

    duplicate = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product,
            "config": {
                "segments": [_segment(tag_ids=[_tag(client, headers, "独占")])]
            },
            "cutCount": 1,
        },
        headers=headers,
    )
    assert duplicate.status_code == 200

    async def insert_duplicate() -> None:
        from db.session import get_session_factory
        from modules.mixcut.models import MixcutSegmentPool

        async with get_session_factory()() as session:
            session.add(
                MixcutSegmentPool(
                    order_id=order["id"],
                    segment_key="s1",
                    library_asset_id=shared,
                    mixcut_asset_id="",
                )
            )
            await session.commit()

    with pytest.raises(IntegrityError):
        asyncio.run(insert_duplicate())


def test_snapshot_is_frozen_and_list_returns_counts_only(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "冻结")
    first, second = _upload(client, headers, 2, "frozen")
    _add(client, headers, [first, second], product_id=product)

    order = _create(client, headers, product, [_segment()], cut_count=1)
    assert order["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 2}]
    assert order["config"]["schemaVersion"] == 2
    assert "scopeAssetIds" not in order, "旧的工单级 500 条范围已删除"
    assert all("assetIds" not in segment for segment in order["config"]["segments"])

    # 下单之后再加素材：新工单能看到，已下的工单仍按快照算
    extra = _upload(client, headers, 1, "late")
    _add(client, headers, extra, product_id=product)
    assert _estimate(client, headers, product, [_segment()])["segments"][0][
        "candidateCount"
    ] == 3
    frozen = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["data"]["segmentCounts"] == [
        {"segmentKey": "s1", "libraryAssetCount": 2}
    ]

    listed = client.get(f"{API}/mixcut/orders", headers=headers).json()["data"]["items"]
    row = next(item for item in listed if item["id"] == order["id"])
    assert row["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 2}]
    assert "libraryAssetIds" not in row and "pools" not in row, "列表不返回大池"


def test_draft_edit_refreezes_the_snapshot(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "改草稿")
    first = _upload(client, headers, 1, "draft")
    _add(client, headers, first, product_id=product)
    order = _create(client, headers, product, [_segment()])
    assert order["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 1}]

    second = _upload(client, headers, 1, "draft2")
    _add(client, headers, second, product_id=product)
    patched = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"cutCount": 1},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["segmentCounts"] == [
        {"segmentKey": "s1", "libraryAssetCount": 2}
    ], "草稿改了范围要重新冻结，不能沿用旧快照"


# --------------------------------------------------------------------------- #
# 估算口径
# --------------------------------------------------------------------------- #
def test_estimate_reports_counts_max_cuts_and_shortage(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "估算")
    _add(client, headers, _upload(client, headers, 3, "est"), product_id=product)

    estimate = _estimate(
        client,
        headers,
        product,
        [_segment("s1"), _segment("s2")],
        cut_count=2,
        limits={"assetMaxUsesPerOrder": 1},
    )
    assert estimate["maxCuts"] == 1
    assert [
        (item["segmentKey"], item["candidateCount"], item["maxCuts"], item["shortage"])
        for item in estimate["segments"]
    ] == [("s1", 3, 3, 0), ("s2", 3, 3, 0)]
    assert estimate["shortages"] == [
        {
            "segmentKey": "s2",
            "available": 3,
            "missing": 1,
            "reason": "在单段或单条时长上限内凑不出可用组合",
        }
    ], "整单做 2 条时，第二段先不够用"


def test_folders_must_belong_to_the_order_product(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "归属A")
    other = _product(client, headers, "归属B")
    foreign = _folder(client, headers, other, "别家目录")
    _add(client, headers, _upload(client, headers, 1, "owned"), product_id=product)

    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product,
            "config": {"segments": [_segment(folder_ids=[foreign])]},
            "cutCount": 1,
        },
        headers=headers,
    )
    assert response.status_code == 404, response.text
    assert response.json()["details"]["productId"] == product


def test_manual_include_crosses_soft_boundaries_but_not_hard_ones(
    client: TestClient,
) -> None:
    """补充可以越过文件夹/标签，但越不过产品与类别；补充数要如实回传。"""
    headers = admin_headers(client)
    product = _product(client, headers, "补充")
    other_product = _product(client, headers, "补充别家")
    root = _folder(client, headers, product, "根")
    tag = _tag(client, headers, "补充标签")

    in_scope = _upload(client, headers, 1, "scope")[0]
    outside = _upload(client, headers, 1, "outside")[0]
    wrong_category = _upload(client, headers, 1, "wrong-cat")[0]
    foreign = _upload(client, headers, 1, "foreign")[0]
    _add(client, headers, [in_scope], product_id=product, folder_id=root, tag_ids=[tag])
    _add(client, headers, [outside], product_id=product)  # 同产品同类别，但没目录/标签
    _add(client, headers, [wrong_category], product_id=product, category_id="cat_back")
    _add(client, headers, [foreign], product_id=other_product)

    scoped = _segment(folder_ids=[root], tag_ids=[tag])
    assert _estimate(client, headers, product, [scoped])["segments"][0][
        "candidateCount"
    ] == 1, "基线：只算范围内的那条"

    included = _segment(folder_ids=[root], tag_ids=[tag], include=[outside])
    estimate = _estimate(client, headers, product, [included])["segments"][0]
    assert estimate["candidateCount"] == 2, "补充可以越过文件夹/标签"
    assert estimate["includeCount"] == 1
    assert estimate["excludeCount"] == 0

    for asset_id in (wrong_category, foreign):
        response = client.post(
            f"{API}/mixcut/orders/estimate",
            json=_order_body(
                product,
                [_segment(folder_ids=[root], tag_ids=[tag], include=[asset_id])],
            ),
            headers=headers,
        )
        assert response.status_code == 400, response.text
        details = response.json()["details"]
        assert details["assetIds"] == [asset_id], "越界的补充要点名是哪条"
        assert details["segment"] == "s1"
        assert "素材" in details["reason"]

    order = _create(
        client,
        headers,
        product,
        [_segment(folder_ids=[root], tag_ids=[tag], include=[outside])],
    )
    assert order["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 2}]
    assert order["config"]["segments"][0]["includeAssetIds"] == [outside], "补充要落在工单配置里"
    picked = {pick["assetId"] for cut in order["cuts"] for pick in cut["picks"]}
    assert picked <= {in_scope, outside}, "补充进池，但硬边界外的素材仍然进不来"


def test_manual_exclude_wins_over_include_and_counts_are_reported(
    client: TestClient,
) -> None:
    """取消按原片生效（同一原片的多条引用一起消失），并在候选数与快照里体现。"""
    headers = admin_headers(client)
    product = _product(client, headers, "取消")
    root = _folder(client, headers, product, "根")
    child = _folder(client, headers, product, "子", parent_id=root)
    shared, kept, outside = _upload(client, headers, 3, "exclude")
    _add(client, headers, [shared], product_id=product, folder_id=root)
    _add(client, headers, [shared], product_id=product, folder_id=child)
    _add(client, headers, [kept], product_id=product, folder_id=root)
    _add(client, headers, [outside], product_id=product)  # 范围外：只能靠补充进来

    estimate = _estimate(
        client,
        headers,
        product,
        [_segment(folder_ids=[root], exclude=[shared], include=[outside])],
    )["segments"][0]
    assert estimate["candidateCount"] == 2, "取消 1 条（同一原片两条引用一起走）、补充 1 条"
    assert estimate["excludeCount"] == 1
    assert estimate["includeCount"] == 1

    order = _create(
        client,
        headers,
        product,
        [_segment(folder_ids=[root], exclude=[shared], include=[outside])],
    )
    assert order["segmentCounts"] == [{"segmentKey": "s1", "libraryAssetCount": 2}]
    picked = {pick["assetId"] for cut in order["cuts"] for pick in cut["picks"]}
    assert picked <= {kept, outside}
    assert order["config"]["segments"][0]["excludeAssetIds"] == [shared]

    # 草稿改范围重新冻结，取消仍然生效
    patched = client.patch(
        f"{API}/mixcut/orders/{order['id']}", json={"cutCount": 1}, headers=headers
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["segmentCounts"] == [
        {"segmentKey": "s1", "libraryAssetCount": 2}
    ]


def test_manual_conflict_is_rejected(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "冲突")
    asset = _upload(client, headers, 1, "conflict")[0]
    _add(client, headers, [asset], product_id=product)
    segment = _segment(include=[asset], exclude=[asset])

    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, [segment]),
        headers=headers,
    )
    assert estimate.status_code == 400, estimate.text
    assert estimate.json()["details"] == {"segment": "s1", "assetIds": [asset]}

    created = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(product, [segment]),
        headers=headers,
    )
    assert created.status_code == 400, "同时补充和取消时不能悄悄按取消处理"


def test_manual_limits_come_from_ops_config(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "手选上限")
    ids = _upload(client, headers, 2, "manual-limit")
    _add(client, headers, ids, product_id=product)

    monkeypatch.setenv(sc.MANUAL_KEY, "1")
    for kind, field in (("include", "include"), ("exclude", "exclude")):
        response = client.post(
            f"{API}/mixcut/orders/estimate",
            json=_order_body(product, [_segment(**{field: ids})]),
            headers=headers,
        )
        assert response.status_code == 422, response.text
        assert response.json()["details"] == {
            "segment": "s1",
            "kind": kind,
            "count": 2,
            "maxManual": 1,
        }, f"{kind} 的上限只从运维配置读，报错里要说清是哪一侧"

    monkeypatch.setenv(sc.MANUAL_KEY, "2")
    estimate = _estimate(client, headers, product, [_segment(include=ids)])
    assert estimate["segments"][0]["includeCount"] == 2


def test_manual_include_requires_a_reference_in_the_hard_boundary(
    client: TestClient,
) -> None:
    """补充的原片在该段硬边界内没有引用：拒绝并说明（不能静默丢掉）。"""
    headers = admin_headers(client)
    product = _product(client, headers, "无引用补充")
    asset = _upload(client, headers, 1, "gone")[0]
    _add(client, headers, [asset], product_id=product)
    references = _order_reference_ids(client, headers, product)
    assert len(references) == 1
    removed = client.delete(f"{API}/mixcut/assets/{references[0]}", headers=headers)
    assert removed.status_code == 200, removed.text

    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, [_segment(include=[asset])]),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    details = response.json()["details"]
    assert details["assetIds"] == [asset]
    assert details["segment"] == "s1"
    assert "素材" in details["reason"]


# --------------------------------------------------------------------------- #
# 产品删除守卫：历史工单也钉住产品
# --------------------------------------------------------------------------- #
def _order_reference_ids(
    client: TestClient, headers: dict[str, str], product_id: str
) -> list[str]:
    response = client.get(
        f"{API}/mixcut/assets",
        params={"productId": product_id, "pageSize": 100},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return [str(item["id"]) for item in response.json()["data"]["items"]]


def test_product_with_orders_cannot_be_hard_deleted(client: TestClient) -> None:
    """工单也引用产品：引用删光后仍只能归档，完全没用过的产品才可硬删。"""
    headers = admin_headers(client)
    product = _product(client, headers, "工单守卫")
    _add(client, headers, _upload(client, headers, 1, "order-guard"), product_id=product)
    order = _create(client, headers, product, [_segment()])
    assert order["productId"] == product

    # 引用删除是允许的（工单已冻结快照）：这正是「只剩工单」的缺口场景
    for reference_id in _order_reference_ids(client, headers, product):
        deleted = client.delete(f"{API}/mixcut/assets/{reference_id}", headers=headers)
        assert deleted.status_code == 200, deleted.text

    blocked = client.delete(f"{API}/mixcut/products/{product}", headers=headers)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["details"] == {
        "kind": "product",
        "assetCount": 0,
        "folderCount": 0,
        "orderCount": 1,
    }, "引用删光后工单仍引用产品：硬删会让 productId 悬空"

    # 历史工单仍能显示原来的产品
    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["productId"] == product

    # 完全没用过的产品才能硬删
    unused = _product(client, headers, "无引用")
    removed = client.delete(f"{API}/mixcut/products/{unused}", headers=headers)
    assert removed.status_code == 200, removed.text


def test_archived_product_needs_a_reuse_source_to_create(client: TestClient) -> None:
    """归档口径（04 留给 05 的裁决）：新建必须未归档，复用（同款再下单）允许归档。

    `estimate` 仍然放行归档产品：换产品复用要先看到候选数才能决定要不要改范围。
    """
    headers = admin_headers(client)
    product = _product(client, headers, "归档下单")
    _add(client, headers, _upload(client, headers, 1, "archived"), product_id=product)
    # 先有一张历史工单（它引用了这个产品），再归档
    history = _create(client, headers, product, [_segment()])
    archived = client.patch(
        f"{API}/mixcut/products/{product}", json={"archived": True}, headers=headers
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["data"]["archived"] is True

    assert _estimate(client, headers, product, [_segment()])["segments"][0][
        "candidateCount"
    ] == 1, "复用预填还要能估算"

    blocked = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(product, [_segment()]),
        headers=headers,
    )
    assert blocked.status_code == 400, blocked.text
    assert blocked.json()["details"] == {"productId": product}

    # 复用来源必须是同一个产品：换产品等于换候选池，只能走「同款再下单」重新预填
    other = _product(client, headers, "归档用别家")
    mismatched = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(other, [_segment()], reuse_order_id=history["id"]),
        headers=headers,
    )
    assert mismatched.status_code == 400, mismatched.text
    assert mismatched.json()["details"] == {
        "reuseOrderId": history["id"],
        "productId": other,
        "sourceProductId": product,
    }

    recreated = _create(
        client, headers, product, [_segment()], reuse_order_id=history["id"]
    )
    assert recreated["productId"] == product

    # 「同款再下单」预填仍可读取归档产品的工单（工单要先结束）
    cancelled = client.post(
        f"{API}/mixcut/orders/{history['id']}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    reuse = client.get(f"{API}/mixcut/orders/{history['id']}/reuse", headers=headers)
    assert reuse.status_code == 200, reuse.text
    assert reuse.json()["data"]["productId"] == product


def test_reuse_prefills_product_folders_and_manual_exceptions(
    client: TestClient,
) -> None:
    """同款再下单预填：产品、目录、补充/取消都沿用；换产品后的清场由前端负责。"""
    headers = admin_headers(client)
    product = _product(client, headers, "复用预填")
    root = _folder(client, headers, product, "根")
    tag = _tag(client, headers, "复用标签")
    kept, dropped, outside = _upload(client, headers, 3, "reuse-fill")
    _add(client, headers, [kept], product_id=product, folder_id=root, tag_ids=[tag])
    _add(client, headers, [dropped], product_id=product, folder_id=root, tag_ids=[tag])
    _add(client, headers, [outside], product_id=product)

    segments = [
        _segment(
            folder_ids=[root],
            tag_ids=[tag],
            include=[outside],
            exclude=[dropped],
        )
    ]
    order = _create(client, headers, product, segments)
    cancelled = client.post(
        f"{API}/mixcut/orders/{order['id']}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text

    reuse = client.get(f"{API}/mixcut/orders/{order['id']}/reuse", headers=headers)
    assert reuse.status_code == 200, reuse.text
    data = reuse.json()["data"]
    assert data["productId"] == product, "默认沿用原产品"
    segment = data["config"]["segments"][0]
    assert segment["folderIds"] == [root]
    assert segment["includeAssetIds"] == [outside], "补充也要预填，账才能对上"
    assert segment["excludeAssetIds"] == [dropped]
    assert segment["categoryId"] == "cat_front"
    assert segment["tagIds"] == [tag], "类别与标签是配方的一部分，换产品也要保留"


def test_pool_preview_marks_scope_pool_and_eligible(client: TestClient) -> None:
    """补充/取消选择器的数据源：范围标记、最终池、两组窗口都来自同一次解析。"""
    headers = admin_headers(client)
    product = _product(client, headers, "选择器")
    root = _folder(client, headers, product, "根目录")
    child = _folder(client, headers, product, "子目录", parent_id=root)
    tag = _tag(client, headers, "选择器标签")
    in_root, in_child, outside = _upload(client, headers, 3, "picker")
    _add(client, headers, [in_root], product_id=product, folder_id=root, tag_ids=[tag])
    _add(client, headers, [in_child], product_id=product, folder_id=child, tag_ids=[tag])
    _add(client, headers, [outside], product_id=product)

    response = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={
            "productId": product,
            "segment": _segment(
                folder_ids=[root], tag_ids=[tag], include=[outside], exclude=[in_child]
            ),
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["segmentKey"] == "s1"
    assert data["candidateCount"] == 2, "范围 2 条 + 补充 1 条 - 取消 1 条"
    assert data["eligibleCount"] == 3, "硬边界内一共 3 条，都能出现在选择器里"
    assert data["scopeCount"] == 2, "范围内（取消侧）两条"
    assert data["outsideCount"] == 1, "范围外（补充侧）一条"
    assert data["scopeTruncated"] is False
    assert data["outsideTruncated"] is False

    scope = {item["libraryAssetId"]: item for item in data["scopeAssets"]}
    assert set(scope) == {in_root, in_child}, "取消侧只列范围内，不掺范围外"
    assert scope[in_root]["inScope"] is True
    assert scope[in_root]["inPool"] is True
    assert scope[in_root]["folderName"] == "根目录"
    assert scope[in_root]["tagIds"] == [tag], "标签是代表引用的属性，选择器要能显示"
    assert scope[in_child]["inScope"] is True
    assert scope[in_child]["inPool"] is False, "取消优先：它在候选池外"

    outside_rows = {item["libraryAssetId"]: item for item in data["outsideAssets"]}
    assert set(outside_rows) == {outside}, "补充侧只列范围外"
    assert outside_rows[outside]["inScope"] is False
    assert outside_rows[outside]["inPool"] is True, "补充进来的范围外原片在候选池里"
    assert outside_rows[outside]["folderName"] == ""

    limited = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment(), "limit": 1},
        headers=headers,
    )
    assert limited.status_code == 200, limited.text
    limited_data = limited.json()["data"]
    # 没选目录/标签：全部都在范围内，范围外为空；截断只影响明细，不影响总数
    assert limited_data["scopeCount"] == 3
    assert limited_data["scopeTruncated"] is True
    assert len(limited_data["scopeAssets"]) == 1
    assert limited_data["outsideCount"] == 0
    assert limited_data["outsideTruncated"] is False
    assert limited_data["outsideAssets"] == []
    assert limited_data["candidateCount"] == 3


def test_pool_preview_truncates_each_side_on_its_own(client: TestClient) -> None:
    """大产品 + 小范围（I1）：范围外素材再多，也挤不掉取消侧的目标素材。

    产品 + 类别 250 条，只把 3 条放进所选目录，`limit` 取 20：

    - 取消侧（范围内）只有 3 条，必须全部给出且不截断；
    - 补充侧（范围外）247 条，按原片 id 取前 20 条，且不掺范围内的素材；
    - 补充侧窗口里的第一条是确定的（排序最小），钉住「补的目标拿得到」。
    """
    headers = admin_headers(client)
    admin_id = client.get(f"{API}/identity/me", headers=headers).json()["data"]["id"]
    product = _product(client, headers, "大产品")
    root = _folder(client, headers, product, "小范围")
    seeded = _seed_library_assets(250, owner_id=admin_id, label="large")
    scoped = seeded[:3]
    rest = seeded[3:]
    _add_many(client, headers, scoped, product_id=product, folder_id=root)
    _add_many(client, headers, rest, product_id=product)
    # 顺序由 library_asset_id 决定（随机 id），测试里先算好期望窗口
    scoped_sorted = sorted(scoped)
    outside_sorted = sorted(rest)
    include_target = outside_sorted[0]
    exclude_target = scoped_sorted[0]

    response = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={
            "productId": product,
            "segment": _segment(
                folder_ids=[root],
                include=[include_target],
                exclude=[exclude_target],
            ),
            "limit": 20,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["eligibleCount"] == 250
    assert data["scopeCount"] == 3, "范围内只有 3 条，不会被 247 条范围外素材挤掉"
    assert data["scopeTruncated"] is False, "3 条 < limit，取消侧不该被截断"
    assert [item["libraryAssetId"] for item in data["scopeAssets"]] == scoped_sorted
    scope = {item["libraryAssetId"]: item for item in data["scopeAssets"]}
    assert scope[exclude_target]["inPool"] is False
    assert all(
        item["inPool"] for asset_id, item in scope.items() if asset_id != exclude_target
    )

    assert data["outsideCount"] == 247
    assert data["outsideTruncated"] is True
    outside_ids = [item["libraryAssetId"] for item in data["outsideAssets"]]
    assert outside_ids == outside_sorted[:20], "补充侧取自己那侧的前 20 条"
    assert not set(outside_ids) & set(scoped_sorted), "补充侧不能混进范围内素材"
    assert include_target in outside_ids, "补充的目标素材在窗口里"
    assert all(item["inScope"] is False for item in data["outsideAssets"])
    assert {item["libraryAssetId"] for item in data["outsideAssets"] if item["inPool"]} == {
        include_target
    }
    assert data["candidateCount"] == 3 - 1 + 1, "范围内 3 - 取消 1 + 补充 1"


def test_pool_preview_keeps_asset_on_scope_side_when_references_span_scope(
    client: TestClient,
) -> None:
    """同一原片一条在范围内、一条在范围外时，只算在范围内那一侧。"""
    headers = admin_headers(client)
    product = _product(client, headers, "跨范围")
    root = _folder(client, headers, product, "范围内")
    asset = _upload(client, headers, 1, "span")[0]
    _add(client, headers, [asset], product_id=product, folder_id=root)
    _add(client, headers, [asset], product_id=product)  # 同原片的另一条引用在范围外

    response = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment(folder_ids=[root])},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["eligibleCount"] == 1, "硬边界只有 1 个原片，不能重复计数"
    assert data["scopeCount"] == 1
    assert data["outsideCount"] == 0
    assert [item["libraryAssetId"] for item in data["scopeAssets"]] == [asset]
    assert data["outsideAssets"] == [], "已有范围内引用的原片不能再出现在补充侧"
    assert data["candidateCount"] == 1


def test_review_and_detail_keep_picks_after_references_are_deleted(
    client: TestClient,
) -> None:
    """历史工单靠快照：引用删光后，审片/详情仍能看到原片名称与类别。"""
    headers = admin_headers(client)
    product = _product(client, headers, "快照审片")
    uploaded = upload_image(
        client,
        API,
        headers,
        name=f"snapshot-{_suffix()}.png",
        color=f"#{uuid.uuid4().hex[:6]}",
    )
    _add(client, headers, [uploaded["id"]], product_id=product)
    order = _create(client, headers, product, [_segment()])

    for reference_id in _order_reference_ids(client, headers, product):
        assert (
            client.delete(f"{API}/mixcut/assets/{reference_id}", headers=headers).status_code
            == 200
        )

    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    pick = detail.json()["data"]["cuts"][0]["picks"][0]
    assert pick["name"] == uploaded["name"]
    assert pick["categoryId"] == "cat_front"

    review = client.get(f"{API}/mixcut/orders/{order['id']}/review", headers=headers)
    assert review.status_code == 200, review.text
    review_pick = review.json()["data"]["order"]["cuts"][0]["picks"][0]
    assert review_pick["name"] == uploaded["name"]
    assert review_pick["categoryId"] == "cat_front"


# --------------------------------------------------------------------------- #
# 旧 v1 配置（07 清场前）：读得出来、改不动、不出空成片
# --------------------------------------------------------------------------- #
LEGACY_V1_CONFIG: dict[str, object] = {
    "schemaVersion": 1,
    "segments": [
        {"key": "s1", "categoryId": "cat_legacy", "mode": "auto", "assetIds": ["lib_old"]}
    ],
    "mode": "auto",
    "assetIds": ["lib_old"],
}


def _admin_id(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get(f"{API}/identity/me", headers=headers)
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


def _insert_legacy_rows(
    *,
    order: bool = False,
    cut: bool = False,
    framework: bool = False,
    owner_id: str,
    status: str = "draft",
) -> dict[str, str]:
    """直接插旧 v1 行：升级前的老数据（07 清场前）不会再有新代码写出来。"""
    import asyncio

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutFramework, MixcutOrder

    ids = {
        "order": uuid.uuid4().hex,
        "cut": uuid.uuid4().hex,
        "framework": uuid.uuid4().hex,
    }

    async def insert() -> None:
        async with get_session_factory()() as session:
            if order:
                session.add(
                    MixcutOrder(
                        id=ids["order"],
                        title="旧版工单",
                        owner_id=owner_id,
                        reviewer_id=owner_id,
                        framework_id="",
                        product_id="",
                        config=dict(LEGACY_V1_CONFIG),
                        cut_count=1,
                        seed="legacy",
                        status=status,
                        error="",
                        state_version=0,
                    )
                )
            if cut:
                session.add(
                    MixcutCut(
                        id=ids["cut"],
                        order_id=ids["order"],
                        index=0,
                        status="pending_review",
                        seed="legacy:0",
                        picks=[],
                    )
                )
            if framework:
                session.add(
                    MixcutFramework(
                        id=ids["framework"],
                        name="旧版框架",
                        owner_id=owner_id,
                        config={
                            "schemaVersion": 1,
                            "segments": [
                                {
                                    "key": "s1",
                                    "categoryId": "cat_legacy",
                                    "mode": "auto",
                                    "assetIds": ["lib_old"],
                                }
                            ],
                        },
                    )
                )
            await session.commit()

    asyncio.run(insert())
    return ids


def _delete_legacy_rows(
    ids: dict[str, str], *, order: bool, cut: bool, framework: bool
) -> None:
    """测试自己插的旧行要在收尾时删掉：整场共用一个库，别影响别人的精确计数。"""
    import asyncio

    from sqlalchemy import delete as sql_delete

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutCut, MixcutFramework, MixcutOrder

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            if cut:
                await session.execute(
                    sql_delete(MixcutCut).where(MixcutCut.id == ids["cut"])
                )
            if order:
                await session.execute(
                    sql_delete(MixcutOrder).where(MixcutOrder.id == ids["order"])
                )
            if framework:
                await session.execute(
                    sql_delete(MixcutFramework).where(MixcutFramework.id == ids["framework"])
                )
            await session.commit()

    asyncio.run(cleanup())


def _raw_order_config(order_id: str) -> dict:
    import asyncio

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutOrder

    async def read() -> dict:
        async with get_session_factory()() as session:
            row = await session.get(MixcutOrder, order_id)
            assert row is not None
            return dict(row.config)

    return asyncio.run(read())


def _count_rows(model_name: str, column: str, value: str) -> int:
    import asyncio

    from sqlalchemy import func, select

    from db.session import get_session_factory
    from modules.mixcut import models

    model = getattr(models, model_name)

    async def count() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count()).where(getattr(model, column) == value)
                )
                or 0
            )

    return asyncio.run(count())


def test_legacy_v1_order_reads_empty_and_cannot_regenerate(client: TestClient) -> None:
    """v1 旧工单：列表/详情 200（空段），但任何重新生成都要失败且不污染数据。"""
    headers = admin_headers(client)
    ids = _insert_legacy_rows(order=True, cut=True, owner_id=_admin_id(client, headers))
    order_id = ids["order"]
    try:
        detail = client.get(f"{API}/mixcut/orders/{order_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        data = detail.json()["data"]
        assert data["config"]["segments"] == [], "v1 配置降级成空段，不能整页 400"
        assert data["segmentCounts"] == []

        listed = client.get(
            f"{API}/mixcut/orders", params={"pageSize": 100}, headers=headers
        )
        assert listed.status_code == 200, listed.text
        row = next(
            item for item in listed.json()["data"]["items"] if item["id"] == order_id
        )
        assert row["config"]["segments"] == []
        assert row["segmentCounts"] == []

        # 只改标题也要重新冻结段池：v1 配置读不出段，只能失败
        patched = client.patch(
            f"{API}/mixcut/orders/{order_id}", json={"title": "只改标题"}, headers=headers
        )
        assert patched.status_code == 409, patched.text
        assert "配置版本过旧" in str(patched.json()["details"].get("reason")), (
            "空的 segmentKey 说不清原因，details 要带版本过旧"
        )
        stored = _raw_order_config(order_id)
        assert stored["schemaVersion"] == 1, "失败的编辑不能把 v1 配置改写成空 v2"
        assert stored["segments"], "成功的路径会写空段配置；这里必须原样保留"

        # 驳回重做同样走重新生成：失败且不新增 cut / 审片记录
        review = client.post(
            f"{API}/mixcut/cuts/{ids['cut']}/review",
            json={"decision": "reject", "reason": "试试重做", "onReject": "remake"},
            headers=headers,
        )
        assert review.status_code == 409, review.text
        assert "配置版本过旧" in str(review.json()["details"].get("reason"))
        after = client.get(f"{API}/mixcut/orders/{order_id}", headers=headers).json()["data"]
        assert len(after["cuts"]) == 1, "重做失败不能多出 cut"
        assert after["cuts"][0]["status"] == "pending_review"
        assert _count_rows("MixcutReview", "cut_id", ids["cut"]) == 0
    finally:
        _delete_legacy_rows(ids, order=True, cut=True, framework=False)


def test_legacy_v1_framework_is_skipped_in_list(client: TestClient) -> None:
    """v1 框架混在列表里只跳过并留痕：一条旧配置不能把整页打成 400。"""
    headers = admin_headers(client)
    owner_id = _admin_id(client, headers)
    ids = _insert_legacy_rows(framework=True, owner_id=owner_id)
    try:
        created = client.post(
            f"{API}/mixcut/frameworks",
            json={
                "name": f"新框架-{_suffix()}",
                "config": {
                    "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
                    "limits": {"assetMaxUsesPerOrder": 1},
                },
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        fresh_id = created.json()["data"]["id"]

        listed = client.get(f"{API}/mixcut/frameworks", headers=headers)
        assert listed.status_code == 200, listed.text
        listed_ids = {str(item["id"]) for item in listed.json()["data"]}
        assert fresh_id in listed_ids, "v2 框架要正常返回"
        assert ids["framework"] not in listed_ids, "v1 框架点不开，跳过而不是整页 400"
    finally:
        _delete_legacy_rows(ids, order=False, cut=False, framework=True)


def test_pool_preview_reports_the_manual_limit(client: TestClient) -> None:
    """选择器要按「每侧上限」封顶：默认来自 OPS，不能写死在页面。"""
    headers = admin_headers(client)
    product = _product(client, headers, "手选上限")
    ids = _upload(client, headers, 1, "manual")
    _add(client, headers, ids, product_id=product)

    response = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment()},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["maxManual"] == 500


def test_pool_preview_manual_limit_follows_the_ops_config(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """运维把上限改成 1 时，预览必须立刻回传 1（不是写死的 500）。"""
    monkeypatch.setenv(sc.MANUAL_KEY, "1")
    headers = admin_headers(client)
    product = _product(client, headers, "手选上限配置")
    ids = _upload(client, headers, 2, "manual-config")
    _add(client, headers, ids, product_id=product)

    response = client.post(
        f"{API}/mixcut/orders/pool-preview",
        json={"productId": product, "segment": _segment()},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["maxManual"] == 1
