"""资产库 v2 的跨模块回归：每条都对应一次「读代码时没看出来、跑一下才现形」的破绽。

不按模块拆进 `test_library_bulk/lifecycle/downloads/upload`，是因为它们守的是
**同一类东西**：同一条规则在两处实现，其中一处漏了一半。

| 用例 | 守的不变式 |
|---|---|
| `bulk_add_tag_checks_visibility` | 写标签和改名一样，先判「看得见且是我的」 |
| `purge_keeps_blob_shared_with_other_trash_rows` | 「还有谁引用字节」不带 `deleted_at` |
| `facets_match_group_list` | 角标 = 点进去的条数（同一个入口口径） |
| `selection_total_respects_kind_filter` | 筛选条件必须在 SQL 里，否则 total 虚高 |
| `selection_excludes_ids_before_counting` | 排除也在 SQL 里、在 count 之前（total 同口径） |
| `selection_exclude_limit_is_422` | 排除列表上限 200，超限明确报错而不是静默截断 |
| `upload_source_key_is_owner_scoped` | 客户端给的幂等键没有跨用户语义 |
"""

from __future__ import annotations

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import (
    LIB_RW,
    make_group,
    make_user,
    png_bytes,
    set_members,
    upload_image,
)

SHARE_DIRECT = [*LIB_RW, "library:share:direct"]


def test_bulk_add_tag_checks_visibility(client: TestClient, api: str) -> None:
    """批量打标签也要像改名一样先判「这条我看得见 / 是我的」。

    对照 `LibraryService.patch`：改名走 `load_visible` + owner 判定。
    批量 `addTag` 直接调 `add_asset_tags`，没有这一步。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    intruder, intruder_h = make_user(client, admin, LIB_RW)

    asset = upload_image(client, api, owner_h, name="private.png", color="maroon")
    tag = client.post(
        f"{api}/library/tags", json={"name": "intruder"}, headers=intruder_h
    )
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]

    response = client.post(
        f"{api}/library/assets/bulk",
        json={"ids": [asset["id"]], "action": "addTag", "payload": {"tagIds": [tag_id]}},
        headers=intruder_h,
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]

    # 期望：看不见的资产不能被别人打标签
    assert result["succeeded"] == 0, f"越权打标签成功了：{result}"
    detail = client.get(f"{api}/library/assets/{asset['id']}", headers=owner_h).json()["data"]
    assert detail["tags"] == [], f"别人的标签被写进来了：{detail['tags']}"


def test_purge_keeps_blob_shared_with_other_trash_rows(
    client: TestClient, api: str
) -> None:
    """两份同内容资产都在回收站时，先彻底删除的那条不能删掉物理文件。

    `_purge_row` 的 others 计数带了 `deleted_at IS NULL`，而回收站行的
    `deleted_at` 恰好非空——于是它认为「没有别人在用」，把字节删了。
    """
    admin = admin_headers(client)
    first, first_h = make_user(client, admin, LIB_RW)
    second, second_h = make_user(client, admin, LIB_RW)

    # 同一份字节：内容寻址后 storage_key 相同，物理上只有一份
    a = upload_image(client, api, first_h, name="same-a.png", color="chocolate")
    b = upload_image(client, api, second_h, name="same-b.png", color="chocolate")

    assert client.delete(f"{api}/library/assets/{a['id']}", headers=first_h).status_code == 200
    assert client.delete(f"{api}/library/assets/{b['id']}", headers=second_h).status_code == 200

    # A 彻底删除
    assert client.delete(f"{api}/library/trash/{a['id']}", headers=first_h).status_code == 200

    # B 还在回收站里，恢复之后原件必须还在
    restored = client.post(f"{api}/library/trash/{b['id']}/restore", headers=second_h)
    assert restored.status_code == 200, restored.text
    served = client.get(f"{api}/library/assets/{b['id']}/file", headers=second_h)
    assert served.status_code == 200, (
        f"B 的字节被 A 的彻底删除带走了：status={served.status_code}"
    )


def test_facets_match_group_list(client: TestClient, api: str) -> None:
    """分面角标必须和点进去看到的条数一致。

    列表按入口口径判「封装对我可见」（group 入口只认共享到组的封装），
    分面却用全量可见集 —— 我把团队/组素材装进**自己的个人封装**时，
    列表不隐藏、分面隐藏，角标就少了。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_DIRECT)
    group = make_group(client, admin, [owner["id"]])
    asset = upload_image(client, api, owner_h, name="group-shared.png", color="teal")

    shared = client.post(
        f"{api}/library/share-requests",
        json={
            "assetId": asset["id"],
            "action": "share",
            "target": "group",
            "groupId": group["id"],
        },
        headers=owner_h,
    )
    assert shared.status_code == 201, shared.text
    assert shared.json()["data"]["status"] == "approved", shared.text

    listed = client.get(
        f"{api}/library/assets",
        params={"library": "group", "state": "active", "pageSize": 100},
        headers=owner_h,
    ).json()["data"]
    facets = client.get(f"{api}/library/facets", headers=owner_h).json()["data"]

    assert asset["id"] in [item["id"] for item in listed["items"]], "列表里该有这条"
    assert facets["group"] == listed["total"], (
        f"角标 {facets['group']} ≠ 列表 {listed['total']}：点进去数目对不上"
    )


