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

import asyncio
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
#: 并发拉取各部门成员的上限（飞书接口限速 50 次/秒，8 路足够且不触限）。
_USER_FETCH_CONCURRENCY = 8

#: app_id -> (tenant_access_token, expires_at)
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
#: app_id -> (expires_at, snapshot)
_DIRECTORY_CACHE: dict[str, tuple[float, FeishuDirectory]] = {}
#: 通讯录拉取单飞锁：弹窗同时请求「部门」「成员」两个接口，缓存为空时只遍历一次。
_DIRECTORY_LOCK: asyncio.Lock | None = None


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
    global _DIRECTORY_LOCK
    _TOKEN_CACHE.clear()
    _DIRECTORY_CACHE.clear()
    _DIRECTORY_LOCK = None


def _directory_lock() -> asyncio.Lock:
    global _DIRECTORY_LOCK
    if _DIRECTORY_LOCK is None:
        _DIRECTORY_LOCK = asyncio.Lock()
    return _DIRECTORY_LOCK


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


def _dept_name(item: dict[str, Any]) -> str:
    """部门名称：优先 name，缺失时退回 i18n_name（字段级权限不全时只有其一）。"""
    name = str(item.get("name") or "").strip()
    if name:
        return name
    i18n = item.get("i18n_name")
    if isinstance(i18n, dict):
        for key in ("zh_cn", "en_us", "ja_jp"):
            value = str(i18n.get(key) or "").strip()
            if value:
                return value
    return ""


async def _fetch_all_departments(
    client: httpx.AsyncClient, token: str
) -> list[dict[str, Any]]:
    """递归拉取根部门下全部子部门（fetch_child=true，分页）。"""
    items: list[dict[str, Any]] = []
    page_token = ""
    while True:
        params: dict[str, Any] = {
            "department_id_type": "open_department_id",
            "page_size": 50,
            "fetch_child": "true",
        }
        if page_token:
            params["page_token"] = page_token
        data = await _get(client, token, "/contact/v3/departments/0/children", params)
        items.extend(data.get("items") or [])
        if len(items) > _MAX_DEPARTMENTS or not data.get("has_more"):
            break
        page_token = str(data.get("page_token") or "")
        if not page_token:
            break
    return items[: _MAX_DEPARTMENTS + 1]


async def _fetch_department_users(
    client: httpx.AsyncClient,
    token: str,
    dept_id: str,
    semaphore: asyncio.Semaphore,
    users: dict[str, dict[str, Any]],
) -> None:
    """拉一个部门的直属成员（分页），结果并进共享的 users 字典。"""
    async with semaphore:
        page_token = ""
        while True:
            params: dict[str, Any] = {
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


async def _fetch_directory(client: httpx.AsyncClient, token: str) -> FeishuDirectory:
    # 部门一次递归拉齐（原来按部门串行拉 children，56 个部门要 2 分钟级）
    departments: dict[str, FeishuDepartment] = {
        "0": FeishuDepartment(department_id="0", name="全员", parent_id=None)
    }
    for item in await _fetch_all_departments(client, token):
        did = str(item.get("open_department_id") or "")
        if not did or did in departments:
            continue
        parent = str(item.get("parent_department_id") or "").strip() or "0"
        departments[did] = FeishuDepartment(
            department_id=did,
            name=_dept_name(item),
            parent_id=parent,
        )
    # 部门成员并发拉取（限流 8 路）；根部门 "0" 也拉（直属根部门的成员）
    users: dict[str, dict[str, Any]] = {}
    semaphore = asyncio.Semaphore(_USER_FETCH_CONCURRENCY)
    await asyncio.gather(
        *(
            _fetch_department_users(client, token, dept_id, semaphore, users)
            for dept_id in departments
        )
    )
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
    cached = _DIRECTORY_CACHE.get(app_id)
    if cached and not force and cached[0] > time.time():
        return cached[1]
    # 单飞：并发的「部门」「成员」请求等同一个拉取，避免重复遍历通讯录
    async with _directory_lock():
        cached = _DIRECTORY_CACHE.get(app_id)
        if cached and not force and cached[0] > time.time():
            return cached[1]
        async with _build_client() as client:
            token = await _tenant_token(client)
            snapshot = await _fetch_directory(client, token)
        _DIRECTORY_CACHE[app_id] = (time.time() + _DIRECTORY_TTL_SEC, snapshot)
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
