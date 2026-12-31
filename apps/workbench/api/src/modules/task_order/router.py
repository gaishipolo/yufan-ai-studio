"""任务单路由：建单、列表、详情、改单/改步骤、提交、审核、取消。

- 读接口要 `task_order:read`；建单要 `task_order:create`；改单/改步骤要 `task_order:manage`。
- 提交/审核/取消是「参与人自助」动作：只要登录，服务层按执行人 / 审核人 / 发起人判定
  （持有 `task_order:manage` 的管理员可代为操作）。
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from api.deps import ActorDep, PageDep, rate_limit
from core.config import settings
from core.response import ApiResponse, Page
from modules.task_order.dependencies import (
    TaskOrderCreateDep,
    TaskOrderManageDep,
    TaskOrderReadDep,
    TaskOrderServiceDep,
)
from modules.task_order.schema import (
    TaskOrderCreateIn,
    TaskOrderOut,
    TaskOrderReviewIn,
    TaskOrderStepUpdateIn,
    TaskOrderUpdateIn,
)

router = APIRouter(prefix="/task-orders", tags=["任务单"])


@router.post("", summary="创建任务单", status_code=status.HTTP_201_CREATED)
async def create_task_order(
    payload: TaskOrderCreateIn,
    service: TaskOrderServiceDep,
    actor: TaskOrderCreateDep,
    _: None = Depends(rate_limit("task_order.create", limit=settings.rate_limit_default_per_min)),
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.create(payload, actor))


@router.get("", summary="任务单列表")
async def list_task_orders(
    service: TaskOrderServiceDep,
    actor: TaskOrderReadDep,
    page: PageDep,
    status_filter: Annotated[
        Literal["open", "completed", "cancelled"] | None,
        Query(alias="status", description="按状态筛选：open / completed / cancelled"),
    ] = None,
    assignee_id: Annotated[
        str | None, Query(alias="assigneeId", description="按当前执行人筛选")
    ] = None,
    creator_id: Annotated[
        str | None, Query(alias="creatorId", description="按发起人筛选")
    ] = None,
) -> ApiResponse[Page[TaskOrderOut]]:
    return ApiResponse.ok(
        await service.list_orders(
            page,
            status=status_filter,
            assignee_id=assignee_id,
            creator_id=creator_id,
        )
    )


@router.get("/{order_id}", summary="任务单详情")
async def get_task_order(
    order_id: str,
    service: TaskOrderServiceDep,
    actor: TaskOrderReadDep,
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.get(order_id))


@router.patch(
    "/{order_id}",
    summary="修改任务单基本信息",
    dependencies=[
        Depends(rate_limit("task_order.update", limit=settings.rate_limit_default_per_min))
    ],
)
async def update_task_order(
    order_id: str,
    payload: TaskOrderUpdateIn,
    service: TaskOrderServiceDep,
    actor: TaskOrderManageDep,
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.update_order(order_id, payload))


@router.patch(
    "/{order_id}/steps/{step_id}",
    summary="调整步骤（改名 / 执行人 / 审核人）",
    dependencies=[
        Depends(rate_limit("task_order.update", limit=settings.rate_limit_default_per_min))
    ],
)
async def update_task_order_step(
    order_id: str,
    step_id: str,
    payload: TaskOrderStepUpdateIn,
    service: TaskOrderServiceDep,
    actor: TaskOrderManageDep,
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.update_step(order_id, step_id, payload))


@router.post(
    "/{order_id}/steps/{step_id}/submit",
    summary="提交步骤（执行人）",
    dependencies=[Depends(rate_limit("task_order.submit", limit=60))],
)
async def submit_task_order_step(
    order_id: str,
    step_id: str,
    service: TaskOrderServiceDep,
    actor: ActorDep,
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.submit_step(order_id, step_id, actor))


@router.post(
    "/{order_id}/steps/{step_id}/review",
    summary="审核步骤（审核人）",
    dependencies=[Depends(rate_limit("task_order.review", limit=60))],
)
async def review_task_order_step(
    order_id: str,
    step_id: str,
    payload: TaskOrderReviewIn,
    service: TaskOrderServiceDep,
    actor: ActorDep,
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.review_step(order_id, step_id, payload, actor))


@router.post(
    "/{order_id}/cancel",
    summary="取消任务单（发起人或管理员）",
    dependencies=[Depends(rate_limit("task_order.cancel", limit=30))],
)
async def cancel_task_order(
    order_id: str,
    service: TaskOrderServiceDep,
    actor: ActorDep,
) -> ApiResponse[TaskOrderOut]:
    return ApiResponse.ok(await service.cancel_order(order_id, actor))