def test_selection_total_respects_kind_filter(
    client: TestClient, api: str
) -> None:
    """筛选条件必须落在 SQL 里」这条不变式原来用已下线的素材封装做例子：
    封装下线后那条用例空跑——参数早就不存在了，FastAPI 静默忽略未知参数，
    断言恒真。改用真实存在的维度：类别。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    upload_image(client, api, owner_h, name="sel-a.png", color="slateblue")
    text = client.post(
        f"{api}/library/text-assets",
        json={"name": "sel-b.md", "content": "正文", "extension": "md"},
        headers=owner_h,
    )
    assert text.status_code == 201, text.text

    every = client.get(
        f"{api}/library/selection", params={"pageSize": 100}, headers=owner_h
    ).json()["data"]
    page = client.get(
        f"{api}/library/selection",
        params={"kind": "text", "pageSize": 100},
        headers=owner_h,
    ).json()["data"]
    assert page["total"] == 1, f"筛选后 total 应该是 1，实际 {page['total']}"
    assert page["total"] == len(page["items"]), (
        f"total={page['total']} 但只返回 {len(page['items'])} 条"
    )
    assert page["total"] < every["total"]


def test_selection_excludes_ids_before_counting(client: TestClient, api: str) -> None:
    """`excludeLibraryAssetIds` 必须落在 SQL 里、位于 count 之前。

    前端拿排除后的 `total` 分页；在 Python 里滤掉 items 再返回会让 total
    虚高，最后一页点进去是空的（与 `exclude_kinds` 同一条不变式）。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    mark = suffix()

    first = upload_image(client, api, owner_h, name=f"excl-{mark}-a.png", color="tomato")
    second = upload_image(client, api, owner_h, name=f"excl-{mark}-b.png", color="navy")
    third = upload_image(client, api, owner_h, name=f"excl-{mark}-c.png", color="olive")

    # 关键词 + 类型 + 入口：与排除组合时都必须仍生效
    params = {
        "keyword": f"excl-{mark}",
        "kind": "image",
        "library": "personal",
        "pageSize": 100,
    }
    every = client.get(f"{api}/library/selection", params=params, headers=owner_h).json()["data"]
    assert every["total"] == 3, every

    narrowed = client.get(
        f"{api}/library/selection",
        params={**params, "excludeLibraryAssetIds": [first["id"], second["id"]]},
        headers=owner_h,
    ).json()["data"]
    assert narrowed["total"] == 1, f"排除应在 count 之前生效：{narrowed}"
    assert [item["id"] for item in narrowed["items"]] == [third["id"]]
    assert narrowed["total"] == len(narrowed["items"])

    # 空列表是 no-op；重复 id 与空串只算一条，不静默吞掉有效排除
    noop = client.get(
        f"{api}/library/selection",
        params={**params, "excludeLibraryAssetIds": []},
        headers=owner_h,
    ).json()["data"]
    assert noop["total"] == 3
    deduped = client.get(
        f"{api}/library/selection",
        params={
            **params,
            "excludeLibraryAssetIds": [first["id"], first["id"], ""],
        },
        headers=owner_h,
    ).json()["data"]
    assert deduped["total"] == 2

    # 与 tagIds 组合：标签命中 third，排除 first/second 后仍只剩它
    tag = client.post(
        f"{api}/library/tags", json={"name": f"excl-tag-{mark}"}, headers=owner_h
    )
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]
    tagged = client.post(
        f"{api}/library/assets/bulk",
        json={"ids": [third["id"]], "action": "addTag", "payload": {"tagIds": [tag_id]}},
        headers=owner_h,
    )
    assert tagged.status_code == 200, tagged.text
    assert tagged.json()["data"]["succeeded"] == 1

    by_tag = client.get(
        f"{api}/library/selection",
        params={
            **params,
            "tagIds": [tag_id],
            "excludeLibraryAssetIds": [first["id"], second["id"]],
        },
        headers=owner_h,
    ).json()["data"]
    assert by_tag["total"] == 1
    assert [item["id"] for item in by_tag["items"]] == [third["id"]]

    # 排除全部命中项后是空集（total=0，不出现负页/空页）
    emptied = client.get(
        f"{api}/library/selection",
        params={
            **params,
            "tagIds": [tag_id],
            "excludeLibraryAssetIds": [third["id"]],
        },
        headers=owner_h,
    ).json()["data"]
    assert emptied["total"] == 0
    assert emptied["items"] == []


