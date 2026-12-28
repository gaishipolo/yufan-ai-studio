"""生命周期与删除矩阵（设计 §3.3 / §3.4 / §3.4.1）。

这一组用例对应「删不掉 / 删错了」这两类真实事故：

- **删不掉**：已共享的资产 409，但用户不知道该先撤销共享 → 响应里必须带
  `canRevokeAndDelete`；组长走窄口时必须**一次事务**落地，且留一条自审申请单；
- **删错了**：团队库资产任何人不可删（含上传者）；彻底删除前必须过引用检查，
  被引用时列出「谁在用」而不是静默跳过。

不变式 A / B（草稿与回收站必须 personal、回收站不得留组行）在这组用例里各钉一条。
"""

from __future__ import annotations

import asyncio

from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import (
    LIB_RW,
    blob_exists,
    fetch_asset,
    fetch_group_rows,
    fetch_share_requests,
    insert_asset,
    insert_download_job,
    make_group,
    make_user,
    upload_image,
)

SHARE_PERMISSIONS = LIB_RW
REVIEWER_PERMISSIONS = ["library:read", "library:create", "library:draft:review"]


def _approve_share(client: TestClient, api: str, admin: dict[str, str], request_id: str) -> None:
    response = client.post(
        f"{api}/library/share-requests/{request_id}/approve", json={}, headers=admin
    )
    assert response.status_code == 200, response.text


