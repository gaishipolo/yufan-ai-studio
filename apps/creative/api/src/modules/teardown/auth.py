"""拆解模块的混合鉴权（Phase 4）：已配对采集设备密钥或登录用户令牌。

只给第四阶段新增的设备可用接口（分块上传、柚柚兔采集/中转、扩展批次页）
以及需要扩展调用的只读配置使用；不改变原有用户接口的权限边界。
"""

from __future__ import annotations

import hashlib
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select

from api.authn import resolve_principal
from api.deps import BEARER_SCHEME, SessionDep, get_actor, mark_auth_required
from core.context import CurrentUser
from core.exceptions import Forbidden, Unauthorized
from db.base import utcnow
from modules.teardown.capture import fingerprint_for_key, is_valid_device_key
from modules.teardown.models import TeardownCaptureDevice


async def _device_actor(session: SessionDep, token: str) -> CurrentUser:
    fingerprint = fingerprint_for_key(token)
    row = await session.scalar(
        select(TeardownCaptureDevice).where(TeardownCaptureDevice.fingerprint == fingerprint)
    )
    if row is None:
        raise Unauthorized("采集设备未登记，请在扩展里重新连接")
    if row.status == "pending":
        raise Unauthorized("采集设备尚未授权，请在创意库的采集设备里批准")
    if row.status == "revoked":
        raise Unauthorized("采集设备已被撤销，请在扩展里重置设备后重新连接")
    if row.status != "approved":
        raise Unauthorized("采集设备状态异常，请在扩展里重新连接")
    claimed = CurrentUser(id=row.owner_id, name="", roles=(), permissions=frozenset())
    actor = await resolve_principal(claimed, session)
    if actor is None:
        raise Unauthorized("采集设备所属账号已失效")
    row.last_used_at = utcnow()
    await session.commit()
    await session.refresh(row)
    return actor


def teardown_actor(permission: str):
    async def dependency(
        request: Request,
        session: SessionDep,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(BEARER_SCHEME)
        ] = None,
    ) -> CurrentUser:
        token = (credentials.credentials or "").strip() if credentials is not None else ""
        if credentials is not None and is_valid_device_key(token):
            actor = await _device_actor(session, token)
        else:
            actor = await get_actor(request, session, credentials)
        if not actor.has(permission):
            raise Forbidden(f"缺少权限: {permission}")
        return actor

    return mark_auth_required(dependency)


TeardownManageActor = Annotated[CurrentUser, Depends(teardown_actor("teardown:manage"))]
TeardownReadActor = Annotated[CurrentUser, Depends(teardown_actor("teardown:read"))]


def teardown_rate_subject(credentials: HTTPAuthorizationCredentials | None) -> str:
    """混合鉴权接口的限流主体：设备密钥用其 SHA-256 指纹，登录令牌用令牌摘要。

    取不到凭证或凭证为空时返回 ""（`rate_limit_by_subject` 会回落到客户端 IP）。
    不能直接对令牌原文做键：限流计数落缓存，缓存键不该出现可用凭证。
    """
    if credentials is None or (credentials.scheme or "").lower() != "bearer":
        return ""
    token = (credentials.credentials or "").strip()
    if not token:
        return ""
    if is_valid_device_key(token):
        return fingerprint_for_key(token)
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"user:{digest}"
