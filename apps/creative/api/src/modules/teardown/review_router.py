"""内容复盘接口（挂在 teardown 主路由下 /api/v1/teardown/review/*，只读）。

- GET  /review/overview    池基线 + 显著结论（只含置信区间不含 1.0 的）
- GET  /review/dimension  某个维度 × 指标的提升度、置信区间与分周一致性
- GET  /review/item/{id}  单片诊断：漏斗 + 段落时间轴 + 逐日 + 内容特征
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.review import DEFAULT_MIN_COST
from modules.teardown.review_schema import (
    ReviewDimensionOut,
    ReviewItemOut,
    ReviewOverviewOut,
)
from modules.teardown.review_service import ReviewService

router = APIRouter(tags=["创意拆解·内容复盘"])

ReviewReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]

StartDate = Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")]
EndDate = Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")]
MinCost = Annotated[
    float,
    Query(alias="minCost", ge=0, le=10**9, description="最小消耗门槛（元）"),
]


def get_review_service(session: SessionDep) -> ReviewService:
    return ReviewService(session)


ReviewServiceDep = Annotated[ReviewService, Depends(get_review_service)]


@router.get("/review/overview", summary="内容复盘概览：池基线与显著结论")
async def get_review_overview(
    service: ReviewServiceDep,
    actor: ReviewReadDep,
    start_date: StartDate,
    end_date: EndDate,
    min_cost: MinCost = DEFAULT_MIN_COST,
) -> ApiResponse[ReviewOverviewOut]:
    data = await service.overview(
        start_date=start_date, end_date=end_date, min_cost=min_cost
    )
    return ApiResponse.ok(ReviewOverviewOut.model_validate(data))


@router.get("/review/dimension", summary="内容复盘：维度 × 指标的提升度与置信区间")
async def get_review_dimension(
    service: ReviewServiceDep,
    actor: ReviewReadDep,
    dimension: Annotated[str, Query(max_length=32, description="维度键，如 open / form / end")],
    metric: Annotated[str, Query(max_length=32, description="指标键，如 rate_3s / roi")],
    start_date: StartDate,
    end_date: EndDate,
    min_cost: MinCost = DEFAULT_MIN_COST,
) -> ApiResponse[ReviewDimensionOut]:
    data = await service.dimension(
        dimension=dimension,
        metric=metric,
        start_date=start_date,
        end_date=end_date,
        min_cost=min_cost,
    )
    return ApiResponse.ok(ReviewDimensionOut.model_validate(data))


@router.get("/review/item/{item_id}", summary="内容复盘：单片诊断")
async def get_review_item(
    item_id: str,
    service: ReviewServiceDep,
    actor: ReviewReadDep,
    start_date: StartDate,
    end_date: EndDate,
) -> ApiResponse[ReviewItemOut]:
    data = await service.item(
        item_id=item_id, start_date=start_date, end_date=end_date
    )
    return ApiResponse.ok(ReviewItemOut.model_validate(data))