def test_owner_can_self_approve_own_draft(client: TestClient, api: str) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset_id = insert_asset(owner_id=owner["id"], name="draft-self.png")

    response = client.post(
        f"{api}/library/drafts/{asset_id}/approve", json={}, headers=owner_h
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["state"] == "active"
    assert response.json()["data"]["visibility"] == "personal"


def test_reviewing_someone_elses_draft_requires_the_permission(
    client: TestClient, api: str
) -> None:
    admin = admin_headers(client)
    owner, _ = make_user(client, admin, LIB_RW)
    stranger, stranger_h = make_user(client, admin, LIB_RW)
    asset_id = insert_asset(owner_id=owner["id"])

    denied = client.post(
        f"{api}/library/drafts/{asset_id}/approve", json={}, headers=stranger_h
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == 40381

    reviewer, reviewer_h = make_user(client, admin, REVIEWER_PERMISSIONS)
    approved = client.post(
        f"{api}/library/drafts/{asset_id}/approve",
        json={"reason": "可用"},
        headers=reviewer_h,
    )
    assert approved.status_code == 200, approved.text
    # 代审后归 owner，不归审核人
    assert approved.json()["data"]["ownerId"] == owner["id"]


def test_rejected_draft_restores_back_to_draft_not_to_library(
    client: TestClient, api: str
) -> None:
    """驳回 = 进回收站；恢复必须回到草稿箱，否则「审核」这一步被绕过。"""
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset_id = insert_asset(owner_id=owner["id"], name="draft-reject.png")

    rejected = client.post(
        f"{api}/library/drafts/{asset_id}/reject",
        json={"reason": "构图太乱"},
        headers=owner_h,
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["data"]["state"] == "trash"
    row = fetch_asset(asset_id)
    assert row is not None
    assert row["trash_reason"] == "rejected"
    assert row["trashed_from_state"] == "draft"
    assert row["visibility"] == "personal"

    restored = client.post(f"{api}/library/trash/{asset_id}/restore", headers=owner_h)
    assert restored.status_code == 200, restored.text
    assert restored.json()["data"]["state"] == "draft"


def test_concurrent_draft_decisions_only_one_wins(
    client: TestClient, api: str
) -> None:
    """并发审批以条件 UPDATE 为准：后到者 409，不写第二条轨迹。

    串行测试构造不出真并发，这里用「拿着 draft 快照、库里已被别人采纳」复现
    那个窗口（与 purge/restore 竞态同一手法）。
    """
    import pytest
    from sqlalchemy import select

    from core.context import CurrentUser
    from core.exceptions import StateChanged
    from db.session import get_session_factory
    from infra import get_storage
    from modules.library.lifecycle import LifecycleService
    from modules.library.models import LibraryAsset, LibraryDraftReview

    admin = admin_headers(client)
    owner, _ = make_user(client, admin, LIB_RW)
    asset_id = insert_asset(owner_id=owner["id"], name="race.png")

    async def scenario() -> None:
        factory = get_session_factory()
        async with factory() as session:
            stale = await session.get(LibraryAsset, asset_id)
            assert stale is not None and stale.state == "draft"

            # 另一个审批人几乎同时提交：同一版本 → 采纳成功
            async with factory() as other:
                live = await other.get(LibraryAsset, asset_id)
                assert live is not None
                live.state = "active"
                live.state_version += 1
                await other.commit()

            actor = CurrentUser(id=owner["id"], name="owner")
            with pytest.raises(StateChanged):
                await LifecycleService(session, get_storage())._apply_decision(
                    stale,
                    actor,
                    decision="approved",
                    reason=None,
                    values={"state": "active", "visibility": "personal"},
                )

        async with factory() as check:
            reviewed = (
                await check.scalars(
                    select(LibraryDraftReview).where(
                        LibraryDraftReview.asset_id == asset_id
                    )
                )
            ).all()
            assert reviewed == [], "输掉抢占的一方不能再写一条审批轨迹"

    asyncio.run(scenario())


def test_purge_removes_the_row_and_the_file(client: TestClient, api: str) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="indigo")

    deleted = client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    assert deleted.status_code == 200

    # 回收站里的条目不再提供预览与下载（否则「删除」只是个标签）
    served = client.get(f"{api}/library/assets/{asset['id']}/file", headers=owner_h)
    assert served.status_code == 404

    purged = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert purged.status_code == 200, purged.text
    assert fetch_asset(asset["id"]) is None
    assert client.get(f"{api}/library/assets/{asset['id']}", headers=owner_h).status_code == 404


def test_purge_frees_our_blob_even_when_someone_else_has_the_same_bytes(
    client: TestClient, api: str
) -> None:
    """「同一份字节」不等于「同一个对象」，引用计数必须按 `storage_key` 判。

    内容寻址的 key 是 `<digest><扩展名>`：同一张图以 `.jpg` / `.jpeg` 上传会落到
    两个**不同**的对象上，但 `sha256` 相同。原来按 sha256 数引用，别人也有同样
    字节时 `others > 0`，于是我们自己那个对象永远不删——行没了、回收站清了、
    字节还躺在存储里，只有扫孤儿文件才发现得了一次一次地漏。
    """
    admin = admin_headers(client)
    _, first_h = make_user(client, admin, LIB_RW)
    _, second_h = make_user(client, admin, LIB_RW)
    mine = upload_image(client, api, first_h, name="同一张.jpg", color="teal", fmt="JPEG")
    theirs = upload_image(client, api, second_h, name="同一张.jpeg", color="teal", fmt="JPEG")

    row_mine, row_theirs = fetch_asset(mine["id"]), fetch_asset(theirs["id"])
    assert row_mine and row_theirs
    assert row_mine["sha256"] == row_theirs["sha256"], "前提：两份字节完全一致"
    assert row_mine["storage_key"] != row_theirs["storage_key"], (
        "前提：扩展名不同 → 内容寻址落到两个不同对象"
    )
    assert row_mine["cover_key"] == row_theirs["cover_key"], "缩略图按 digest 归一，是同一个对象"

    client.delete(f"{api}/library/assets/{mine['id']}", headers=first_h)
    purged = client.delete(f"{api}/library/trash/{mine['id']}", headers=first_h)
    assert purged.status_code == 200, purged.text
    assert blob_exists(row_mine["storage_key"]), (
        "彻底删除只删记录，物理字节等孤儿清理按保护期回收（P1-3）"
    )

    # 把自己那份对象改老到保护期之外，再跑一轮孤儿清理：必须按对象 key 数引用，
    # 不能按 sha256 —— 否则「别人也有同样字节」会让我们这份永远成孤儿。
    import os
    import time

    from infra import get_storage
    from modules.library import maintenance

    local = get_storage().local_path(row_mine["storage_key"])
    assert local is not None
    old = time.time() - 2 * 3600
    os.utime(local, (old, old))
    asyncio.run(maintenance.run_orphan_gc(min_age_hours=1))

    assert not blob_exists(row_mine["storage_key"]), (
        "保护期外、没人引用的对象必须被孤儿清理删掉（sha256 相同不代表同一个对象）"
    )
    assert blob_exists(row_theirs["storage_key"]), "别人那份对象一个字节都不能动"
    assert blob_exists(row_mine["cover_key"] or ""), "缩略图还被别人的行用着，不能跟着删"


def _clear_cover_key(asset_id: str) -> None:
    """把缩略图键清空：模拟「这条资产没有 preview」的存量数据。"""
    from sqlalchemy import update

    from db.session import get_session_factory
    from modules.library.models import LibraryAsset

    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(LibraryAsset)
                .where(LibraryAsset.id == asset_id)
                .values(cover_key="")
            )
            await session.commit()

    asyncio.run(run())


def test_purge_is_blocked_while_referenced(client: TestClient, api: str) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="coral")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    insert_download_job(asset["id"])

    blocked = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert blocked.status_code == 409
    assert blocked.json()["code"] == 40986
    assert blocked.json()["details"]["references"], "必须说清「谁在引用」，否则用户只能猜"


