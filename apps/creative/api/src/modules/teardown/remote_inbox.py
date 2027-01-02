"""创意服 → 云端 inbox 的远端实现（V9.2 WP3）。

配置 `INBOX_REMOTE_BASE_URL`（云端 API 根，含 /api/v1）时由 teardown 模块 import 期注册：
- `RemoteNotificationSender`：调云端 `POST /inbox/notifications` 投递站内信；
- `RemoteTodoWriter`：调云端 `POST /inbox/service/todos` 开/更新待办、
  `POST /inbox/service/todos/close` 关闭待办；
- `remote_recipients`：调云端 `POST /inbox/service/recipients` 按权限码/姓名取人
  （创意权限只在云端配置，不能读创意服旧库的权限表）。

所有调用带 `X-Inbox-Service-Token`（`INBOX_SERVICE_TOKEN`）；未配置 token 或远端失败
只记日志并返回中性值，绝不把异常抛回业务事务。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from core.config import settings
from core.logging import get_logger
from infra.http import get_http

logger = get_logger(__name__)

SERVICE_TOKEN_HEADER = "X-Inbox-Service-Token"


@dataclass(frozen=True, slots=True)
class RemoteRecipient:
    id: str
    name: str = ""


def _base_url() -> str:
    return settings.inbox_remote_base_url.strip().rstrip("/")


async def _post(
    path: str,
    payload: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any] | None:
    """POST 到云端 inbox 服务接口，返回响应信封里的 data（失败一律 None）。"""
    base = _base_url()
    if not base:
        return None
    token = settings.inbox_service_token.strip()
    if not token:
        logger.warning("远端 inbox 未配置 INBOX_SERVICE_TOKEN，跳过调用 %s", path)
        return None
    http = client or get_http()
    try:
        resp = await http.post(
            f"{base}{path}",
            json=payload,
            headers={SERVICE_TOKEN_HEADER: token},
            timeout=settings.remote_proxy_timeout_sec,
        )
    except httpx.HTTPError as exc:
        logger.warning("远端 inbox 调用失败（%s）：%s", path, exc)
        return None
    if resp.status_code != 200:
        logger.warning("远端 inbox 返回非预期状态（%s）：%s", path, resp.status_code)
        return None
    try:
        body = resp.json()
    except ValueError:
        logger.warning("远端 inbox 响应不是 JSON（%s）", path)
        return None
    data: Any = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) else None


class RemoteNotificationSender:
    """`core.ports.notifications.NotificationSender` 的创意服远端实现。"""

    def __init__(self, *, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def send(
        self,
        *,
        user_ids: Sequence[str],
        title: str,
        body: str = "",
        link_url: str | None = None,
        source: str = "",
        kind: str = "system",
        sender_id: str | None = None,
        sender_name: str = "",
    ) -> int:
        ids = list(dict.fromkeys(uid.strip() for uid in user_ids if uid and uid.strip()))
        if not ids:
            return 0
        data = await _post(
            "/inbox/notifications",
            {
                "recipientIds": ids,
                "title": title,
                "body": body,
                "linkUrl": link_url,
                "source": source,
                "kind": kind,
                "senderId": sender_id,
                "senderName": sender_name,
                "channels": ["inbox"],
            },
            client=self._client,
        )
        if not isinstance(data, dict):
            return 0
        try:
            return int(data.get("delivered") or 0)
        except (TypeError, ValueError):
            return 0


class RemoteTodoWriter:
    """`core.ports.todos.TodoWriter` 的创意服远端实现（只支持业务事件待办）。"""

    def __init__(self, *, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def open_todo(
        self,
        *,
        user_id: str,
        title: str,
        body: str = "",
        link_url: str | None = None,
        source: str = "",
        task_order_id: str | None = None,
        step_id: str | None = None,
        ref_key: str | None = None,
    ) -> str | None:
        key = (ref_key or "").strip()
        if not key:
            logger.warning("远端待办缺少 ref_key，已跳过：%s", title)
            return None
        data = await _post(
            "/inbox/service/todos",
            {
                "userId": user_id,
                "title": title,
                "body": body,
                "linkUrl": link_url,
                "source": source,
                "refKey": key[:80],
            },
            client=self._client,
        )
        if not isinstance(data, dict):
            return None
        todo_id = str(data.get("id") or "")
        return todo_id or None

    async def close_step_todos(self, step_id: str, *, cancelled: bool = False) -> int:
        logger.debug("创意服没有任务单步骤待办，忽略 close_step_todos(%s)", step_id)
        return 0

    async def close_order_todos(
        self, task_order_id: str, *, cancelled: bool = False
    ) -> int:
        logger.debug("创意服没有任务单待办，忽略 close_order_todos(%s)", task_order_id)
        return 0

    async def close_ref_todos(
        self,
        source: str,
        ref_key: str,
        *,
        user_id: str | None = None,
        cancelled: bool = False,
    ) -> int:
        payload: dict[str, Any] = {
            "source": source,
            "refKey": ref_key,
            "cancelled": cancelled,
        }
        if user_id:
            payload["userId"] = user_id
        data = await _post(
            "/inbox/service/todos/close", payload, client=self._client
        )
        if not isinstance(data, dict):
            return 0
        try:
            return int(data.get("closed") or 0)
        except (TypeError, ValueError):
            return 0

    async def close_todo(self, todo_id: str, *, cancelled: bool = False) -> int:
        data = await _post(
            "/inbox/service/todos/close",
            {"todoId": todo_id, "cancelled": cancelled},
            client=self._client,
        )
        if not isinstance(data, dict):
            return 0
        try:
            return int(data.get("closed") or 0)
        except (TypeError, ValueError):
            return 0


async def remote_recipients(
    *,
    permission_codes: Sequence[str] = (),
    names: Sequence[str] = (),
    exclude_user_ids: Sequence[str] = (),
    client: httpx.AsyncClient | None = None,
) -> list[RemoteRecipient] | None:
    """调云端按权限码/名字取人；未配置远端返回 None（调用方回退本地端口）。"""
    if not _base_url():
        return None
    codes = [code.strip() for code in permission_codes if code and code.strip()]
    clean_names = [name.strip() for name in names if name and name.strip()]
    if not codes and not clean_names:
        return []
    data = await _post(
        "/inbox/service/recipients",
        {
            "permissionCodes": codes,
            "names": clean_names,
            "excludeUserIds": [
                uid.strip() for uid in exclude_user_ids if uid and uid.strip()
            ],
        },
        client=client,
    )
    if not isinstance(data, dict):
        return []
    items = data.get("items")
    if not isinstance(items, list):
        return []
    out: list[RemoteRecipient] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("id") or "")
        if not uid:
            continue
        out.append(
            RemoteRecipient(
                id=uid,
                name=str(item.get("name") or item.get("username") or ""),
            )
        )
    return out
