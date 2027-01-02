"""审稿台接口（V9.2 11）：/api/v1/teardown/review-orders/*

- GET    /review-orders                  队列（only=all/pending/recheck；可按脚本/版本筛选）
- GET    /review-orders/{id}             审稿单详情（版本、三关、检查单、批注、历史轮次）
- POST   /review-orders/{id}/claim                          认领审稿
- PATCH  /review-orders/{id}/gates                          勾选三关 / 6 项检查单
- POST   /review-orders/{id}/comments                       新增段+字段（或案例/框架）批注
- DELETE /review-orders/{id}/comments/{comment_id}          删除批注
- POST   /review-orders/{id}/decision                       通过并冻结版本 / 退回修改
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown import review_order_service
from modules.teardown.review_order_schema import (
    ReviewCommentIn,
    ReviewDecisionIn,
    ReviewOrderDetailOut,
    ReviewOrderGatesUpdateIn,
    ReviewOrderListOut,
)

router = APIRouter(tags=["创意拆解·审稿台"])

ReviewReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
ReviewWriteDep = Annotated[CurrentUser, Depends(require("teardown:review"))]


@router.get("/review-orders", summary="审稿队列（只收卡审已通过版本）")
async def list_review_orders(
    session: SessionDep,
    actor: ReviewReadDep,
    only: Annotated[
        Literal["all", "pending", "recheck"],
        Query(description="全部 / 待审（含审阅中）/ 复审"),
    ] = "all",
    script_id: Annotated[str, Query(alias="scriptId", max_length=32)] = "",
    version_id: Annotated[str, Query(alias="versionId", max_length=32)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[ReviewOrderListOut]:
    return ApiResponse.ok(
        await review_order_service.list_review_orders(
            session,
            only=only,
            script_id=script_id,
            version_id=version_id,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/review-orders/{review_id}", summary="审稿单详情")
async def get_review_order(
    review_id: str,
    session: SessionDep,
    actor: ReviewReadDep,
) -> ApiResponse[ReviewOrderDetailOut]:
    return ApiResponse.ok(await review_order_service.get_review_order(session, review_id))


@router.post(
    "/review-orders/{review_id}/claim",
    summary="认领审稿单（未认领时也可在首次勾选/批注时自动认领）",
    dependencies=[Depends(rate_limit("teardown.review_order.claim", limit=120))],
)
async def claim_review_order(
    review_id: str,
    session: SessionDep,
    actor: ReviewWriteDep,
) -> ApiResponse[ReviewOrderDetailOut]:
    return ApiResponse.ok(
        await review_order_service.claim_review_order(session, actor, review_id)
    )


@router.patch(
    "/review-orders/{review_id}/gates",
    summary="勾选三关 / 6 项检查单",
    dependencies=[Depends(rate_limit("teardown.review_order.gates", limit=300))],
)
async def update_review_order_gates(
    review_id: str,
    payload: ReviewOrderGatesUpdateIn,
    session: SessionDep,
    actor: ReviewWriteDep,
) -> ApiResponse[ReviewOrderDetailOut]:
    return ApiResponse.ok(
        await review_order_service.update_gates(session, actor, review_id, payload)
    )


@router.post(
    "/review-orders/{review_id}/comments",
    status_code=201,
    summary="新增审稿批注（段+字段或案例/框架）",
    dependencies=[Depends(rate_limit("teardown.review_order.comment", limit=120))],
)
async def add_review_comment(
    review_id: str,
    payload: ReviewCommentIn,
    session: SessionDep,
    actor: ReviewWriteDep,
) -> ApiResponse[ReviewOrderDetailOut]:
    return ApiResponse.ok(
        await review_order_service.add_comment(session, actor, review_id, payload)
    )


@router.delete(
    "/review-orders/{review_id}/comments/{comment_id}",
    summary="删除审稿批注（本人或超管，审稿单未结束时）",
    dependencies=[Depends(rate_limit("teardown.review_order.comment_delete", limit=120))],
)
async def delete_review_comment(
    review_id: str,
    comment_id: str,
    session: SessionDep,
    actor: ReviewWriteDep,
) -> ApiResponse[ReviewOrderDetailOut]:
    return ApiResponse.ok(
        await review_order_service.delete_comment(session, actor, review_id, comment_id)
    )


@router.post(
    "/review-orders/{review_id}/decision",
    summary="审稿结论（通过并冻结 / 退回修改）",
    dependencies=[Depends(rate_limit("teardown.review_order.decision", limit=60))],
)
async def decide_review_order(
    review_id: str,
    payload: ReviewDecisionIn,
    session: SessionDep,
    actor: ReviewWriteDep,
) -> ApiResponse[ReviewOrderDetailOut]:
    return ApiResponse.ok(
        await review_order_service.decide_review(session, actor, review_id, payload)
    )
