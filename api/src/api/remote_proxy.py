"""远端代理中间件：把指定前缀的请求转发到另一部署（云端）的同一接口。

创意服（局域网）以云端为唯一账号源与消息主库时，不需要在本地复制数据：

- `IDENTITY_REMOTE_BASE_URL` → `/api/v1/identity/*` 整段转发云端；
- `INBOX_REMOTE_BASE_URL` → `/api/v1/inbox/*` 整段转发云端。

纯 ASGI 实现（与 RequestContextMiddleware 同款）。注册在 UnhandledError 之后
（= 更外层）：代理响应照样经过 RequestContext（`X-Request-Id` / 访问日志）、
全局限流与 CORS。上游不可达 / 超时 / 任何代理异常 → 502 统一信封
`{code, message, data}`，不回退到本地路由——远程模式下本地没有这份数据，
回退只会看到空表或旧数据。
"""

from __future__ import annotations

import json
from collections.abc import Mapping

import httpx
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.exceptions import ErrorCode
from core.logging import get_logger
from infra.http import get_http

logger = get_logger("app.remote_proxy")

#: 透传给云端的请求头（小写名）。Cookie、Host、Content-Length 等不转发。
_FORWARD_REQUEST_HEADERS = frozenset(
    {
        "authorization",
        "content-type",
        "accept",
        "accept-language",
        "user-agent",
        "x-request-id",
        "x-inbox-service-token",
    }
)
#: 回传给浏览器的响应头（小写名）。`X-Request-Id` 由本进程的 RequestContext 重写。
_FORWARD_RESPONSE_HEADERS = frozenset({"content-type"})


class RemoteProxyMiddleware:
    """按路径前缀把请求转发到远端（云端）的 ASGI 中间件。"""

    def __init__(
        self,
        app: ASGIApp,
        *,
        mounts: Mapping[str, str],
        timeout_sec: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.app = app
        self.mounts = {
            prefix.rstrip("/"): target.rstrip("/") for prefix, target in mounts.items()
        }
        self.timeout_sec = timeout_sec
        self._client = client

    def _match(self, path: str) -> tuple[str, str] | None:
        for prefix, target in self.mounts.items():
            if path == prefix or path.startswith(prefix + "/"):
                return prefix, target
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        matched = self._match(path)
        if matched is None:
            await self.app(scope, receive, send)
            return
        prefix, target = matched
        url = target + path[len(prefix) :]
        query = bytes(scope.get("query_string") or b"").decode("latin-1")
        if query:
            url = f"{url}?{query}"
        headers: dict[str, str] = {}
        for raw_name, raw_value in scope.get("headers") or []:
            name = raw_name.decode("latin-1")
            if name.lower() in _FORWARD_REQUEST_HEADERS:
                headers[name] = raw_value.decode("latin-1")
        client_addr = scope.get("client")
        if client_addr:
            headers["X-Forwarded-For"] = str(client_addr[0])
        body = await _read_body(receive)
        client = self._client or get_http()
        try:
            upstream = await client.request(
                str(scope.get("method") or "GET"),
                url,
                headers=headers,
                content=body,
                timeout=self.timeout_sec,
                follow_redirects=False,
            )
        except Exception as exc:  # noqa: BLE001 - 任何代理失败都收敛成 502 信封
            logger.warning(
                "远端代理请求失败：%s %s -> %s（%s）",
                scope.get("method"),
                path,
                url,
                exc,
            )
            await _send_json(
                send,
                502,
                {
                    "code": ErrorCode.UPSTREAM_ERROR,
                    "message": "云端服务暂不可用，请稍后再试",
                    "data": None,
                },
            )
            return
        resp_headers = [
            (raw_name, raw_value)
            for raw_name, raw_value in upstream.headers.raw
            if raw_name.decode("latin-1").lower() in _FORWARD_RESPONSE_HEADERS
        ]
        resp_headers.append(
            (b"content-length", str(len(upstream.content)).encode("ascii"))
        )
        await send(
            {
                "type": "http.response.start",
                "status": upstream.status_code,
                "headers": resp_headers,
            }
        )
        await send({"type": "http.response.body", "body": upstream.content})


async def _read_body(receive: Receive) -> bytes:
    chunks: list[bytes] = []
    while True:
        message: Message = await receive()
        if message["type"] == "http.request":
            chunks.append(message.get("body") or b"")
            if not message.get("more_body", False):
                break
        elif message["type"] == "http.disconnect":
            break
    return b"".join(chunks)


async def _send_json(send: Send, status: int, payload: dict[str, object]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