def test_selection_exclude_limit_is_422(client: TestClient, api: str) -> None:
    """200 条以内正常；超过 200 直接 422，明确提示上限，不静默截断。"""
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)

    at_limit = [f"missing-{index}" for index in range(200)]
    accepted = client.get(
        f"{api}/library/selection",
        params={"excludeLibraryAssetIds": at_limit},
        headers=owner_h,
    )
    assert accepted.status_code == 200, accepted.text

    over = client.get(
        f"{api}/library/selection",
        params={"excludeLibraryAssetIds": [*at_limit, "missing-200"]},
        headers=owner_h,
    )
    assert over.status_code == 422, over.text
    assert "200" in over.text, f"错误信息要说清上限：{over.text}"


def test_owner_keeps_seeing_a_shared_asset_after_leaving_the_group(
    client: TestClient, api: str
) -> None:
    """本人被移出小组后，自己的共享素材不能从界面上彻底消失。

    `can_read` 的 owner 分支无条件放行（共享出去之后仍是「我的」），而 SQL 分支
    要求 `visibility == "personal"`：同一条规则写了两遍、漂了一支。于是素材在
    四个入口里全部不见了，角标也不计数，只剩直链能打开——用户自己的东西，也
    没法自救（撤销共享不再是自审）。

    SQL 分支的口径必须与 `can_read` 对齐：本人可见，但只在**别处看不到**的时候
    回个人库显示（共享给某个组、我还在那个组里 → 小组库显示，不重复）。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_DIRECT)
    other, other_h = make_user(client, admin, SHARE_DIRECT)
    group = make_group(client, admin, [owner["id"], other["id"]])
    asset = upload_image(client, api, owner_h, name="mine.png", color="navy")

    shared = client.post(
        f"{api}/library/share-requests",
        json={
            "assetId": asset["id"],
            "action": "share",
            "target": "group",
            "groupId": group["id"],
        },
        headers=owner_h,
    )
    assert shared.status_code == 201, shared.text
    assert shared.json()["data"]["status"] == "approved"

    # 我被移出小组
    set_members(client, admin, group["id"], [other["id"]])

    # 直链能开（can_read 放行）
    assert client.get(f"{api}/library/assets/{asset['id']}", headers=owner_h).status_code == 200

    # 列表的两个入口也要能看到它
    for tab in ("all", "personal"):
        page = client.get(
            f"{api}/library/assets",
            params={"library": tab, "pageSize": 100},
            headers=owner_h,
        ).json()["data"]
        assert asset["id"] in [item["id"] for item in page["items"]], (
            f"{tab} 入口里看不到自己的素材：被移出小组后不该凭空消失"
        )

    # 角标与列表必须对得上
    facets = client.get(f"{api}/library/facets", headers=owner_h).json()["data"]
    personal = client.get(
        f"{api}/library/assets",
        params={"library": "personal", "pageSize": 100},
        headers=owner_h,
    ).json()["data"]
    assert facets["personal"] == personal["total"]


def test_upload_source_key_is_owner_scoped(client: TestClient, api: str) -> None:
    """同一个 `sourceKey` 被两个用户使用时，不该把后者的文件吞掉。

    `uq_library_assets_source_key` 是全局唯一，`_by_source_key` 也不带 owner，
    而 `?sourceKey=` 是客户端可传的。
    """
    admin = admin_headers(client)
    first, first_h = make_user(client, admin, LIB_RW)
    second, second_h = make_user(client, admin, LIB_RW)

    upload_first = client.post(
        f"{api}/library/assets/upload",
        content=png_bytes("navy"),
        params={"filename": "k-a.png", "kind": "image", "sourceKey": "shared-key"},
        headers=first_h,
    )
    assert upload_first.status_code == 201, upload_first.text

    upload_second = client.post(
        f"{api}/library/assets/upload",
        content=png_bytes("gold"),
        params={"filename": "mine.png", "kind": "image", "sourceKey": "shared-key"},
        headers=second_h,
    )
    assert upload_second.status_code in (200, 201), upload_second.text
    body = upload_second.json()["data"]
    assert body["ownerId"] == second["id"], (
        f"同一个 sourceKey 把 A 的资产返回给了 B：id={body['id']} owner={body['ownerId']}"
    )


