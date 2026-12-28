"""「最后一个超管」兜底要覆盖所有能撤掉超管等价的写路径（2026-12-27 审查 P1-2）。

审查取证：`_guard_has_superuser()` 只在 6 个入口调用；下面 5 条写路径同样
能让启用超管数归零，却没有守卫。每条都直接打接口复现：

- `set_user_permissions`：唯一超管的 `*` 来自个人授权，自己清空；
- `set_role_permissions`：唯一超管的 `*` 来自某个非 `is_superuser` 角色；
- `set_group_permissions`：唯一超管的 `*` 来自小组授权；
- `set_group_members`：把唯一超管移出那个带 `*` 的小组；
- `delete_group`：删掉那个带 `*` 的小组。

测试库 session 级共享：每个用例把种子 admin 重新启用，并把本文件造出来的
账号停用，避免残留的超管等价账号让后续「数超管」多出一个人。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from identity_support import make_user

API = "/api/v1/identity"
PREFIX = "lsu_"
LAST_SUPERUSER = 40926


def _reset_state() -> None:
    """回到「只有种子 admin 是启用超管」的基线。"""

    async def run() -> None:
        from sqlalchemy import update

        from db.session import get_session_factory
        from modules.identity.models import User

        async with get_session_factory()() as session:
            await session.execute(
                update(User).where(User.username == "admin").values(is_active=True)
            )
            await session.execute(
                update(User)
                .where(User.username.like(f"{PREFIX}%"))
                .values(is_active=False)
            )
            await session.commit()

    asyncio.run(run())


@pytest.fixture(autouse=True)
def _baseline() -> Iterator[None]:
    _reset_state()
    yield
    _reset_state()


def _admin_id(client: TestClient, admin: dict[str, str]) -> str:
    return client.get(f"{API}/me", headers=admin).json()["data"]["id"]


def _make_actor(
    client: TestClient, admin: dict[str, str], perms: list[str]
) -> tuple[dict, dict[str, str], dict]:
    """造一个测试账号；返回 (用户, 请求头, 角色)。"""
    return make_user(client, admin, f"{PREFIX}{suffix()}", perms)


def _only_superuser_left(
    client: TestClient, admin: dict[str, str], actor: dict[str, str]
) -> None:
    """停用种子 admin，让 actor 成为唯一启用的超管等价账号。"""
    admin_id = _admin_id(client, admin)
    resp = client.delete(f"{API}/users/{admin_id}", headers=actor)
    assert resp.status_code == 200, resp.text


def _group_with_star_for(
    client: TestClient, admin: dict[str, str], user_id: str
) -> str:
    """建一个带 `*` 授权的小组并把 user 放进去。"""
    created = client.post(
        f"{API}/groups", json={"name": f"lsu-group-{suffix()}"}, headers=admin
    )
    assert created.status_code == 201, created.text
    group_id = created.json()["data"]["id"]
    members = client.put(
        f"{API}/groups/{group_id}/members",
        json={"userIds": [user_id]},
        headers=admin,
    )
    assert members.status_code == 200, members.text
    grants = client.put(
        f"{API}/groups/{group_id}/permissions",
        json={"permissions": ["*"]},
        headers=admin,
    )
    assert grants.status_code == 200, grants.text
    return group_id


def test_clearing_personal_star_grant_of_last_superuser_is_rejected(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    bob, bob_headers, _ = _make_actor(client, admin, [])
    granted = client.put(
        f"{API}/users/{bob['id']}/permissions",
        json={"permissions": ["*"]},
        headers=admin,
    )
    assert granted.status_code == 200, granted.text
    _only_superuser_left(client, admin, bob_headers)

    resp = client.put(
        f"{API}/users/{bob['id']}/permissions",
        json={"permissions": []},
        headers=bob_headers,
    )
    assert resp.status_code == 409, f"{bob['username']} 清空个人 * 后系统已无超管：{resp.text}"
    assert resp.json()["code"] == LAST_SUPERUSER
    # 失败后个人 * 必须还在，否则同样锁死
    me = client.get(f"{API}/me", headers=bob_headers)
    assert me.status_code == 200, me.text
    assert "*" in me.json()["data"]["permissions"]


def test_clearing_role_star_grant_of_last_superuser_is_rejected(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _bob, bob_headers, role = _make_actor(client, admin, ["*"])
    _only_superuser_left(client, admin, bob_headers)

    resp = client.put(
        f"{API}/roles/{role['id']}/permissions",
        json={"permissions": []},
        headers=bob_headers,
    )
    assert resp.status_code == 409, f"清空角色 * 后系统已无超管：{resp.text}"
    assert resp.json()["code"] == LAST_SUPERUSER


def test_clearing_group_star_grant_of_last_superuser_is_rejected(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    bob, bob_headers, _ = _make_actor(client, admin, [])
    group_id = _group_with_star_for(client, admin, bob["id"])
    _only_superuser_left(client, admin, bob_headers)

    resp = client.put(
        f"{API}/groups/{group_id}/permissions",
        json={"permissions": []},
        headers=bob_headers,
    )
    assert resp.status_code == 409, f"清空小组 * 后系统已无超管：{resp.text}"
    assert resp.json()["code"] == LAST_SUPERUSER


def test_removing_last_superuser_from_group_is_rejected(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    bob, bob_headers, _ = _make_actor(client, admin, [])
    group_id = _group_with_star_for(client, admin, bob["id"])
    _only_superuser_left(client, admin, bob_headers)

    resp = client.put(
        f"{API}/groups/{group_id}/members",
        json={"userIds": []},
        headers=bob_headers,
    )
    assert resp.status_code == 409, f"把唯一超管移出小组后系统已无超管：{resp.text}"
    assert resp.json()["code"] == LAST_SUPERUSER


def test_deleting_last_superusers_group_is_rejected(client: TestClient) -> None:
    admin = admin_headers(client)
    bob, bob_headers, _ = _make_actor(client, admin, [])
    group_id = _group_with_star_for(client, admin, bob["id"])
    _only_superuser_left(client, admin, bob_headers)

    resp = client.delete(f"{API}/groups/{group_id}", headers=bob_headers)
    assert resp.status_code == 409, f"删掉唯一超管所在小组后系统已无超管：{resp.text}"
    assert resp.json()["code"] == LAST_SUPERUSER
