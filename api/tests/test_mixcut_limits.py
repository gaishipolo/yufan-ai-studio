"""只读的混剪范围限制接口：返回当前运维全局成片上限。

钉住三件事：

- 返回的是**当前生效值**（默认 90），响应只有 `cutMaxDurationSec` 一个字段；
- 每次请求都重新读访问器，不缓存 —— 运维改值后下一次请求就能看到新值；
- 权限用既有的 `mixcut:framework:read` 或 `mixcut:order:create`（any-of），
  不新增权限码。
"""

from __future__ import annotations

import importlib
from dataclasses import replace

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from identity_support import make_user, with_pages

from modules.mixcut import scope_config as sc

#: 必须是真实模块（包 `__init__` 已经把 `modules.mixcut.router` 这个名字覆盖成
#: APIRouter 对象，`from modules.mixcut import router` 拿不到模块本身）。
router_module = importlib.import_module("modules.mixcut.router")

API = "/api/v1/mixcut/limits"


def test_returns_the_current_global_cut_max_duration(client: TestClient) -> None:
    response = client.get(API, headers=admin_headers(client))

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"cutMaxDurationSec": 90}


def test_reads_the_accessor_on_every_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """把访问器依次换成 90 / 60：第二次仍返回 90 就说明路由缓存了。"""
    headers = admin_headers(client)
    values = iter([90, 60])

    def fake_limits() -> sc.ScopeLimits:
        return replace(sc.get_scope_limits(), cut_max_duration_sec=next(values))

    monkeypatch.setattr(router_module, "get_scope_limits", fake_limits)

    first = client.get(API, headers=headers)
    second = client.get(API, headers=headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["data"]["cutMaxDurationSec"] == 90
    assert second.json()["data"]["cutMaxDurationSec"] == 60


def test_either_existing_permission_can_read(client: TestClient) -> None:
    """framework:read 或 order:create 任一即可；两者都没有则 403。"""
    admin = admin_headers(client)
    mark = suffix()
    _, framework_headers, _ = make_user(
        client,
        admin,
        f"limits-framework-{mark}",
        with_pages(["mixcut:framework:read"]),
    )
    _, create_headers, _ = make_user(
        client,
        admin,
        f"limits-create-{mark}",
        with_pages(["mixcut:order:create"]),
    )
    _, stranger_headers, _ = make_user(
        client,
        admin,
        f"limits-stranger-{mark}",
        with_pages(["mixcut:asset:read"]),
    )

    assert client.get(API, headers=framework_headers).status_code == 200
    assert client.get(API, headers=create_headers).status_code == 200
    assert client.get(API, headers=stranger_headers).status_code == 403


def test_does_not_add_a_new_permission_code() -> None:
    """只读接口复用既有权限码；新增 PermissionSpec 会让这条守卫变红。"""
    from modules.mixcut import module

    codes = {spec.code for spec in module.permissions}
    assert codes == {
        "mixcut:asset:read",
        "mixcut:asset:manage",
        "mixcut:asset:classify",
        "mixcut:taxonomy:manage",
        "mixcut:framework:read",
        "mixcut:framework:write",
        "mixcut:framework:manage:any",
        "mixcut:order:create",
        "mixcut:order:read",
        "mixcut:order:read:any",
        "mixcut:order:update",
        "mixcut:review",
    }