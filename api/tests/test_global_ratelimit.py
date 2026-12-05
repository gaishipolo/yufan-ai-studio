"""全局限流中间件：只在「该拦的时候拦、该放的时候放」上做断言。

这个中间件默认关闭，所以最容易被误用成「开了却没用」或「开了把探针打死」。
两类用例各占一半：额度生效、以及**绝不能限流**的路径。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from api import middleware as middleware_mod
from api.middleware import GlobalRateLimitMiddleware
from core.ratelimit import RateLimiter
from infra.cache.counter import CacheCounter
from infra.cache.memory import MemoryCache


class _StubApp:
    """下游应用：只记录被调用次数。"""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.calls += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


async def _call(
    mw: GlobalRateLimitMiddleware,
    *,
    path: str = "/api/v1/tasks",
    ip: str = "1.2.3.4",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": headers or [],
        "client": (ip, 12345),
    }
    await mw(scope, receive, send)
    return sent


def _status(sent: list[dict[str, Any]]) -> int:
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


def _headers(sent: list[dict[str, Any]]) -> dict[bytes, bytes]:
    return dict(next(m["headers"] for m in sent if m["type"] == "http.response.start"))


def _body(sent: list[dict[str, Any]]) -> dict[str, Any]:
    raw = next(m["body"] for m in sent if m["type"] == "http.response.body")
    return json.loads(raw)


@pytest.fixture()
def limiter(monkeypatch: pytest.MonkeyPatch) -> RateLimiter:
    """把中间件用的限流器换成独立实例，避免与业务接口共用计数键。"""
    instance = RateLimiter(CacheCounter(MemoryCache()), prefix="test")
    monkeypatch.setattr(middleware_mod, "get_rate_limiter", lambda: instance)
    return instance


async def test_disabled_forwards_every_request(limiter: RateLimiter) -> None:
    """额度 0 = 关闭：中间件必须整层透传，而不是「限额为零、全拦」。"""
    app = _StubApp()
    mw = GlobalRateLimitMiddleware(app, limit_per_min=0, exclude=())

    assert [_status(await _call(mw)) for _ in range(5)] == [200] * 5
    assert app.calls == 5


async def test_over_limit_returns_429_with_the_route_level_shape(
    limiter: RateLimiter,
) -> None:
    """全局 429 与路由级 429 必须是**同一个形状**。

    早先全局那条发 `Retry-After` 头、封套里没有 `details`；路由级那条反过来
    （封套里有 `details.retryAfter`、明确不设头）。调用方读哪边取决于撞上哪条
    限流 —— 前端的倒计时读的是封套里的 `details.retryAfter`。

    现在统一：**封套是契约，头不留**。
    """
    app = _StubApp()
    mw = GlobalRateLimitMiddleware(app, limit_per_min=2, exclude=())

    assert _status(await _call(mw)) == 200
    assert _status(await _call(mw)) == 200
    sent = await _call(mw)

    assert _status(sent) == 429
    body = _body(sent)
    assert body["code"] == 42900
    assert body["details"]["retryAfter"] >= 1, "倒计时要从封套里读"
    assert body["details"]["scope"] == "global"
    assert b"retry-after" not in _headers(sent), (
        "两处对「头算不算契约」的判断相反：路由级明确不设头，这里也不能设"
    )
    assert app.calls == 2, "被拦的请求不该打到下游"


async def test_excluded_paths_never_limited(limiter: RateLimiter) -> None:
    """探针被限流 = 编排系统自己制造故障；指标被限流 = 出事时看不到现场。"""
    app = _StubApp()
    mw = GlobalRateLimitMiddleware(
        app, limit_per_min=1, exclude=("/health", "/metrics", "/api/v1/health")
    )

    for _ in range(5):
        assert _status(await _call(mw, path="/health")) == 200
        assert _status(await _call(mw, path="/metrics")) == 200
        assert _status(await _call(mw, path="/api/v1/health/ready")) == 200
    assert app.calls == 15


async def test_each_client_has_own_bucket(limiter: RateLimiter) -> None:
    app = _StubApp()
    mw = GlobalRateLimitMiddleware(app, limit_per_min=1, exclude=())

    assert _status(await _call(mw, ip="10.0.0.1")) == 200
    assert _status(await _call(mw, ip="10.0.0.1")) == 429
    # 另一个 IP 不该被邻居的用量牵连
    assert _status(await _call(mw, ip="10.0.0.2")) == 200


async def test_fails_open_when_counter_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    """限流器自己挂了不能变成全站 429——它是保护措施，不是鉴权。"""

    class _Broken:
        async def incr(self, key: str, delta: int = 1, *, ttl: float | None = None) -> int:
            raise RuntimeError("cache down")

        async def read(self, key: str) -> int:
            raise RuntimeError("cache down")

    monkeypatch.setattr(
        middleware_mod, "get_rate_limiter", lambda: RateLimiter(_Broken(), prefix="test")
    )
    app = _StubApp()
    mw = GlobalRateLimitMiddleware(app, limit_per_min=1, exclude=())

    assert _status(await _call(mw)) == 200
    assert _status(await _call(mw)) == 200


def test_proxied_clients_do_not_share_one_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    """反代后面：限流键必须是**真实客户端**，不能是反代自己。

    原来取 `scope["client"]` —— 那永远是反代的地址，全站共用一个桶：一个
    用户刷爆就把所有人一起限流。`core.net.client_ip` 是全项目唯一的口径
    （认 `TRUSTED_PROXIES`、按 X-Forwarded-For 从右往左找第一个不可信段），
    限流键必须走它。
    """
    import ipaddress

    from core import net as net_mod

    monkeypatch.setattr(
        net_mod,
        "trusted_networks",
        lambda: (ipaddress.ip_network("10.0.0.1/32"),),
    )

    mw = GlobalRateLimitMiddleware(_StubApp(), limit_per_min=2)

    async def scenario() -> list[int]:
        first = await _call(
            mw,
            ip="10.0.0.1",
            headers=[(b"x-forwarded-for", b"203.0.113.7")],
        )
        second = await _call(
            mw,
            ip="10.0.0.1",
            headers=[(b"x-forwarded-for", b"203.0.113.8")],
        )
        return [_status(first), _status(second)]

    statuses = asyncio.run(scenario())
    # 两个不同的真实客户端，各自有桶：额度 2 时都不该被限
    assert statuses == [200, 200], statuses


async def test_scale_zero_disables_the_global_limit(
    limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`RATE_LIMIT_SCALE=0` 是「整体关闸」——全局限流也必须跟着关。

    之前中间件把裸 `limit` 直接交给 `hit()`，绕开了 `resolve_budget`，
    于是 .env 里写「全关」而线上照限 —— 故障期想放宽的人会以为已经放开了。
    """
    from core.config import settings
    from core.ratelimit import reset_rate_limits

    monkeypatch.setattr(settings, "rate_limit_scale", 0.0)
    reset_rate_limits()
    try:
        app = _StubApp()
        mw = GlobalRateLimitMiddleware(app, limit_per_min=1, exclude=())
        assert [_status(await _call(mw)) for _ in range(3)] == [200] * 3
        assert app.calls == 3
    finally:
        reset_rate_limits()


async def test_overrides_can_tune_the_global_limit(
    limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`RATE_LIMIT_OVERRIDES={"global": 2}` 对全局限流同样生效。"""
    from core.config import settings
    from core.ratelimit import reset_rate_limits

    monkeypatch.setattr(settings, "rate_limit_overrides", '{"global": 2}')
    reset_rate_limits()
    try:
        app = _StubApp()
        mw = GlobalRateLimitMiddleware(app, limit_per_min=100, exclude=())
        assert [_status(await _call(mw)) for _ in range(3)] == [200, 200, 429]
    finally:
        reset_rate_limits()


def test_global_scope_is_registered_for_override_reconciliation() -> None:
    """`global` 不是路由声明的 scope，不显式登记就会被对账判成「不存在的 scope」。"""
    from core.ratelimit import declared_scopes

    assert "global" in declared_scopes()
