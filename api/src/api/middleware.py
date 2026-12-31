"""HTTP 中间件。

`RequestContextMiddleware` 是纯 ASGI 实现（非 BaseHTTPMiddleware），
保证 contextvars 能可靠地向下游传递，并给每个响应打上 `X-Request-Id`。
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Mapping
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.instrumentation import IN_FLIGHT, observe_request, route_template
from core.context import reset_request_context, set_request_id
from core.exceptions import ErrorCode, RateLimited
from core.logging import get_logger
from core.net import client_ip
from core.ratelimit import get_rate_limiter, resolve_budget, retry_after_seconds

logger = get_logger("app.access")

REQUEST_ID_HEADER = "X-Request-Id"

# 路径里带一次性凭证的路由（登录验证码回填页）：未匹配路由时也按模式抹掉。
_LOGIN_CODE_PATH_RE = re.compile(r"(/login/code/)[^/]+")


def _log_path(scope: Mapping[str, Any]) -> str:
    """访问日志里的路径：优先路由模板（参数位是 {name}），未匹配时按已知
    凭证路由模式脱敏，绝不能把 URL 里的 token 原样写进日志（审查 P3-1）。"""
    template = route_template(scope)
    if template != "unmatched":
        return template
    raw = str(scope.get("path", "-"))
    return _LOGIN_CODE_PATH_RE.sub(r"\1{token}", raw)

# 只接受「看起来像 id」的值，其余一律丢掉自己生成。
#
# 这个头是**客户端可控**的，而且会被原样写进这个请求的每一条日志、并回写到响应头：
# - 不限长度：64 KB 的 id 会把日志行的单行上限打爆，这条请求的所有上下文一起丢；
# - 不限字符集：`\t`、控制字符、超长 Unicode 能让一条日志看起来像两条；
# - 可伪造关联：别人把你的 id 塞进自己的请求，两条无关链路就在日志里粘在一起了。
# 不合法就自己生成，**不报错**——这是辅助头，不该让请求失败（R8-03）。
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _resolve_request_id(raw: bytes) -> str:
    try:
        candidate = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return uuid.uuid4().hex[:16]
    return candidate if _REQUEST_ID_RE.fullmatch(candidate) else uuid.uuid4().hex[:16]


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        rid = _resolve_request_id(headers.get(REQUEST_ID_HEADER.lower().encode(), b""))
        # 先复位再写入：只覆盖 request id 不够——`current_user` 只在认证成功时才写，
        # 没带令牌的请求会继承同一个上下文里上一个请求的用户（见 core.context）。
        reset_request_context()
        set_request_id(rid)

        started = time.perf_counter()
        status_code = 500
        IN_FLIGHT.inc()

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                resp_headers = MutableHeaders(scope=message)
                resp_headers[REQUEST_ID_HEADER] = rid
                resp_headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            IN_FLIGHT.dec()
            # 路由模板而不是真实路径：`/tasks/abc123` 每个 id 都会变成一条时间序列
            observe_request(
                method=scope.get("method", "-"),
                route=route_template(scope),
                status=status_code,
                elapsed=elapsed_ms / 1000,
            )
            logger.info(
                "%s %s -> %d (%.1fms)",
                scope.get("method", "-"),
                _log_path(scope),
                status_code,
                elapsed_ms,
            )


# 不算「客户端在刷接口」的路径：探针被限流等于编排系统自己制造故障，
# 指标被限流等于出事时看不到现场，文档与静态资源是浏览器一次加载几十个请求。
DEFAULT_RATE_LIMIT_EXCLUDE = (
    "/health",
    "/metrics",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/static",
    "/favicon.ico",
)


class GlobalRateLimitMiddleware:
    """全局兜底限流：按客户端 IP 计，**默认关闭**（`RATE_LIMIT_GLOBAL_PER_MIN=0`）。

    为什么需要它：路由级 `rate_limit()` 要求每个接口显式挂，漏挂的接口完全裸奔。
    为什么默认关：它按 IP 计，反代/NAT 后面一个出口 IP 代表很多真实用户，额度定小了
    就是「一栋楼一起 429」；而且 `scope["client"]` 在反代后面全是代理的地址，
    除非部署层已经正确透传真实 IP（`X-Forwarded-For` 是客户端可伪造的，
    中间件不能自己信），否则这个维度本身就是错的。所以它是**可选兜底**，
    不是默认防护——默认防护仍然应该挂在具体接口上。
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        limit_per_min: int = 0,
        exclude: tuple[str, ...] = DEFAULT_RATE_LIMIT_EXCLUDE,
    ) -> None:
        self.app = app
        self.limit = limit_per_min
        self.exclude = exclude

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.limit <= 0 or scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        if any(path.startswith(prefix) for prefix in self.exclude):
            await self.app(scope, receive, send)
            return

        # 限流键必须是**真实客户端**，不是直连对端。反代后面
        # `scope["client"]` 永远是反代自己的地址 —— 全站共用一个桶，一个用户
        # 刷爆就把所有人一起限流。`core.net.client_ip` 是全项目唯一的口径
        # （认 `TRUSTED_PROXIES`、按 X-Forwarded-For 从右往左找第一个不可信
        # 段），限流键必须走它，不能在这里另写一份。
        subject = client_ip(Request(scope, receive))
        # 额度走 `resolve_budget`：和路由级限流同一份口径，
        # `RATE_LIMIT_SCALE` 与 `RATE_LIMIT_OVERRIDES` 对全局限流同样生效。
        # 之前绕开了它 —— 于是 `RATE_LIMIT_SCALE=0`（「全关」）关不掉全局限流，
        # `RATE_LIMIT_OVERRIDES` 也调不了它（`global` 还没登记成正式 scope）。
        budget = resolve_budget("global", limit=self.limit, window=60.0)
        if budget.disabled:
            # `RATE_LIMIT_SCALE=0` 是「整体关闸」的唯一入口（见 core.ratelimit）
            await self.app(scope, receive, send)
            return
        decision = await get_rate_limiter().hit(
            subject, scope="global", limit=budget.limit, window=budget.window
        )
        if decision.allowed:
            await self.app(scope, receive, send)
            return

        logger.warning(
            "全局限流命中：ip=%s path=%s used=%d/%d",
            subject,
            _LOGIN_CODE_PATH_RE.sub(r"\1{token}", path),
            decision.used,
            decision.limit,
        )
        await _send_rate_limited(
            send,
            retry_after=retry_after_seconds(decision),
            limit=decision.limit,
        )


async def _send_rate_limited(send: Send, *, retry_after: int, limit: int) -> None:
    """不经过 FastAPI 的异常处理器：中间件在路由之前，那时还没有路由上下文。

    **形状与路由级 429 完全一致**：`details.retryAfter` 是重试倒计时的唯一来源，
    两条路都从封套里读。

    早先这里额外发了一个 `Retry-After` **头**，而路由级那条明确「不设头」
    （见 `api/deps.py`）—— 两处对「头算不算契约」的判断相反，调用方读哪边
    取决于撞上哪条限流。现在统一：**封套是契约，头不留**。
    """
    body = json.dumps(
        {
            "code": int(ErrorCode.RATE_LIMITED),
            "message": f"操作过于频繁，请 {retry_after} 秒后再试",
            "data": None,
            "details": {"scope": "global", "limit": limit, "retryAfter": retry_after},
        },
        ensure_ascii=False,
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": RateLimited.http_status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