def test_delete_on_a_trashed_entry_is_a_conflict(client: TestClient, api: str) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="khaki")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)

    again = client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    assert again.status_code == 409

    not_in_trash = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert not_in_trash.status_code == 200
    # 已经彻底删掉，再调 restore 是 404（行都不在了）
    assert (
        client.post(f"{api}/library/trash/{asset['id']}/restore", headers=owner_h).status_code
        == 404
    )


def test_leader_narrow_gate_deletes_in_one_step_with_an_audit_record(
    client: TestClient, api: str
) -> None:
    """设计 §3.4.1：`owner=me ∧ 只共享给本组 ∧ 我是组长` → 撤销 + 删除一步完成。"""
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_PERMISSIONS + ["library:share:direct"])
    group = make_group(client, admin, [owner["id"]])
    client.put(
        f"{api}/library/groups/{group['id']}/leaders",
        json={"userIds": [owner["id"]]},
        headers=admin,
    )
    asset = upload_image(client, api, owner_h, color="plum")

    shared = client.post(
        f"{api}/library/share-requests",
        json={"assetId": asset["id"], "target": "group", "groupId": group["id"]},
        headers=owner_h,
    ).json()["data"]
    assert shared["status"] == "approved"

    # 不传开关：409，但告诉前端「你可以一步走」
    blocked = client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    assert blocked.status_code == 409
    assert blocked.json()["code"] == 40981
    assert blocked.json()["details"]["canRevokeAndDelete"] is True

    # 但缺理由时仍然拒绝：撤销共享必须留理由
    no_reason = client.delete(
        f"{api}/library/assets/{asset['id']}",
        params={"revokeOwnGroupShare": "true"},
        headers=owner_h,
    )
    assert no_reason.status_code == 400
    assert no_reason.json()["code"] == 40081

    done = client.delete(
        f"{api}/library/assets/{asset['id']}",
        params={"revokeOwnGroupShare": "true", "reason": "本组用完，清理"},
        headers=owner_h,
    )
    assert done.status_code == 200, done.text

    row = fetch_asset(asset["id"])
    assert row is not None
    assert row["state"] == "trash"
    assert row["visibility"] == "personal"
    # 不变式 B：回收站里不允许残留组行
    assert fetch_group_rows(asset["id"]) == []

    # 一步不等于不记录：必须留一条自审的已通过申请单
    requests = fetch_share_requests(asset["id"])
    combined = [item for item in requests if item["note"] == "self_leader_combined"]
    assert len(combined) == 1
    assert combined[0]["status"] == "approved"
    assert combined[0]["reviewer_id"] == owner["id"]
    assert combined[0]["action"] == "revoke"


def test_owner_deletes_team_shared_asset_in_one_step_without_reason(
    client: TestClient, api: str
) -> None:
    """所有者可直接删除团队共享素材：确认后自动写自审撤销单，不强制理由。"""
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_PERMISSIONS + ["library:share:direct"])
    asset = upload_image(client, api, owner_h, color="salmon")
    shared = client.post(
        f"{api}/library/share-requests",
        json={"assetId": asset["id"], "target": "team"},
        headers=owner_h,
    ).json()["data"]
    assert shared["status"] == "approved"

    blocked = client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    assert blocked.status_code == 409

    done = client.delete(
        f"{api}/library/assets/{asset['id']}",
        params={"revokeShared": "true"},
        headers=owner_h,
    )
    assert done.status_code == 200, done.text

    row = fetch_asset(asset["id"])
    assert row is not None
    assert row["state"] == "trash"
    assert row["visibility"] == "personal"

    combined = [
        item for item in fetch_share_requests(asset["id"])
        if item["note"] == "owner_delete_combined"
    ]
    assert len(combined) == 1
    assert combined[0]["status"] == "approved"
    assert combined[0]["reviewer_id"] == owner["id"]
    assert combined[0]["action"] == "revoke"
    assert combined[0]["target"] == "team"


