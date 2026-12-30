"""脚本库（编导成稿）接口：增改查、列表筛选排序、复制改写与权限（任务 01）。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import TeardownCreativeScript, TeardownScriptVideo

API = "/api/v1/teardown/creative-scripts"
TITLE_PREFIX = "sl-test-"


def _body(*lines: str) -> dict:
    return {
        "shots": [
            {
                "index": i + 1,
                "segment": "痛点共情" if i == 0 else "卖点强化",
                "durationSec": 5,
                "speaker": "模特",
                "voiceover": line,
                "visualPrompt": "中景",
            }
            for i, line in enumerate(lines)
        ]
    }


@pytest.fixture()
def clean_scripts() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            ids = list(
                await session.scalars(
                    select(TeardownCreativeScript.id).where(
                        TeardownCreativeScript.title.like(TITLE_PREFIX + "%")
                    )
                )
            )
            if ids:
                await session.execute(
                    delete(TeardownScriptVideo).where(TeardownScriptVideo.script_id.in_(ids))
                )
                await session.execute(
                    delete(TeardownCreativeScript).where(TeardownCreativeScript.id.in_(ids))
                )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _user_headers(client: TestClient, admin: dict[str, str], perms: list[str]) -> dict[str, str]:
    code = "slrole" + suffix()
    role = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert role.status_code == 201, role.text
    role_id = role.json()["data"]["id"]
    created = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role_id],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    return login(client, code, "pass-12345")


def test_create_get_update_roundtrip(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    created = client.post(
        API,
        json={
            "title": f"{TITLE_PREFIX}哺乳期胸型",
            "category": "口播",
            "body": _body("第一句", "第二句"),
            "references": [
                {
                    "reportId": "r-1",
                    "itemId": "i-1",
                    "kind": "segment",
                    "segmentIndex": 0,
                    "label": "痛点共情",
                    "excerpt": "摘录",
                }
            ],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    script_id = data["id"]
    assert data["status"] == "draft"
    assert data["body"]["shots"][0]["voiceover"] == "第一句"
    assert data["body"]["shots"][0]["durationSec"] == 5
    assert data["references"][0]["label"] == "痛点共情"

    got = client.get(f"{API}/{script_id}", headers=headers)
    assert got.status_code == 200, got.text
    assert got.json()["data"]["title"] == f"{TITLE_PREFIX}哺乳期胸型"

    updated = client.put(
        f"{API}/{script_id}",
        json={"title": f"{TITLE_PREFIX}改过的标题", "body": _body("改过的第一句")},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    payload = updated.json()["data"]
    assert payload["title"] == f"{TITLE_PREFIX}改过的标题"
    assert len(payload["body"]["shots"]) == 1
    assert payload["body"]["shots"][0]["voiceover"] == "改过的第一句"
    # 没传的字段不动
    assert payload["category"] == "口播"
    assert payload["references"][0]["label"] == "痛点共情"


def test_list_default_fix_priority_and_filters(
    client: TestClient, clean_scripts: None
) -> None:
    headers = admin_headers(client)

    def mk(name: str, lines: list[str]) -> str:
        resp = client.post(
            API, json={"title": TITLE_PREFIX + name, "body": _body(*lines)}, headers=headers
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["data"]["id"]

    pending = mk("待审的", ["钢圈勒一天"])
    fix = mk("需改的", ["痛点开口"])
    draft = mk("草稿的", ["另一条"])

    async def tweak() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownCreativeScript, fix)
            assert row is not None
            row.status = "changes_requested"
            await session.flush()
            row2 = await session.get(TeardownCreativeScript, pending)
            assert row2 is not None
            row2.status = "pending_review"
            await session.flush()
            session.add(TeardownScriptVideo(script_id=fix, video_id="v-sl-1", created_by="x"))
            await session.commit()

    asyncio.run(tweak())

    listed = client.get(API, params={"q": TITLE_PREFIX}, headers=headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    assert body["total"] == 3
    assert body["items"][0]["id"] == fix  # 需改优先
    assert body["items"][0]["videoCount"] == 1

    only_fix = client.get(
        API, params={"q": TITLE_PREFIX, "status": "changes_requested"}, headers=headers
    ).json()["data"]
    assert [it["id"] for it in only_fix["items"]] == [fix]

    with_videos = client.get(
        API, params={"q": TITLE_PREFIX, "hasVideos": "true"}, headers=headers
    ).json()["data"]
    assert [it["id"] for it in with_videos["items"]] == [fix]
    without = client.get(
        API, params={"q": TITLE_PREFIX, "hasVideos": "false"}, headers=headers
    ).json()["data"]
    assert {it["id"] for it in without["items"]} == {pending, draft}

    by_line = client.get(API, params={"q": "钢圈勒一天"}, headers=headers).json()["data"]
    assert [it["id"] for it in by_line["items"]] == [pending]

    mine = client.get(API, params={"q": TITLE_PREFIX, "scope": "mine"}, headers=headers).json()["data"]
    assert mine["total"] == 3
    assert client.get(API, params={"q": TITLE_PREFIX, "sort": "time"}, headers=headers).status_code == 200
    assert client.get(API, params={"status": "nope"}, headers=headers).status_code == 400
    assert client.get(API, params={"sort": "roi"}, headers=headers).status_code == 422


def test_copy_creates_draft(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    src = client.post(
        API,
        json={"title": TITLE_PREFIX + "原稿", "category": "剧情", "body": _body("原句")},
        headers=headers,
    ).json()["data"]
    copied = client.post(f"{API}/{src['id']}/copy", json={}, headers=headers)
    assert copied.status_code == 201, copied.text
    data = copied.json()["data"]
    assert data["id"] != src["id"]
    assert data["title"] == f"{TITLE_PREFIX}原稿 · 改写"
    assert data["status"] == "draft"
    assert data["category"] == "剧情"
    assert data["body"]["shots"][0]["voiceover"] == "原句"


def test_permissions_and_owner_edit(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    src = client.post(
        API, json={"title": TITLE_PREFIX + "权限", "body": _body("句")}, headers=admin
    ).json()["data"]

    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    assert client.get(API, params={"q": TITLE_PREFIX}, headers=reader).status_code == 200
    assert client.post(API, json={"title": TITLE_PREFIX + "x"}, headers=reader).status_code == 403

    other_editor = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:manage", "teardown:analyze", "page:teardown-scripts"],
    )
    # 别人的脚本不能直接改（管理权也不行 —— 审核走 03 的独立接口）
    assert (
        client.put(f"{API}/{src['id']}", json={"title": "x"}, headers=other_editor).status_code
        == 403
    )
    assert client.post(API, json={"title": TITLE_PREFIX + "他建的"}, headers=other_editor).status_code == 201

    no_page = _user_headers(client, admin, ["teardown:read"])
    assert client.get(API, params={"q": TITLE_PREFIX}, headers=no_page).status_code in (401, 403)
