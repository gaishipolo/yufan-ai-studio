"""远端通道：RemoteProxyMiddleware 与远程身份解析器（创意服接云端）。

覆盖：
- 代理中间件：路径/查询串/方法/请求头/请求体透传、响应透传、非挂载路径走本地、
  上游失败 → 502 统一信封、前缀按边界匹配（不会误吞 `/identity2`）；
- `RemoteIdentityPrincipalResolver`：`/identity/me` 载荷 → CurrentUser、
  401 → None、5xx/网络错误 → Unavailable、本地创意权限合并（只并 mixcut/teardown）；
- `api.authn.resolve_token_principal` 在无解析器时走本地验签（与改造前一致）。
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.remote_proxy import RemoteProxyMiddleware
from core.context import CurrentUser
from core.exceptions import Unavailable


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _proxy_app(client: httpx.AsyncClient) -> TestClient:
    app = FastAPI()

    @app.get("/api/v1/other/ping")
    async def local_only() -> dict[str, bool]:
        return {"local": True}

    app.add_middleware(
        RemoteProxyMiddleware,
        mounts={
            "/api/v1/identity": "http://cloud.example/api/v1/identity",
            "/api/v1/inbox": "http://cloud.example/api/v1/inbox",
        },
        timeout_sec=5.0,
        client=client,
    )
    return TestClient(app)


def test_remote_proxy_forwards_request_and_response() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["service"] = request.headers.get("x-inbox-service-token")
        seen["xff"] = request.headers.get("x-forwarded-for")
        seen["body"] = request.content.decode("utf-8")
        return httpx.Response(
            200,
            json={"code": 0, "message": "OK", "data": {"from": "cloud"}},
            headers={"content-type": "application/json", "x-should-not-forward": "1"},
        )

    with _proxy_app(_mock_client(handler)) as client:
        resp = client.post(
            "/api/v1/inbox/notifications?x=1",
            json={"title": "t"},
            headers={
                "Authorization": "Bearer user-token",
                "X-Inbox-Service-Token": "svc-token",
            },
        )

    assert resp.status_code == 200
    assert resp.json()["data"] == {"from": "cloud"}
    assert seen["method"] == "POST"
    assert seen["url"] == "http://cloud.example/api/v1/inbox/notifications?x=1"
    assert seen["auth"] == "Bearer user-token"
    assert seen["service"] == "svc-token"
    assert seen["xff"]  # 客户端地址透传为 X-Forwarded-For
    assert "title" in str(seen["body"])
    # 只回传白名单响应头：上游的自定义头不透传
    assert resp.headers.get("x-should-not-forward") is None


def test_remote_proxy_leaves_other_paths_local() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - 不应被调用
        raise AssertionError("不应代理到上游")

    with _proxy_app(_mock_client(handler)) as client:
        resp = client.get("/api/v1/other/ping")

    assert resp.status_code == 200
    assert resp.json() == {"local": True}


def test_remote_proxy_prefix_requires_path_boundary() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("前缀必须按路径边界匹配")

    app = FastAPI()

    @app.get("/api/v1/identity2/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(
        RemoteProxyMiddleware,
        mounts={"/api/v1/identity": "http://cloud.example/api/v1/identity"},
        client=_mock_client(handler),
    )
    with TestClient(app) as client:
        resp = client.get("/api/v1/identity2/ping")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_remote_proxy_returns_502_envelope_when_upstream_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with _proxy_app(_mock_client(handler)) as client:
        resp = client.get("/api/v1/inbox/unread-count")

    assert resp.status_code == 502
    body = resp.json()
    assert body["code"] == 50200
    assert body["data"] is None
    assert "云端" in body["message"]


# --------------------------------------------------------------------------- #
# 远程身份解析器
# --------------------------------------------------------------------------- #
def _me_handler(payload: dict | None, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "http://cloud.example/api/v1/identity/me"
        assert request.headers.get("authorization") == "Bearer raw-token"
        return httpx.Response(status, json={"code": 0, "message": "OK", "data": payload})

    return handler


def test_remote_principal_maps_me_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import settings
    from modules.identity.remote_principal import RemoteIdentityPrincipalResolver

    monkeypatch.setattr(settings, "identity_remote_base_url", "http://cloud.example/api/v1/")
    payload = {
        "id": "u_001",
        "username": "admin",
        "displayName": "老大",
        "roles": [{"id": "r1", "code": "admin", "name": "超级管理员"}],
        "permissions": ["task:read", "inbox:read"],
    }
    resolver = RemoteIdentityPrincipalResolver(client=_mock_client(_me_handler(payload)))
    user = asyncio.run(resolver.resolve_token("raw-token", None))  # type: ignore[arg-type]

    assert user is not None
    assert user.id == "u_001"
    assert user.name == "老大"
    assert user.roles == ("admin",)
    assert user.permissions == frozenset({"task:read", "inbox:read"})


def test_remote_principal_returns_none_on_401(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import settings
    from modules.identity.remote_principal import RemoteIdentityPrincipalResolver

    monkeypatch.setattr(settings, "identity_remote_base_url", "http://cloud.example/api/v1")
    resolver = RemoteIdentityPrincipalResolver(
        client=_mock_client(_me_handler(None, status=401))
    )
    user = asyncio.run(resolver.resolve_token("raw-token", None))  # type: ignore[arg-type]
    assert user is None


def test_remote_principal_raises_unavailable_on_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import settings
    from modules.identity.remote_principal import RemoteIdentityPrincipalResolver

    monkeypatch.setattr(settings, "identity_remote_base_url", "http://cloud.example/api/v1")
    resolver = RemoteIdentityPrincipalResolver(
        client=_mock_client(_me_handler(None, status=503))
    )
    with pytest.raises(Unavailable):
        asyncio.run(resolver.resolve_token("raw-token", None))  # type: ignore[arg-type]


def test_remote_principal_raises_unavailable_on_network_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.config import settings
    from modules.identity.remote_principal import RemoteIdentityPrincipalResolver

    monkeypatch.setattr(settings, "identity_remote_base_url", "http://cloud.example/api/v1")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout", request=request)

    resolver = RemoteIdentityPrincipalResolver(client=_mock_client(handler))
    with pytest.raises(Unavailable):
        asyncio.run(resolver.resolve_token("raw-token", None))  # type: ignore[arg-type]


def test_remote_principal_merges_only_creative_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from core.config import settings
    from modules.identity.remote_principal import RemoteIdentityPrincipalResolver
    from modules.identity.service import IdentityService

    monkeypatch.setattr(settings, "identity_remote_base_url", "http://cloud.example/api/v1")
    payload = {
        "id": "u_002",
        "username": "editor",
        "displayName": "编辑",
        "roles": [],
        "permissions": ["task:read"],
    }

    async def fake_resolve(self, user_id: str, **kwargs: object) -> object:
        assert user_id == "u_002"
        return SimpleNamespace(
            permissions=frozenset({"task:read", "mixcut:order:read", "teardown:read"})
        )

    monkeypatch.setattr(IdentityService, "resolve_identity", fake_resolve)
    resolver = RemoteIdentityPrincipalResolver(client=_mock_client(_me_handler(payload)))
    user = asyncio.run(resolver.resolve_token("raw-token", object()))  # type: ignore[arg-type]

    assert user is not None
    # 云端权限 + 本地创意权限；本地 task:read 不合并（不在创意前缀里）
    assert user.permissions == frozenset({"task:read", "mixcut:order:read", "teardown:read"})
    assert "*" not in user.permissions


def test_remote_principal_star_skips_local_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import settings
    from modules.identity.remote_principal import RemoteIdentityPrincipalResolver

    monkeypatch.setattr(settings, "identity_remote_base_url", "http://cloud.example/api/v1")
    payload = {
        "id": "u_001",
        "username": "admin",
        "displayName": "老大",
        "roles": [],
        "permissions": ["*"],
    }

    class _BoomSession:
        async def execute(self, *args: object, **kwargs: object) -> None:  # pragma: no cover
            raise AssertionError("超管不应再查本地权限")

    resolver = RemoteIdentityPrincipalResolver(client=_mock_client(_me_handler(payload)))
    user = asyncio.run(resolver.resolve_token("raw-token", _BoomSession()))  # type: ignore[arg-type]
    assert user is not None
    assert user.permissions == frozenset({"*"})


def test_resolve_token_principal_without_resolver_falls_back_to_jwt() -> None:
    from api.authn import reset_principal_resolver, resolve_token_principal
    from core.security import create_access_token

    reset_principal_resolver()
    try:
        token = create_access_token("u_001", name="老大", roles=["admin"], permissions=["*"])
        user = asyncio.run(resolve_token_principal(token, None))  # type: ignore[arg-type]
        assert isinstance(user, CurrentUser)
        assert user.id == "u_001"
        assert user.name == "老大"
    finally:
        from api.authn import register_principal_resolver
        from modules.identity.principal import IdentityPrincipalResolver

        register_principal_resolver(IdentityPrincipalResolver())
