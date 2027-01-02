"""站内信路由：收件箱、未读数、标记已读与服务间通知投递。

- 收件箱类接口只读 / 改「当前登录用户自己的」记录（按 actor.id 过滤），
  要登录 + `inbox:read`；不提供看别人收件箱的入口。
- `POST /inbox/notifications` 是服务间接口：用 `X-Inbox-Service-Token` 校验，
  不走用户登录态；云端业务模块走 `core.ports.notifications` 的 `notify_users()`。
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import PageDep, rate_limit, require
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.response import ApiResponse, Page
from modules.inbox.dependencies import InboxServiceDep, require_inbox_service_token
from modules.inbox.schema import (
    InboxMessageOut,
    InboxNotificationIn,
    InboxNotificationOut,
    InboxReadAllOut,
    InboxRecipientOut,
    InboxRecipientRoleOut,
    InboxSendIn,
    InboxServiceRecipientsIn,
    InboxServiceRecipientsOut,
    InboxServiceTodoCloseIn,
    InboxServiceTodoCloseOut,
    InboxServiceTodoIn,
    InboxServiceTodoOut,
    InboxSummaryOut,
    InboxTodoOut,
    InboxUnreadCountOut,
)

router = APIRouter(prefix="/inbox", tags=["消息中心"])

InboxReaderDep = Annotated[CurrentUser, Depends(require("inbox:read"))]
InboxSenderDep = Annotated[CurrentUser, Depends(require("inbox:send"))]


@router.get("/messages", summary="我的收件箱（分页）")
async def list_messages(
    actor: InboxReaderDep,
    page: PageDep,
    service: InboxServiceDep,
    unread_only: Annotated[bool, Query(alias="unreadOnly", description="只看未读")] = False,
) -> ApiResponse[Page[InboxMessageOut]]:
    return ApiResponse.ok(await service.list_for(actor.id, page, unread_only=unread_only))


@router.post(
    "/messages",
    summary="发布消息通知（需 inbox:send）",
    dependencies=[Depends(rate_limit("inbox.send", limit=30))],
)
async def send_message(
    payload: InboxSendIn,
    actor: InboxSenderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxNotificationOut]:
    return ApiResponse.ok(await service.send_message(payload, actor))


@router.get("/recipients", summary="可选接收人（启用用户，分页，需 inbox:send）")
async def list_recipients(
    actor: InboxSenderDep,
    page: PageDep,
    service: InboxServiceDep,
    keyword: Annotated[str, Query(max_length=64, description="按姓名或账号搜索")] = "",
    role_id: Annotated[
        str | None, Query(alias="roleId", description="按角色筛选")
    ] = None,
) -> ApiResponse[Page[InboxRecipientOut]]:
    return ApiResponse.ok(
        await service.list_recipients(page, keyword=keyword, role_id=role_id)
    )


@router.get("/recipient-roles", summary="接收人角色筛选项（需 inbox:send）")
async def list_recipient_roles(
    actor: InboxSenderDep,
    service: InboxServiceDep,
) -> ApiResponse[list[InboxRecipientRoleOut]]:
    return ApiResponse.ok(await service.list_recipient_roles())


@router.get("/unread-count", summary="未读总数（未读消息 + 待处理待办）")
async def unread_count(
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxUnreadCountOut]:
    messages = await service.unread_message_count(actor.id)
    todos = await service.pending_todo_count(actor.id)
    return ApiResponse.ok(
        InboxUnreadCountOut(count=messages + todos, messages=messages, todos=todos)
    )


@router.get("/summary", summary="铃铛汇总：未读总数 + 最近 3 条未读")
async def inbox_summary(
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxSummaryOut]:
    messages = await service.unread_message_count(actor.id)
    todos = await service.pending_todo_count(actor.id)
    recent = await service.recent_unread(actor.id, limit=3)
    return ApiResponse.ok(
        InboxSummaryOut(
            count=messages + todos,
            unread_messages=messages,
            pending_todos=todos,
            recent=recent,
        )
    )


@router.get("/todos", summary="我的待办（分页，可按状态筛选）")
async def list_todos(
    actor: InboxReaderDep,
    page: PageDep,
    service: InboxServiceDep,
    status: Annotated[
        Literal["pending", "done"] | None,
        Query(description="pending=待处理 / done=已完成；不传=全部（不含已取消）"),
    ] = None,
) -> ApiResponse[Page[InboxTodoOut]]:
    return ApiResponse.ok(await service.list_todos(actor.id, page, status=status))


@router.post(
    "/todos/{todo_id}/complete",
    summary="完成待办",
    dependencies=[Depends(rate_limit("inbox.todo-complete", limit=60))],
)
async def complete_todo(
    todo_id: str,
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxTodoOut]:
    return ApiResponse.ok(await service.set_todo_status(actor.id, todo_id, done=True))


@router.post(
    "/todos/{todo_id}/reopen",
    summary="重新打开待办",
    dependencies=[Depends(rate_limit("inbox.todo-reopen", limit=60))],
)
async def reopen_todo(
    todo_id: str,
    actor: InboxReaderDep,
    service: InboxServiceDep,
) -> ApiResponse[InboxTodoOut]:
    return ApiResponse.ok(await service.set_todo_status(actor.id, todo_id, done=False))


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


@router.post(
    "/service/todos",
    summary="服务间开/更新待办（X-Inbox-Service-Token 校验，按 source+refKey+userId 幂等）",
    dependencies=[Depends(require_inbox_service_token)],
)
async def service_open_todo(
    payload: InboxServiceTodoIn,
    service: InboxServiceDep,
) -> ApiResponse[InboxServiceTodoOut]:
    todo_id = await service.open_todo(
        user_id=payload.user_id,
        title=payload.title,
        body=payload.body,
        link_url=payload.link_url,
        source=payload.source,
        ref_key=payload.ref_key,
    )
    return ApiResponse.ok(InboxServiceTodoOut(id=todo_id))


@router.post(
    "/service/todos/close",
    summary="服务间关闭待办（X-Inbox-Service-Token 校验；按 todoId 或 source+refKey）",
    dependencies=[Depends(require_inbox_service_token)],
)
async def service_close_todos(
    payload: InboxServiceTodoCloseIn,
    service: InboxServiceDep,
) -> ApiResponse[InboxServiceTodoCloseOut]:
    todo_id = (payload.todo_id or "").strip()
    if todo_id:
        closed = await service.close_todo(todo_id, cancelled=payload.cancelled)
    elif payload.source.strip() and payload.ref_key.strip():
        closed = await service.close_ref_todos(
            payload.source,
            payload.ref_key,
            user_id=payload.user_id,
            cancelled=payload.cancelled,
        )
    else:
        raise BadRequest("需提供 todoId 或 source + refKey")
    return ApiResponse.ok(InboxServiceTodoCloseOut(closed=closed))


@router.post(
    "/service/recipients",
    summary="服务间取人（X-Inbox-Service-Token 校验；按权限码或姓名精确匹配启用用户）",
    dependencies=[Depends(require_inbox_service_token)],
)
async def service_recipients(
    payload: InboxServiceRecipientsIn,
    service: InboxServiceDep,
) -> ApiResponse[InboxServiceRecipientsOut]:
    items = await service.service_recipients(
        permission_codes=payload.permission_codes,
        names=payload.names,
        exclude_user_ids=payload.exclude_user_ids,
    )
    return ApiResponse.ok(InboxServiceRecipientsOut(items=items))
