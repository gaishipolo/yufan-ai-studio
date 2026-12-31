"""站内信依赖：服务装配与服务间令牌校验。"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, Request

from api.deps import SessionDep, mark_auth_required
from core.config import settings
from core.exceptions import Forbidden
from modules.inbox.service import InboxService

INBOX_SERVICE_TOKEN_HEADER = "X-Inbox-Service-Token"


def get_inbox_service(session: SessionDep) -> InboxService:
    return InboxService(session)


InboxServiceDep = Annotated[InboxService, Depends(get_inbox_service)]


def require_inbox_service_token(request: Request) -> None:
    """服务间接口鉴权：校验 `X-Inbox-Service-Token`（未配置一律拒绝，fail-closed）。

    不用 `ActorDep`：调用方是后端事件投递（创意服 / 云端业务模块），没有登录用户令牌。
    """
    expected = settings.inbox_service_token
    supplied = request.headers.get(INBOX_SERVICE_TOKEN_HEADER, "")
    if not expected or not supplied or not hmac.compare_digest(supplied, expected):
        raise Forbidden("服务令牌无效")


mark_auth_required(require_inbox_service_token)

__all__ = [
    "INBOX_SERVICE_TOKEN_HEADER",
    "InboxServiceDep",
    "get_inbox_service",
    "require_inbox_service_token",
]