def test_owner_deletes_multi_group_shared_asset_in_one_step(
    client: TestClient, api: str
) -> None:
    """共享给多个组也允许所有者一步删除；每个组各留一条自审撤销单。"""
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_PERMISSIONS + ["library:share:direct"])
    group_a = make_group(client, admin, [owner["id"]])
    group_b = make_group(client, admin, [owner["id"]])
    asset = upload_image(client, api, owner_h, color="peru")
    for group in (group_a, group_b):
        response = client.post(
            f"{api}/library/share-requests",
            json={"assetId": asset["id"], "target": "group", "groupId": group["id"]},
            headers=owner_h,
        )
        assert response.status_code == 201, response.text

    done = client.delete(
        f"{api}/library/assets/{asset['id']}",
        params={"revokeShared": "true"},
        headers=owner_h,
    )
    assert done.status_code == 200, done.text
    row = fetch_asset(asset["id"])
    assert row is not None and row["state"] == "trash"
    assert fetch_group_rows(asset["id"]) == []
    combined = [
        item for item in fetch_share_requests(asset["id"])
        if item["note"] == "owner_delete_combined"
    ]
    assert len(combined) == 2
    assert {item["group_id"] for item in combined} == {group_a["id"], group_b["id"]}


def test_narrow_gate_does_not_apply_when_shared_to_two_groups(
    client: TestClient, api: str
) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_PERMISSIONS + ["library:share:direct"])
    group_a = make_group(client, admin, [owner["id"]])
    group_b = make_group(client, admin, [owner["id"]])
    client.put(
        f"{api}/library/groups/{group_a['id']}/leaders",
        json={"userIds": [owner["id"]]},
        headers=admin,
    )
    asset = upload_image(client, api, owner_h, color="orchid")
    for group in (group_a, group_b):
        response = client.post(
            f"{api}/library/share-requests",
            json={"assetId": asset["id"], "target": "group", "groupId": group["id"]},
            headers=owner_h,
        )
        assert response.status_code == 201, response.text

    blocked = client.delete(
        f"{api}/library/assets/{asset['id']}",
        params={"revokeOwnGroupShare": "true", "reason": "试试"},
        headers=owner_h,
    )
    assert blocked.status_code == 409
    assert blocked.json()["details"]["canRevokeAndDelete"] is False, (
        "共享给多个组时会影响本组之外的人，必须走完整撤销审批"
    )


def test_admin_delete_of_shared_asset_requires_reason_and_records_self_review(
    client: TestClient, api: str
) -> None:
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, SHARE_PERMISSIONS + ["library:share:direct"])
    group = make_group(client, admin, [owner["id"]])
    asset = upload_image(client, api, owner_h, color="steelblue")
    client.post(
        f"{api}/library/share-requests",
        json={"assetId": asset["id"], "target": "group", "groupId": group["id"]},
        headers=owner_h,
    )

    missing_reason = client.delete(f"{api}/library/assets/{asset['id']}", headers=admin)
    assert missing_reason.status_code == 400

    done = client.delete(
        f"{api}/library/assets/{asset['id']}",
        params={"reason": "违规素材"},
        headers=admin,
    )
    assert done.status_code == 200, done.text
    row = fetch_asset(asset["id"])
    assert row is not None and row["state"] == "trash"
    assert fetch_group_rows(asset["id"]) == []
    forced = [item for item in fetch_share_requests(asset["id"]) if item["note"] == "admin_forced"]
    assert forced and forced[0]["status"] == "approved"


