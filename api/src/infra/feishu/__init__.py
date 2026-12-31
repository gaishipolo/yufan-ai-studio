"""飞书自建应用客户端（infra 层）：通讯录目录、发消息、应用内加急。

- 配置复用运维页「飞书通知」组的 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`
  （运行时配置，热生效；环境变量优先级高于数据库，由 `get_resolver` 处理）。
- 放在 infra 层供多个业务模块复用（identity 选人、inbox 加急），不反向 import 业务模块；
  `modules/model_driver/libtv/feishu.py` 的登录通知暂保持独立实现（同读这两个键）。
- `directory_snapshot()` 拉取应用通讯录可见范围内的部门树与成员并做进程内缓存
  （TTL 300 秒），供「搜索 + 部门树」两种选人方式共用。
- 失败一律抛 `FeishuError`（只含 code / msg，不含任何密钥）。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

from core.logging import get_logger
from infra.runtime_settings.resolve import get_resolver

logger = get_logger(__name__)

_BASE = "https://open.feishu.cn/open-apis"
_TIMEOUT_SEC = 15.0
#: 通讯录快照缓存时长（秒）。
_DIRECTORY_TTL_SEC = 300.0
#: 部门树遍历上限（防御异常数据）。
_MAX_DEPARTMENTS = 5000

#: app_id -> (tenant_access_token, expires_at)
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
#: app_id -> (expires_at, snapshot)
_DIRECTORY_CACHE: dict[str, tuple[float, FeishuDirectory]] = {}


class FeishuError(RuntimeError):
    """飞书开放接口调用失败。"""


@dataclass(frozen=True, slots=True)
class FeishuDepartment:
    department_id: str
    name: str
    parent_id: str | None


@dataclass(frozen=True, slots=True)
class FeishuContact:
    open_id: str
    name: str
    email: str | None
    mobile: str | None
    department_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FeishuDirectory:
    departments: tuple[FeishuDepartment, ...]
    users: tuple[FeishuContact, ...]


def _cfg(key: str, default: str = "") -> str:
    return get_resolver().effective(key, default)[0].strip()


def configured() -> bool:
    return bool(_cfg("FEISHU_APP_ID") and _cfg("FEISHU_APP_SECRET"))


def _build_client() -> httpx.AsyncClient:
    """建一个带超时的 client（测试 monkeypatch 它换 MockTransport）。"""
    return httpx.AsyncClient(timeout=_TIMEOUT_SEC)


def reset_cache() -> None:
    """仅测试使用：清掉 token 缓存与通讯录快照。"""
    _TOKEN_CACHE.clear()
    _DIRECTORY_CACHE.clear()


async def _tenant_token(client: httpx.AsyncClient) -> str:
    app_id = _cfg("FEISHU_APP_ID")
    secret = _cfg("FEISHU_APP_SECRET")
    if not app_id or not secret:
        raise FeishuError("飞书未配置：请在运维页「飞书通知」填写 App ID 与 App Secret")
    cached = _TOKEN_CACHE.get(app_id)
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    resp = await client.post(
        f"{_BASE}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": secret},
    )
    data = resp.json()
    token = data.get("tenant_access_token")
    if data.get("code") != 0 or not token:
        raise FeishuError(f"飞书获取 tenant_access_token 失败（code={data.get('code')}）")
    expire = float(data.get("expire") or 7200)
    _TOKEN_CACHE[app_id] = (str(token), time.time() + expire)
    return str(token)


async def _get(
    client: httpx.AsyncClient, token: str, path: str, params: dict[str, Any]
) -> dict[str, Any]:
    resp = await client.get(
        f"{_BASE}{path}",
        params=params,
        headers={"Authorization": f"Bearer {token}"},
    )
    data = resp.json()
    if data.get("code") != 0:
        raise FeishuError(
            f"飞书接口失败（{path}，code={data.get('code')}，msg={data.get('msg')}）"
        )
    result: dict[str, Any] = data.get("data") or {}
    return result


async def _fetch_directory(client: httpx.AsyncClient, token: str) -> FeishuDirectory:
    departments: dict[str, FeishuDepartment] = {
        "0": FeishuDepartment(department_id="0", name="全员", parent_id=None)
    }
    users: dict[str, dict[str, Any]] = {}
    queue: list[str] = ["0"]
    while queue and len(departments) <= _MAX_DEPARTMENTS:
        dept_id = queue.pop(0)
        # 子部门（分页）
        page_token = ""
        while True:
            params: dict[str, Any] = {
                "department_id_type": "open_department_id",
                "page_size": 50,
            }
            if page_token:
                params["page_token"] = page_token
            data = await _get(
                client, token, f"/contact/v3/departments/{dept_id}/children", params
            )
            for item in data.get("items") or []:
                did = str(item.get("open_department_id") or "")
                if not did or did in departments:
                    continue
                departments[did] = FeishuDepartment(
                    department_id=did,
                    name=str(item.get("name") or ""),
                    parent_id=dept_id,
                )
                queue.append(did)
            if not data.get("has_more"):
                break
            page_token = str(data.get("page_token") or "")
            if not page_token:
                break
        # 部门直属成员（分页）
        page_token = ""
        while True:
            params = {
                "department_id": dept_id,
                "department_id_type": "open_department_id",
                "user_id_type": "open_id",
                "page_size": 50,
            }
            if page_token:
                params["page_token"] = page_token
            data = await _get(client, token, "/contact/v3/users/find_by_department", params)
            for item in data.get("items") or []:
                open_id = str(item.get("open_id") or "")
                if not open_id:
                    continue
                entry = users.get(open_id)
                if entry is None:
                    entry = {
                        "open_id": open_id,
                        "name": str(item.get("name") or ""),
                        "email": item.get("email") or None,
                        "mobile": item.get("mobile") or None,
                        "department_ids": [],
                    }
                    users[open_id] = entry
                if dept_id not in entry["department_ids"]:
                    entry["department_ids"].append(dept_id)
            if not data.get("has_more"):
                break
            page_token = str(data.get("page_token") or "")
            if not page_token:
                break
    contacts = tuple(
        FeishuContact(
            open_id=str(item["open_id"]),
            name=str(item["name"]),
            email=item["email"],
            mobile=item["mobile"],
            department_ids=tuple(item["department_ids"]),
        )
        for item in users.values()
    )
    return FeishuDirectory(departments=tuple(departments.values()), users=contacts)


async def directory_snapshot(*, force: bool = False) -> FeishuDirectory:
    """应用通讯录可见范围内的部门 + 成员快照（进程内缓存 TTL 300 秒）。"""
    app_id = _cfg("FEISHU_APP_ID")
    if not app_id or not _cfg("FEISHU_APP_SECRET"):
        raise FeishuError("飞书未配置：请在运维页「飞书通知」填写 App ID 与 App Secret")
    now = time.time()
    cached = _DIRECTORY_CACHE.get(app_id)
    if cached and not force and cached[0] > now:
        return cached[1]
    async with _build_client() as client:
        token = await _tenant_token(client)
        snapshot = await _fetch_directory(client, token)
    _DIRECTORY_CACHE[app_id] = (now + _DIRECTORY_TTL_SEC, snapshot)
    return snapshot


async def send_text(*, receive_id: str, text: str, receive_id_type: str = "open_id") -> str:
    """给个人（open_id）发文本消息，返回 message_id（加急要用）。"""
    async with _build_client() as client:
        token = await _tenant_token(client)
        resp = await client.post(
            f"{_BASE}/im/v1/messages",
            params={"receive_id_type": receive_id_type},
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": receive_id,
                "msg_type": "text",
                "content": json.dumps({"text": text}, ensure_ascii=False),
            },
        )
        data = resp.json()
        if data.get("code") != 0:
            raise FeishuError(
                f"飞书发送消息失败（code={data.get('code')}，msg={data.get('msg')}）"
            )
        message_id = str((data.get("data") or {}).get("message_id") or "")
        if not message_id:
            raise FeishuError("飞书发送消息未返回 message_id")
        return message_id


async def urgent_app(*, message_id: str, user_id: str, user_id_type: str = "open_id") -> None:
    """应用内加急（PATCH /im/v1/messages/{message_id}/urgent_app）。"""
    async with _build_client() as client:
        token = await _tenant_token(client)
        resp = await client.patch(
            f"{_BASE}/im/v1/messages/{message_id}/urgent_app",
            params={"user_id_type": user_id_type},
            headers={"Authorization": f"Bearer {token}"},
            json={"user_id_list": [user_id]},
        )
        data = resp.json()
        if data.get("code") != 0:
            raise FeishuError(
                f"飞书应用内加急失败（code={data.get('code')}，msg={data.get('msg')}）"
            )
