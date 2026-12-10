"""按标签筛选时，命中成员 → 返回**那个封装**；标签计数与列表同口径。

起因（2026-11-26 用户报）：资产库标签栏写「正面图 47」，点进去只有 7 条。

两件事一起才成立：

1. **列表**：成员进了封装就只在封装里出现（不单列），所以按成员独有的标签
   （如「正面图」）筛选时，该返回**包含它的那个封装**，而不是点不开的成员。
2. **计数**：成员折叠进它所属的封装，否则数字比点进去的条数大。

反过来，模板库按候选集统计时要**含成员**（那里挑的是成员，选择器不藏成员）：
传 `includePackMembers=true` 拿到的就是未折叠的数。
"""

from __future__ import annotations

import asyncio

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import LIB_RW, make_user, upload_image

from db.session import get_session_factory
from modules.library.models import LibraryAsset

API = "/api/v1"


def _headers(client: TestClient) -> dict[str, str]:
    admin = admin_headers(client)
    _, headers = make_user(client, admin, LIB_RW)
    return headers


def _tag(client: TestClient, headers: dict[str, str], name: str) -> dict:
    response = client.post(f"{API}/library/tags", json={"name": name}, headers=headers)
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


def _tag_asset(
    client: TestClient, headers: dict[str, str], asset_id: str, tag_ids: list[str]
) -> None:
    response = client.patch(
        f"{API}/library/assets/{asset_id}", json={"tagIds": tag_ids}, headers=headers
    )
    assert response.status_code == 200, response.text


