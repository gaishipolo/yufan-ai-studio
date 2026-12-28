"""删除身份小组时，素材库里该组的共享与负责人记录要一起清理（2026-12-27 审查 P2-14）。

口径（用户拍板）：不设交接人；删组时删掉该组的共享行与负责人行——素材还被别的
小组或团队看见就保持不变，只靠这个组可见的退回原拥有者个人可见。
"""

from __future__ import annotations

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import (
    LIB_RW,
    fetch_asset,
    fetch_group_rows,
    make_group,
    make_user,
    upload_image,
)

API = "/api/v1"


def _leader_groups(group_id: str) -> list[str]:
    import asyncio

    from sqlalchemy import select

    from db.session import get_session_factory
    from modules.library.models import LibraryGroupLeader

    async def run() -> list[str]:
        async with get_session_factory()() as session:
            return list(
                await session.scalars(
                    select(LibraryGroupLeader.group_id).where(
                        LibraryGroupLeader.group_id == group_id
                    )
                )
            )

    return asyncio.run(run())


def _direct_share(
    client: TestClient, asset_id: str, group_id: str, headers: dict[str, str]
) -> None:
    resp = client.post(
        f"{API}/library/share-requests",
        json={
            "assetId": asset_id,
            "action": "share",
            "target": "group",
            "groupId": group_id,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text


def test_deleting_group_cleans_library_shares_and_leaders(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW + ["library:share:direct"])
    g1 = make_group(client, admin, [owner["id"]])
    g2 = make_group(client, admin, [owner["id"]])

    # 两个组都登记负责人（负责人表按 group_id 存）
    for group in (g1, g2):
        resp = client.put(
            f"{API}/library/groups/{group['id']}/leaders",
            json={"userIds": [owner["id"]]},
            headers=admin,
        )
        assert resp.status_code == 200, resp.text

    only_g1 = upload_image(client, API, owner_h, name="只共享给 g1.png", color="crimson")
    both = upload_image(client, API, owner_h, name="共享给 g1+g2.png", color="teal")

    _direct_share(client, only_g1["id"], g1["id"], owner_h)
    _direct_share(client, both["id"], g1["id"], owner_h)
    _direct_share(client, both["id"], g2["id"], owner_h)

    before_only = fetch_asset(only_g1["id"])
    before_both = fetch_asset(both["id"])
    assert before_only is not None and before_only["visibility"] == "group"
    assert before_both is not None and before_both["visibility"] == "group"
    assert set(fetch_group_rows(both["id"])) == {g1["id"], g2["id"]}

    deleted = client.delete(f"{API}/identity/groups/{g1['id']}", headers=admin)
    assert deleted.status_code == 200, deleted.text

    # 只靠 g1 可见的素材：退回拥有者个人可见，组行清空
    after_only = fetch_asset(only_g1["id"])
    assert after_only is not None
    assert after_only["visibility"] == "personal", "只靠已删小组可见的素材卡在 group 状态"
    assert after_only["state_version"] == before_only["state_version"] + 1
    assert fetch_group_rows(only_g1["id"]) == []

    # 还共享给 g2 的素材：保持 group，只剩 g2 的组行
    after_both = fetch_asset(both["id"])
    assert after_both is not None and after_both["visibility"] == "group"
    assert fetch_group_rows(both["id"]) == [g2["id"]]

    # 负责人记录也只清被删小组的那份
    assert _leader_groups(g1["id"]) == []
    assert _leader_groups(g2["id"]) == [g2["id"]]
