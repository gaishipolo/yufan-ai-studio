"""分享链接与一次性入口票据路由（Phase 6.3）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from api.deps import (
    SessionDep,
    rate_limit,
    rate_limit_by_ip,
    rate_limit_by_subject,
    require,
)
from core.context import CurrentUser
from core.net import client_ip
from core.response import ApiResponse
from modules.teardown.auth import teardown_actor, teardown_rate_subject
from modules.teardown.schema import (
    ClassificationIn,
    CreativeItemOut,
    TeardownEntryTicketExchangeIn,
    TeardownEntryTicketExchangeOut,
    TeardownEntryTicketIn,
    TeardownEntryTicketOut,
    TeardownShareClassifyOut,
    TeardownSharedViewOut,
    TeardownShareLinkDetailOut,
    TeardownShareLinkIn,
    TeardownShareLinkOut,
)
from modules.teardown.share import TeardownShareService

router = APIRouter(tags=["创意拆解·分享与入口"])

ShareManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]
ShareReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
TicketExchangeDep = Annotated[CurrentUser, Depends(teardown_actor("teardown:read"))]


@router.post(
    "/share-links",
    status_code=201,
    summary="创建分享链接（指定素材 1–30 条或全部已拆解；只读/可写）",
    dependencies=[Depends(rate_limit("teardown.share.manage", limit=30))],
)
async def create_share_link(
    payload: TeardownShareLinkIn,
    session: SessionDep,
    actor: ShareManageDep,
) -> ApiResponse[TeardownShareLinkOut]:
    return ApiResponse.ok(await TeardownShareService(session).create_link(actor, payload))


@router.get("/share-links", summary="分享链接列表")
async def list_share_links(
    session: SessionDep,
    actor: ShareReadDep,
) -> ApiResponse[list[TeardownShareLinkOut]]:
    return ApiResponse.ok(await TeardownShareService(session).list_links())


@router.get("/share-links/{link_id}", summary="分享链接详情与审计流水")
async def get_share_link(
    link_id: str,
    session: SessionDep,
    actor: ShareReadDep,
) -> ApiResponse[TeardownShareLinkDetailOut]:
    return ApiResponse.ok(await TeardownShareService(session).get_link(link_id))


@router.post(
    "/share-links/{link_id}/revoke",
    summary="撤销分享链接",
    dependencies=[Depends(rate_limit("teardown.share.manage", limit=30))],
)
async def revoke_share_link(
    link_id: str,
    session: SessionDep,
    actor: ShareManageDep,
) -> ApiResponse[TeardownShareLinkOut]:
    return ApiResponse.ok(await TeardownShareService(session).revoke_link(actor, link_id))


@router.post(
    "/entry-tickets",
    status_code=201,
    summary="创建一次性入口票据（60 秒有效）",
    dependencies=[Depends(rate_limit("teardown.ticket", limit=30))],
)
async def create_entry_ticket(
    payload: TeardownEntryTicketIn,
    session: SessionDep,
    actor: ShareManageDep,
) -> ApiResponse[TeardownEntryTicketOut]:
    return ApiResponse.ok(await TeardownShareService(session).create_ticket(actor, payload))


@router.post(
    "/entry-tickets/exchange",
    summary="兑换一次性入口票据（票据放请求体，仅创建账号或其已配对设备，二次使用失败）",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.ticket.exchange", teardown_rate_subject, limit=30
            )
        )
    ],
)
async def exchange_entry_ticket(
    payload: TeardownEntryTicketExchangeIn,
    session: SessionDep,
    actor: TicketExchangeDep,
) -> ApiResponse[TeardownEntryTicketExchangeOut]:
    return ApiResponse.ok(
        await TeardownShareService(session).exchange_ticket(actor, payload.ticket)
    )


@router.get(
    "/shared",
    summary="分享链接公开访问：按查询参数 token 解析范围返回素材列表",
    dependencies=[Depends(rate_limit_by_ip("teardown.share.view", limit=120))],
)
async def shared_view(
    token: Annotated[str, Query(min_length=1, max_length=256)],
    request: Request,
    session: SessionDep,
) -> ApiResponse[TeardownSharedViewOut]:
    return ApiResponse.ok(
        await TeardownShareService(session).shared_view(token, client_ip(request))
    )


@router.get(
    "/shared/items/{item_id}",
    summary="分享链接公开访问：范围内的素材详情（token 走查询参数）",
    dependencies=[Depends(rate_limit_by_ip("teardown.share.view", limit=120))],
)
async def shared_item(
    item_id: str,
    token: Annotated[str, Query(min_length=1, max_length=256)],
    request: Request,
    session: SessionDep,
) -> ApiResponse[CreativeItemOut]:
    return ApiResponse.ok(
        await TeardownShareService(session).shared_item(token, item_id, client_ip(request))
    )


@router.put(
    "/shared/items/{item_id}/classification",
    summary="分享链接公开访问：可写链接范围内修改素材归类（token 走查询参数）",
    dependencies=[Depends(rate_limit_by_ip("teardown.share.write", limit=60))],
)
async def shared_classify(
    item_id: str,
    token: Annotated[str, Query(min_length=1, max_length=256)],
    payload: ClassificationIn,
    request: Request,
    session: SessionDep,
) -> ApiResponse[TeardownShareClassifyOut]:
    return ApiResponse.ok(
        await TeardownShareService(session).shared_classify(
            token, item_id, payload, client_ip(request)
        )
    )