def _tag_count(
    client: TestClient,
    headers: dict[str, str],
    tag_id: str,
    *,
    include_members: bool,
    kind: str | None = None,
    state: str = "active",
    library: str = "all",
) -> int:
    params: dict[str, object] = {
        "includePackMembers": str(include_members).lower(),
        "state": state,
        "library": library,
    }
    if kind:
        params["kind"] = kind
    response = client.get(
        f"{API}/library/tags",
        params=params,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    for item in response.json()["data"]:
        if item["id"] == tag_id:
            return int(item["assetCount"])
    raise AssertionError(f"标签不在词表里：{tag_id}")


def _list_by_tag(
    client: TestClient,
    headers: dict[str, str],
    tag_id: str,
    *,
    kind: str | None = None,
    state: str = "active",
    library: str = "all",
) -> tuple[int, list[dict]]:
    params: dict[str, object] = {
        "tagIds": [tag_id],
        "pageSize": 100,
        "state": state,
        "library": library,
    }
    if kind:
        params["kind"] = kind
    response = client.get(
        f"{API}/library/assets",
        params=params,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    return int(data["total"]), list(data["items"])


def test_按成员标签筛出的是封装不是成员(client: TestClient) -> None:
    """两个成员都带「正面图」→ 折叠后是**一个**封装，不是两条成员。"""
    headers = _headers(client)
    product = _tag(client, headers, "折叠用-产品")
    front = _tag(client, headers, "折叠用-正面图")

    first = upload_image(client, API, headers, name="折叠-正面-甲.png", color="red")
    second = upload_image(client, API, headers, name="折叠-正面-乙.png", color="blue")
    alone = upload_image(client, API, headers, name="折叠-独立正面.png", color="green")
    for asset in (first, second, alone):
        _tag_asset(client, headers, asset["id"], [product["id"]])
    _tag_asset(client, headers, first["id"], [product["id"], front["id"]])
    _tag_asset(client, headers, second["id"], [product["id"], front["id"]])
    _tag_asset(client, headers, alone["id"], [product["id"], front["id"]])

    pack = client.post(
        f"{API}/library/packs",
        json={"name": "折叠用-封装", "assetIds": [first["id"], second["id"]]},
        headers=headers,
    )
    assert pack.status_code in (200, 201), pack.text

    total, items = _list_by_tag(client, headers, front["id"])
    kinds = [item["kind"] for item in items]

    # 一个封装（两个成员折叠成一条）+ 一个独立素材 = 2 条；两个成员不单列。
    assert total == 2, items
    assert kinds.count("pack") == 1, items


def test_标签计数与列表条数一致(client: TestClient) -> None:
    """标签栏写 N、点进去就得是 N 条 —— 这是用户报的那个问题的本质。"""
    headers = _headers(client)
    product = _tag(client, headers, "口径用-产品")
    front = _tag(client, headers, "口径用-正面图")

    first = upload_image(client, API, headers, name="口径-正面-甲.png", color="red")
    second = upload_image(client, API, headers, name="口径-正面-乙.png", color="blue")
    alone = upload_image(client, API, headers, name="口径-独立正面.png", color="green")
    for asset in (first, second, alone):
        _tag_asset(client, headers, asset["id"], [product["id"], front["id"]])

    client.post(
        f"{API}/library/packs",
        json={"name": "口径用-封装", "assetIds": [first["id"], second["id"]]},
        headers=headers,
    )

    count = _tag_count(client, headers, front["id"], include_members=False)
    total, _ = _list_by_tag(client, headers, front["id"])
    assert count == total, f"标签栏写 {count}、点进去 {total} 条"


def test_候选集口径要能看见成员(client: TestClient) -> None:
    """模板库挑的是**成员**（选择器不藏成员）→ 计数不能折叠。"""
    headers = _headers(client)
    product = _tag(client, headers, "成员用-产品")
    front = _tag(client, headers, "成员用-正面图")

    first = upload_image(client, API, headers, name="成员-正面-甲.png", color="red")
    second = upload_image(client, API, headers, name="成员-正面-乙.png", color="blue")
    for asset in (first, second):
        _tag_asset(client, headers, asset["id"], [product["id"], front["id"]])

    client.post(
        f"{API}/library/packs",
        json={"name": "成员用-封装", "assetIds": [first["id"], second["id"]]},
        headers=headers,
    )

    folded = _tag_count(client, headers, front["id"], include_members=False)
    raw = _tag_count(client, headers, front["id"], include_members=True)
    assert raw > folded, f"含成员 {raw} 应该大于折叠后的 {folded}"


# --------------------------------------------------------------------------- #
# 类别 / state / 跨所有者：计数必须与列表同口径（20261210 library-tag-scope）
# --------------------------------------------------------------------------- #


def _set_visibility(asset_id: str, visibility: str) -> None:
    """直接改可见性（走 DB，避开共享审批——这些用例只测计数口径）。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(LibraryAsset, asset_id)
            assert row is not None
            row.visibility = visibility
            await session.commit()

    asyncio.run(run())


def _assert_parity(
    client: TestClient,
    headers: dict[str, str],
    tag_id: str,
    *,
    kind: str | None = None,
    state: str = "active",
    library: str = "all",
) -> int:
    count = _tag_count(
        client,
        headers,
        tag_id,
        include_members=False,
        kind=kind,
        state=state,
        library=library,
    )
    total, items = _list_by_tag(
        client, headers, tag_id, kind=kind, state=state, library=library
    )
    assert count == total, (
        f"标签计数 {count} 与列表 {total} 条不一致"
        f"（kind={kind!r}, state={state}）；items={items}"
    )
    return count


def test_按类别计数与列表一致_封装成员不算进图片类别(client: TestClient) -> None:
    """kind=image：成员在列表里被封装隐藏，计数也不能把它们折进包再算。

    两个成员 + 一个独立图片都带同一个标签：图片类别下列表只剩 1 条；
    旧实现把两个成员折成包（包也是 pack、不是 image），数字会写成 2。
    """
    headers = _headers(client)
    tag = _tag(client, headers, "类别口径-正面图")

    first = upload_image(client, API, headers, name="类别-甲.png", color="red")
    second = upload_image(client, API, headers, name="类别-乙.png", color="blue")
    alone = upload_image(client, API, headers, name="类别-独立.png", color="green")
    for asset in (first, second, alone):
        _tag_asset(client, headers, asset["id"], [tag["id"]])

    created = client.post(
        f"{API}/library/packs",
        json={"name": "类别口径-封装", "assetIds": [first["id"], second["id"]]},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text

    assert _assert_parity(client, headers, tag["id"], kind="image") == 1


def test_按封装类别计数与成员标签一致(client: TestClient) -> None:
    """kind=pack：成员命中标签时列表返回那个封装，计数也必须把它算上。

    成员甲带「正面图」、成员乙不带；共同的「产品」保证能建包。封装未继承
    「正面图」，但列表按「正面图」筛 `kind=pack` 仍返回该封装（命中成员）。
    旧实现先按 kind 过滤成员行（成员是 image，不是 pack）→ 计数 0、列表 1。
    """
    headers = _headers(client)
    product = _tag(client, headers, "封装类别-产品")
    front = _tag(client, headers, "封装类别-正面图")

    first = upload_image(client, API, headers, name="封装类别-甲.png", color="red")
    second = upload_image(client, API, headers, name="封装类别-乙.png", color="blue")
    _tag_asset(client, headers, first["id"], [product["id"], front["id"]])
    _tag_asset(client, headers, second["id"], [product["id"]])

    created = client.post(
        f"{API}/library/packs",
        json={"name": "封装类别-封装", "assetIds": [first["id"], second["id"]]},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text

    assert _assert_parity(client, headers, front["id"], kind="pack") == 1


def test_回收站计数不再折叠进活跃封装(client: TestClient) -> None:
    """state=trash：列表不藏成员，计数也不能把成员折进还在库里的包。

    两个成员都带标签并被移入回收站后，回收站按该标签能筛出 2 条；
    旧实现把它们折进活跃封装，计数只剩 1。
    """
    headers = _headers(client)
    tag = _tag(client, headers, "回收站口径-正面图")

    first = upload_image(client, API, headers, name="回收站-甲.png", color="red")
    second = upload_image(client, API, headers, name="回收站-乙.png", color="blue")
    for asset in (first, second):
        _tag_asset(client, headers, asset["id"], [tag["id"]])

    created = client.post(
        f"{API}/library/packs",
        json={"name": "回收站口径-封装", "assetIds": [first["id"], second["id"]]},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text

    for asset in (first, second):
        deleted = client.delete(
            f"{API}/library/assets/{asset['id']}", headers=headers
        )
        assert deleted.status_code == 200, deleted.text

    assert _assert_parity(client, headers, tag["id"], state="trash") == 2


def test_跨所有者封装不折叠他人的成员标签(client: TestClient) -> None:
    """B 的私人封装包含 A 的两条 team 素材：A 的计数仍按两条素材算。

    列表对 A 来说成员不隐藏（`packed_member_clause` 要求包与素材同 owner），
    所以 A 按标签能看到 2 条；旧实现把两条都折进 B 的包，数字写成 1。
    """
    admin = admin_headers(client)
    _, owner = make_user(client, admin, LIB_RW)
    _, packer = make_user(
        client, admin, [*LIB_RW, "library:pack:member:any"]
    )
    tag = _tag(client, owner, "跨owner-正面图")

    first = upload_image(client, API, owner, name="跨owner-甲.png", color="red")
    second = upload_image(client, API, owner, name="跨owner-乙.png", color="blue")
    for asset in (first, second):
        _tag_asset(client, owner, asset["id"], [tag["id"]])
        _set_visibility(asset["id"], "team")

    created = client.post(
        f"{API}/library/packs",
        json={"name": "跨owner-封装", "assetIds": [first["id"], second["id"]]},
        headers=packer,
    )
    assert created.status_code in (200, 201), created.text

    assert _assert_parity(client, owner, tag["id"]) == 2
