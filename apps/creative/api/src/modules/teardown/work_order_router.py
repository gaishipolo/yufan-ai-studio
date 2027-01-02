"""制作单接口（V9.2 05）：/api/v1/teardown/work-orders/*

- GET    /work-orders/eligible-versions        可下单版本（当前最新、Q+P 双通过、无有效 W）
- GET    /work-orders                          制作单列表（状态筛选 + 分页 + 状态计数）
- POST   /work-orders                          从双通过的最新版本建单（锁版本 + 复制段位清单）
- GET    /work-orders/{id}                     制作单详情（锁定版本信息 + 段位派发 + 进度）
- PATCH  /work-orders/{id}                     修改整单状态 / 交期 / 备注
- PATCH  /work-orders/{id}/segments            批量修改段位派发（做法/执行人/交期/状态/素材/备注）
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown import work_order_service
from modules.teardown.work_order_schema import (
    WorkOrderCreateIn,
    WorkOrderEligibleVersionOut,
    WorkOrderListOut,
    WorkOrderOut,
    WorkOrderSegmentsUpdateIn,
    WorkOrderUpdateIn,
)

router = APIRouter(tags=["创意拆解·制作单"])

WorkOrderReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
WorkOrderWriteDep = Annotated[CurrentUser, Depends(require("teardown:produce"))]


@router.get("/work-orders/eligible-versions", summary="可下单版本（Q+P 双通过且未建有效制作单）")
async def list_eligible_versions(
    session: SessionDep,
    actor: WorkOrderReadDep,
) -> ApiResponse[list[WorkOrderEligibleVersionOut]]:
    return ApiResponse.ok(await work_order_service.list_eligible_versions(session))


@router.get("/work-orders", summary="制作单列表（状态筛选 + 分页）")
async def list_work_orders(
    session: SessionDep,
    actor: WorkOrderReadDep,
    status: Annotated[
        Literal[
            "all",
            "pending_dispatch",
            "preparing",
            "waiting_material",
            "rework",
            "delivered",
            "cancelled",
        ],
        Query(description="制作单状态筛选"),
    ] = "all",
    q: Annotated[str, Query(max_length=80, description="搜制作单编号/脚本标题")] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[WorkOrderListOut]:
    return ApiResponse.ok(
        await work_order_service.list_work_orders(
            session, status=status, q=q, page=page, page_size=page_size
        )
    )


@router.post(
    "/work-orders",
    status_code=201,
    summary="建制作单（只绑 Q/P 双通过的最新版本）",
    dependencies=[Depends(rate_limit("teardown.work_order.write", limit=60))],
)
async def create_work_order(
    payload: WorkOrderCreateIn,
    session: SessionDep,
    actor: WorkOrderWriteDep,
) -> ApiResponse[WorkOrderOut]:
    return ApiResponse.ok(await work_order_service.create_work_order(session, actor, payload))


@router.get("/work-orders/{work_order_id}", summary="制作单详情")
async def get_work_order(
    work_order_id: str,
    session: SessionDep,
    actor: WorkOrderReadDep,
) -> ApiResponse[WorkOrderOut]:
    return ApiResponse.ok(await work_order_service.get_work_order(session, work_order_id))


@router.patch(
    "/work-orders/{work_order_id}",
    summary="修改制作单状态 / 交期 / 备注",
    dependencies=[Depends(rate_limit("teardown.work_order.update", limit=120))],
)
async def update_work_order(
    work_order_id: str,
    payload: WorkOrderUpdateIn,
    session: SessionDep,
    actor: WorkOrderWriteDep,
) -> ApiResponse[WorkOrderOut]:
    return ApiResponse.ok(
        await work_order_service.update_work_order(session, actor, work_order_id, payload)
    )


@router.patch(
    "/work-orders/{work_order_id}/segments",
    summary="批量更新段位派发（做法/执行人/交期/状态/素材/备注）",
    dependencies=[Depends(rate_limit("teardown.work_order.segments", limit=240))],
)
async def update_work_order_segments(
    work_order_id: str,
    payload: WorkOrderSegmentsUpdateIn,
    session: SessionDep,
    actor: WorkOrderWriteDep,
) -> ApiResponse[WorkOrderOut]:
    return ApiResponse.ok(
        await work_order_service.update_segments(session, actor, work_order_id, payload)
    )
