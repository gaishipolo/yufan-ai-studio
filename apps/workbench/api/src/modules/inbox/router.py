"""站内信路由：收件箱、未读数、标记已读与服务间通知投递。

- 收件箱类接口只读 / 改「当前登录用户自己的」记录（按 actor.id 过滤），
  要登录 + `inbox:read`；不提供看别人收件箱的入口。
- `POST /inbox/notifications` 是服务间接口：用 `X-Inbox-Service-Token` 校验，
  不走用户登录态；云端业务模块走 `core.ports.notifications` 的 `notify_users()`。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import PageDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse, Page
from modules.inbox.dependencies import InboxServiceDep, require_inbox_service_token
from modules.inbox.schema import (
    InboxMessageOut,
    InboxNotificationIn,
    InboxNotificationOut,
    InboxReadAllOut,
    InboxUnreadCountOut,
)

router = APIRouter(prefix="/inbox", tags=["消息中心"])

InboxReaderDep = Annotated[CurrentUser, Depends(require("inbox:read"))]


@router.get("/messages", summary="我的收件箱（分页）")
async def list_messages(
    actor: InboxReaderDep,
    page: PageDep,
    service: InboxServiceDep,
    unread_only: Annotated[bool, Query(alias="unreadOnly", description="只看未读")] = False,
) -> ApiResponse[Page[InboxMessageOut]]:
    return ApiResponse.ok(await service.list_for(actor.id, page, unread_only=unread_only))


@router.get("/unread-count", summary="未读消息数")
async def unread_count(
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxUnreadCountOut]:
    return ApiResponse.ok(InboxUnreadCountOut(count=await service.unread_count(actor.id)))


@router.post(
    "/messages/{message_id}/read",
    summary="标记一条消息已读（幂等）",
    dependencies=[Depends(rate_limit("inbox.mark-read", limit=60))],
)
async def mark_message_read(
    message_id: str,
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxMessageOut]:
    return ApiResponse.ok(await service.mark_read(actor.id, message_id))


@router.post(
    "/messages/read-all",
    summary="全部标记已读",
    dependencies=[Depends(rate_limit("inbox.read-all", limit=30))],
)
async def mark_all_messages_read(
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxReadAllOut]:
    return ApiResponse.ok(await service.mark_all_read(actor.id))


@router.post(
    "/notifications",
    summary="投递站内通知（服务间，X-Inbox-Service-Token 校验）",
    dependencies=[Depends(require_inbox_service_token)],
)
async def deliver_notifications(
    payload: InboxNotificationIn,
    service: InboxServiceDep,
) -> ApiResponse[InboxNotificationOut]:
    return ApiResponse.ok(
        await service.deliver(
            recipient_ids=payload.recipient_ids,
            title=payload.title,
            body=payload.body,
            link_url=payload.link_url,
            source=payload.source,
            kind=payload.kind,
            sender_id=payload.sender_id,
            sender_name=payload.sender_name,
            channels=payload.channels,
        )
    )