def test_purge_gives_up_when_the_row_was_restored_meanwhile(
    client: TestClient, api: str
) -> None:
    """彻底删除与恢复竞态：以 DELETE 的 rowcount 为准，删不到就什么都不动。

    旧顺序是「先删子表、最后删主行」：并发 restore 把行改回 active 时，
    最后那条 `WHERE state='trash'` 静默命中 0 行、commit 照做、字节照删。
    用户看到「恢复成功」，拿回来的是没有标签、原文件 404 的空壳——不可逆。

    这里用「拿着 trash 快照、库里已恢复」复现那个窗口（串行测试构造不出真并发）。
    """
    import asyncio

    from db.session import get_session_factory
    from infra import get_storage
    from modules.library.lifecycle import LifecycleService
    from modules.library.models import LibraryAsset

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="orchid")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)

    async def scenario() -> None:
        factory = get_session_factory()
        async with factory() as session:
            snapshot = await session.get(LibraryAsset, asset["id"])
            assert snapshot is not None and snapshot.state == "trash"

            # 模拟另一个会话在这中间完成了 restore
            async with factory() as other:
                live = await other.get(LibraryAsset, asset["id"])
                assert live is not None
                live.state = "active"
                await other.commit()

            await LifecycleService(session, get_storage())._purge_row(snapshot, None)

    asyncio.run(scenario())

    survived = fetch_asset(asset["id"])
    assert survived is not None, "被恢复的记录不该被物理删除"
    assert survived["state"] == "active"
    served = client.get(f"{api}/library/assets/{asset['id']}/file", headers=owner_h)
    assert served.status_code == 200, "字节也不该被删掉"


def test_purge_reports_conflict_when_restored_midway(
    client: TestClient, api: str
) -> None:
    """并发恢复后彻底删除要报 409，不能 200 + 静默跳过。

    用户点「彻底删除」时另一处恢复成功：DELETE 命中 0 行。静默返回 200 会让
    用户以为不可逆动作已完成，实际素材还在库里，审计里也没有 purge 行。
    """
    import pytest

    from core.context import CurrentUser
    from core.exceptions import StateChanged
    from db.session import get_session_factory
    from infra import get_storage
    from modules.library import lifecycle as lifecycle_module
    from modules.library.lifecycle import LifecycleService
    from modules.library.models import LibraryAsset

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="teal")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)

    async def restore_then_empty(session: object, ids: list[str]) -> dict[str, object]:
        # 模拟「引用检查进行时，另一处恢复了这条素材」
        async with get_session_factory()() as other:
            live = await other.get(LibraryAsset, asset["id"])
            assert live is not None
            live.state = "active"
            live.visibility = "personal"
            live.deleted_at = None
            live.trashed_from_state = None
            live.trash_reason = None
            await other.commit()
        return {}

    def scenario() -> None:
        async def run() -> None:
            async with get_session_factory()() as session:
                actor = CurrentUser(id=owner["id"], name="owner")
                service = LifecycleService(session, get_storage())
                with pytest.raises(StateChanged):
                    await service.purge(asset["id"], actor)

        asyncio.run(run())

    original = lifecycle_module.ask_library_references
    lifecycle_module.ask_library_references = restore_then_empty
    try:
        scenario()
    finally:
        lifecycle_module.ask_library_references = original

    survived = fetch_asset(asset["id"])
    assert survived is not None and survived["state"] == "active"
    assert client.get(
        f"{api}/library/assets/{asset['id']}/file", headers=owner_h
    ).status_code == 200


