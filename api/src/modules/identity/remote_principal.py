"""远程主体解析：创意服（局域网）以云端 identity 为唯一账号源时使用。

在这个模式下创意服**不本地验签**（不持有云端 `JWT_SECRET`）：每个带令牌的请求
把原始令牌交给云端 `GET /identity/me` 复核，账号停用 / 改密 / 会话吊销与云端
实时一致。本地库只用来补齐云端没有的创意权限码（`mixcut:*` / `teardown:*`），
其余权限全部以云端为准。

没配 `IDENTITY_REMOTE_BASE_URL` 时不注册本解析器（见 `modules/identity/__init__`）。
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.context import CurrentUser
from core.exceptions import Unavailable
from core.logging import get_logger
from infra.http import get_http

logger = get_logger(__name__)

#: 只从本地库合并这两种前缀的权限码（云端 role_permissions 里没有创意权限）。
CREATIVE_PERMISSION_PREFIXES: tuple[str, ...] = ("mixcut:", "teardown:")


class RemoteIdentityPrincipalResolver:
    """令牌 → 云端 `/identity/me` → `CurrentUser`。

    实现了 `PrincipalResolver` 的可选方法 `resolve_token`；`resolve` 没有原始
    令牌可用，直接失败关闭（请求链路走 `resolve_token_principal` → `resolve_token`）。
    """

    def __init__(self, *, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def resolve(
        self, principal: CurrentUser, session: AsyncSession
    ) -> CurrentUser | None:
        return None

    async def resolve_token(
        self, token: str, session: AsyncSession
    ) -> CurrentUser | None:
        if not token:
            return None
        base = settings.identity_remote_base_url.rstrip("/")
        if not base:
            return None
        client = self._client or get_http()
        try:
            resp = await client.get(
                f"{base}/identity/me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=settings.remote_proxy_timeout_sec,
            )
        except httpx.HTTPError as exc:
            logger.warning("远程身份复核失败（云端不可达）：%s", exc)
            raise Unavailable("账号服务暂不可用，请稍后再试") from exc
        if resp.status_code in (401, 403):
            return None
        if resp.status_code != 200:
            logger.warning("远程身份复核返回非预期状态：%s", resp.status_code)
            raise Unavailable("账号服务暂不可用，请稍后再试")
        body = resp.json()
        data: Any = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            return None
        user_id = str(data.get("id") or "")
        if not user_id:
            return None
        permissions = {str(code) for code in (data.get("permissions") or [])}
        if "*" not in permissions:
            permissions |= await self._creative_permissions(user_id, session)
        roles = tuple(
            str(item.get("code") or "")
            for item in (data.get("roles") or [])
            if isinstance(item, dict) and item.get("code")
        )
        return CurrentUser(
            id=user_id,
            name=str(data.get("displayName") or data.get("username") or ""),
            roles=roles,
            permissions=frozenset(permissions),
        )

    async def _creative_permissions(
        self, user_id: str, session: AsyncSession | None
    ) -> set[str]:
        """从本地库合并创意权限：只取 mixcut:* / teardown:*，其余以云端为准。"""
        if session is None:
            return set()
        try:
            from modules.identity.service import IdentityService

            identity = await IdentityService(session).resolve_identity(user_id)
        except Exception as exc:  # noqa: BLE001 - 本地库异常不能把云端校验结果也拖垮
            logger.warning("合并本地创意权限失败（user=%s）：%s", user_id, exc)
            return set()
        if identity is None:
            return set()
        if "*" in identity.permissions:
            # 本地超管：只把两个创意前缀放行（其余仍以云端为准）
            return {f"{prefix}*" for prefix in CREATIVE_PERMISSION_PREFIXES}
        return {
            code
            for code in identity.permissions
            if code.startswith(CREATIVE_PERMISSION_PREFIXES)
        }
