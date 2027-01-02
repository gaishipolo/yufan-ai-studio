"""创意脚本（V9.2 04）接口：按段脚本 + 每次保存生成版本 + 权限与旧接口清理。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import TeardownContentScript, TeardownContentScriptVersion

API = "/api/v1/teardown/content-scripts"
TITLE_PREFIX = "cs-test-"


def _segment(
    key: str = "A",
    *,
    content: str = "早上出门，最怕外套一坐就皱。",
    visual: str = "起身 · 外套起皱特写",
    subtitle: str = "一坐就皱？",
    mode: str = "live",
    benchmark: dict | None = None,
) -> dict:
    bench = benchmark or {
        "reportId": "rep-1",
        "itemId": "item-1",
        "segmentIndex": 0,
        "shotId": "sh-6",
        "label": "场景钩子",
        "itemTitle": "通勤外套 · 三个场合",
        "startSec": 0,
        "endSec": 4,
        "excerpt": "一坐下，外套就皱得像揉过的纸。",
    }
    return {
        "key": key,
        "benchmark": [bench],
        "content": content,
        "visual": visual,
        "subtitle": subtitle,
        "assign": {"mode": mode, "assigneeId": None},
    }


@pytest.fixture()
def clean_scripts() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            ids = list(
                await session.scalars(
                    select(TeardownContentScript.id).where(
                        TeardownContentScript.title.like(TITLE_PREFIX + "%")
                    )
                )
            )
            if ids:
                await session.execute(
                    delete(TeardownContentScriptVersion).where(
                        TeardownContentScriptVersion.script_id.in_(ids)
                    )
                )
                await session.execute(
                    delete(TeardownContentScript).where(TeardownContentScript.id.in_(ids))
                )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _user_headers(
    client: TestClient, admin: dict[str, str], perms: list[str]
) -> dict[str, str]:
    code = "csrole" + suffix()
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


def test_content_script_versions_roundtrip(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    created = client.post(
        API,
        json={
            "title": f"{TITLE_PREFIX}通勤外套按段脚本",
            "category": "口播",
            "segments": [
                _segment("A"),
                _segment("C", content="一件外套，三套都能穿。", mode="aigc"),
            ],
            "references": [
                {
                    "reportId": "rep-1",
                    "itemId": "item-1",
                    "segmentIndex": 0,
                    "shotId": "sh-6",
                    "label": "场景钩子",
                    "excerpt": "一坐下，外套就皱得像揉过的纸。",
                }
            ],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    script_id = data["id"]
    assert data["status"] == "draft"
    assert data["frameworkCode"] == "A+C"
    assert data["currentVersionNo"] == 1
    assert [v["versionNo"] for v in data["versions"]] == [1]
    current = data["currentVersion"]
    assert current["versionNo"] == 1
    assert current["segments"][0]["key"] == "A"
    assert current["segments"][0]["benchmark"][0]["reportId"] == "rep-1"
    assert current["segments"][0]["benchmark"][0]["startSec"] == 0
    assert current["segments"][0]["benchmark"][0]["endSec"] == 4
    assert current["segments"][0]["assign"]["mode"] == "live"
    assert current["segments"][1]["assign"]["mode"] == "aigc"
    assert current["references"][0]["label"] == "场景钩子"
    v1_id = current["id"]

    saved = client.post(
        f"{API}/{script_id}/versions",
        json={
            "segments": [
                _segment("A", content="改过的开头。"),
                _segment("C", content="改过的卖点。", mode="edit"),
                _segment("D", content="通勤清单放下面，点开对照。", mode="existing"),
            ]
        },
        headers=headers,
    )
    assert saved.status_code == 201, saved.text
    detail = saved.json()["data"]
    assert detail["currentVersionNo"] == 2
    assert detail["frameworkCode"] == "A+C+D"
    assert [v["versionNo"] for v in detail["versions"]] == [2, 1]
    assert detail["currentVersion"]["segments"][0]["content"] == "改过的开头。"
    assert detail["currentVersion"]["segments"][2]["key"] == "D"
    v2_id = detail["currentVersion"]["id"]

    old = client.get(f"{API}/{script_id}/versions/{v1_id}", headers=headers)
    assert old.status_code == 200, old.text
    assert old.json()["data"]["versionNo"] == 1
    assert old.json()["data"]["segments"][0]["content"] == "早上出门，最怕外套一坐就皱。"
    assert len(old.json()["data"]["segments"]) == 2

    new = client.get(f"{API}/{script_id}/versions/{v2_id}", headers=headers)
    assert new.status_code == 200, new.text
    assert new.json()["data"]["segments"][1]["content"] == "改过的卖点。"

    listed = client.get(API, params={"q": TITLE_PREFIX, "scope": "mine"}, headers=headers)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    row = next(item for item in page["items"] if item["id"] == script_id)
    assert row["currentVersionNo"] == 2
    assert row["frameworkCode"] == "A+C+D"
    assert page["total"] >= 1
    assert page["page"] == 1

    missing = client.get(f"{API}/nope", headers=headers)
    assert missing.status_code == 404


def test_content_script_write_permission_and_owner(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    writer = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:script_write", "page:teardown-scripts"],
    )
    other_writer = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:script_write", "page:teardown-scripts"],
    )

    denied = client.post(
        API,
        json={"title": f"{TITLE_PREFIX}只读角色", "segments": []},
        headers=reader,
    )
    assert denied.status_code == 403, denied.text

    created = client.post(
        API,
        json={"title": f"{TITLE_PREFIX}权限测试", "segments": [_segment("A")]},
        headers=writer,
    )
    assert created.status_code == 201, created.text
    script_id = created.json()["data"]["id"]

    # 只读角色能看详情，但不能保存新版本
    assert client.get(f"{API}/{script_id}", headers=reader).status_code == 200
    assert (
        client.post(
            f"{API}/{script_id}/versions",
            json={"segments": [_segment("A", content="只读不能改")]},
            headers=reader,
        ).status_code
        == 403
    )
    # 其他有写权限的人也不能改别人的脚本
    forbidden = client.post(
        f"{API}/{script_id}/versions",
        json={"segments": [_segment("A", content="别人的脚本")]},
        headers=other_writer,
    )
    assert forbidden.status_code == 403, forbidden.text



def test_content_script_validation_and_old_routes_removed(
    client: TestClient, clean_scripts: None
) -> None:
    headers = admin_headers(client)
    empty = client.post(API, json={"title": "   ", "segments": []}, headers=headers)
    assert empty.status_code == 422, empty.text
    bad_key = client.post(
        API,
        json={"title": f"{TITLE_PREFIX}非法段位", "segments": [{**_segment("A"), "key": "E"}]},
        headers=headers,
    )
    assert bad_key.status_code == 422, bad_key.text
    duplicated = client.post(
        API,
        json={
            "title": f"{TITLE_PREFIX}重复段位",
            "segments": [
                {**_segment("A"), "key": "A"},
                {**_segment("C"), "key": "A"},
            ],
        },
        headers=headers,
    )
    assert duplicated.status_code == 400, duplicated.text
    assert "段位不能重复" in duplicated.text

    # 旧脚本库接口已下线
    assert client.get("/api/v1/teardown/creative-scripts", headers=headers).status_code == 404
    old_ref = "/api/v1/teardown/script-reference/sentences"
    assert client.get(old_ref, headers=headers).status_code == 404