def test_purge_cancels_pending_share_requests(client: TestClient, api: str) -> None:
    """彻底删除要把挂在它上面的 pending 申请单一起关掉。

    不关的话，审批人点「通过 / 驳回」只会拿到 404「资产不存在」，
    申请单永远留在待办列表里，健康检查的陈旧告警也清不掉。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    group = make_group(client, admin, [owner["id"]])
    asset = upload_image(client, api, owner_h, color="salmon")
    submitted = client.post(
        f"{api}/library/share-requests",
        json={"assetId": asset["id"], "target": "group", "groupId": group["id"]},
        headers=owner_h,
    )
    assert submitted.status_code in (200, 201), submitted.text
    request_id = submitted.json()["data"]["id"]

    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    purged = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert purged.status_code == 200, purged.text

    rows = fetch_share_requests(asset["id"])
    assert rows, "申请单本身要留档，不能跟着资产一起消失"
    assert all(item["status"] != "pending" for item in rows), "不能留一条永远审不掉的 pending"
    assert any(item["id"] == request_id for item in rows)


def test_trash_entries_cannot_be_edited(client: TestClient, api: str) -> None:
    """回收站里的条目只能恢复或彻底删除，不能再改名、打标签。

    `load_visible` 走的是 `can_read`，而它对 owner 直接放行、不看 `state`。
    于是删除语义变成「只是换个桶」：还能继续改名换标签，管理员也能静默改
    别人回收站里的内容，而 purge 前的这些写入没有任何业务含义。
    """
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="plum")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    before = fetch_asset(asset["id"])
    assert before is not None

    renamed = client.patch(
        f"{api}/library/assets/{asset['id']}",
        json={"name": "改个名.png"},
        headers=owner_h,
    )
    assert renamed.status_code == 400, renamed.text
    assert renamed.json()["code"] == 40088

    tagged = client.post(
        f"{api}/library/assets/bulk",
        json={"ids": [asset["id"]], "action": "addTag", "payload": {"tagIds": ["t-any"]}},
        headers=owner_h,
    )
    assert tagged.status_code == 200
    body = tagged.json()["data"]
    assert body["failed"] == 1
    assert body["results"][0]["errorCode"] == 40088

    still = fetch_asset(asset["id"])
    assert still is not None and still["state"] == "trash"
    assert still["state_version"] == before["state_version"], "被拒的修改不该留下版本变更"


def test_restore_is_a_readable_conflict_when_a_duplicate_was_reuploaded(
    client: TestClient, api: str
) -> None:
    """回收站旧行：同内容再上传直接 409；恢复路径遇到库里已有同内容仍给可读 409。"""
    from library_support import insert_asset, png_bytes

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)

    first = upload_image(client, api, owner_h, name="重复-a.png", color="gold")
    trashed = client.delete(f"{api}/library/assets/{first['id']}", headers=owner_h)
    assert trashed.status_code == 200, trashed.text

    # 审查 P2-12 后：回收站里有同内容时，再上传直接 409（不再新建 active 行）
    reupload = client.post(
        f"{api}/library/assets/upload",
        content=png_bytes(color="gold"),
        params={"filename": "重复-b.png", "kind": "image"},
        headers=owner_h,
    )
    assert reupload.status_code == 409, reupload.text
    assert "回收站" in reupload.json()["message"]

    row = fetch_asset(first["id"])
    assert row is not None and row["state"] == "trash"
    # 恢复冲突路径仍需可读 409：模拟库里已经有一条同内容的 active 行
    insert_asset(
        owner_id=owner["id"],
        kind="image",
        state="active",
        sha256=row["sha256"],
        mime_type="image/png",
        name="重复-b.png",
    )
    restored = client.post(f"{api}/library/trash/{first['id']}/restore", headers=owner_h)
    assert restored.status_code == 409, restored.text
    assert "内容相同" in restored.json()["message"]
    still = fetch_asset(first["id"])
    assert still is not None and still["state"] == "trash"


def _insert_frame_batch(
    owner_id: str,
    asset_ids: list[str],
    *,
    status: str = "running",
    expires_at: object | None = None,
) -> str:
    """造一条帧候选批次（inputs_json 冻结引用了这些资产）。"""
    import json
    from datetime import UTC, datetime, timedelta

    from modules.template_pack.models import TemplateFrameBatch

    async def run() -> str:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            row = TemplateFrameBatch(
                owner_id=owner_id,
                spec_key="lifecycle-frame-spec",
                spec_version=1,
                status=status,
                image_model="agnes-image-2.5-flash",
                candidate_count=1,
                inputs_json=json.dumps(
                    {
                        "referenceAssetIds": asset_ids,
                        "frames": [
                            {
                                "videoAssetId": "not-an-asset",
                                "targetAssetId": asset_ids[0],
                            }
                        ],
                    }
                ),
                expires_at=expires_at
                if expires_at is not None
                else datetime.now(UTC) + timedelta(hours=1),
            )
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _set_frame_batch_status(batch_id: str, status: str) -> None:
    from sqlalchemy import update

    from db.session import get_session_factory
    from modules.template_pack.models import TemplateFrameBatch

    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                update(TemplateFrameBatch)
                .where(TemplateFrameBatch.id == batch_id)
                .values(status=status)
            )
            await session.commit()

    asyncio.run(run())


def test_purge_is_blocked_while_a_live_frame_batch_references_the_asset(
    client: TestClient, api: str
) -> None:
    """长期存活的候选批次还捏着输入素材时，不能把素材彻底删掉。"""
    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="plum")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    batch_id = _insert_frame_batch(str(owner["id"]), [str(asset["id"])])

    blocked = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == 40986
    references = blocked.json()["details"]["references"]
    assert any(batch_id in item for item in references), references

    _set_frame_batch_status(batch_id, "discarded")
    purged = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert purged.status_code == 200, purged.text
    assert fetch_asset(asset["id"]) is None


def test_expired_frame_batch_does_not_block_purge(client: TestClient, api: str) -> None:
    from datetime import UTC, datetime, timedelta

    admin = admin_headers(client)
    owner, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="teal")
    client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    _insert_frame_batch(
        str(owner["id"]),
        [str(asset["id"])],
        status="succeeded",
        expires_at=datetime.now(UTC) - timedelta(seconds=5),
    )

    purged = client.delete(f"{api}/library/trash/{asset['id']}", headers=owner_h)
    assert purged.status_code == 200, purged.text


def test_purge_keeps_blob_reuploaded_while_purging(
    client: TestClient, api: str, tmp_path
) -> None:
    """彻底删除与并发同内容上传竞态（2026-12-27 审查 P1-3）。

    旧顺序是「删行前数引用（=0）→ 删行提交 → 删对象」。另一个用户在这中间
    上传同一份字节，会重写同一个内容寻址对象并落一条新 active 行；旧删除随后
    仍按过期快照删掉对象，新资产行在、字节没了，而且再传同一文件会被自己的
    active 行命中，永远不会自愈。

    这里让并发上传在「写完对象、还没落库」处停住：修复前彻底删除直接删完
    对象，放行上传后新行指向一个已不存在的字节；修复后删除方在 key 锁上等
    上传提交，重新数引用时能看到新行，跳过删除。
    """
    from pathlib import Path

    from core.context import CurrentUser
    from db.session import get_session_factory
    from infra import get_storage
    from modules.library.lifecycle import LifecycleService
    from modules.library.models import LibraryAsset
    from modules.library.service import LibraryService

    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    asset = upload_image(client, api, owner_h, color="olive", name="race-source.png")
    row = fetch_asset(asset["id"])
    assert row is not None
    key = row["storage_key"]
    storage = get_storage()
    local = storage.local_path(key)
    assert local is not None, "测试用本地存储"
    upload_copy = tmp_path / "race-copy.png"
    upload_copy.write_bytes(Path(local).read_bytes())

    trashed = client.delete(f"{api}/library/assets/{asset['id']}", headers=owner_h)
    assert trashed.status_code == 200, trashed.text

    other, _ = make_user(client, admin, LIB_RW)

    class _PauseAfterBlobPut:
        """上传用的存储代理：原片对象一写完就停住，等测试放行再让上传落库。"""

        def __init__(self, inner: object, put_done: asyncio.Event, resume: asyncio.Event) -> None:
            self._inner = inner
            self._target = key
            self._put_done = put_done
            self._resume = resume

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def put_file(self, object_key, path, mime="application/octet-stream"):
            await self._inner.put_file(object_key, path, mime)
            if object_key == self._target:
                self._put_done.set()
                await self._resume.wait()

    async def scenario() -> str:
        factory = get_session_factory()
        put_done = asyncio.Event()
        resume = asyncio.Event()

        async def upload_same_bytes() -> str:
            async with factory() as uploader:
                proxy = _PauseAfterBlobPut(storage, put_done, resume)
                created = await LibraryService(uploader, proxy)._ingest(
                    upload_copy,
                    filename=upload_copy.name,
                    extension=".png",
                    mime="image/png",
                    size=upload_copy.stat().st_size,
                    kind="image",
                    actor=CurrentUser(id=other["id"], name="other"),
                    origin="upload",
                    source_key=None,
                )
                return created.id

        async def purge_old_row() -> bool:
            async with factory() as session:
                snapshot = await session.get(LibraryAsset, asset["id"])
                assert snapshot is not None and snapshot.state == "trash"
                return await LifecycleService(session, storage)._purge_row(snapshot, None)

        upload_task = asyncio.create_task(upload_same_bytes())
        await asyncio.wait_for(put_done.wait(), timeout=10)
        purge_task = asyncio.create_task(purge_old_row())
        # 修复后 purge 会卡在 key 锁上等上传提交；修复前它在这段时间内已经删完对象
        await asyncio.wait({purge_task}, timeout=1.0)
        resume.set()
        purged = await asyncio.wait_for(purge_task, timeout=10)
        assert purged is True
        return await asyncio.wait_for(upload_task, timeout=10)

    reuploaded_id = asyncio.run(scenario())

    assert fetch_asset(asset["id"]) is None, "回收站旧行应已彻底删除"
    reuploaded = fetch_asset(reuploaded_id)
    assert reuploaded is not None and reuploaded["storage_key"] == key
    assert blob_exists(key), "新资产行还在，原对象却被旧删除按过期快照删掉了"
