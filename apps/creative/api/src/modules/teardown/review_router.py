"""内容复盘接口（挂在 teardown 主路由下 /api/v1/teardown/review/*）。

- GET  /review/overview    池基线 + 显著结论（只含置信区间不含 1.0 的）
- GET  /review/dimension  某个维度 × 指标的提升度、置信区间与分周一致性
- GET  /review/item/{id}  单片诊断：漏斗 + 段落时间轴 + 逐日 + 内容特征
- /review/experiments     内容实验台账：建议 → 采纳 → 结果（CRUD）
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.review import DEFAULT_MIN_COST
from modules.teardown.review_experiments import ExperimentService
from modules.teardown.review_schema import (
    ReviewDimensionOut,
    ReviewExperimentCreateIn,
    ReviewExperimentOut,
    ReviewExperimentUpdateIn,
    ReviewItemOut,
    ReviewOverviewOut,
)
from modules.teardown.review_service import ReviewService
from modules.teardown.schema import OkOut

router = APIRouter(tags=["创意拆解·内容复盘"])

ReviewReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
ReviewManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]

StartDate = Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")]
EndDate = Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")]
OptStartDate = Annotated[
    str | None,
    Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
]
OptEndDate = Annotated[
    str | None,
    Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）"),
]
MinCost = Annotated[
    float,
    Query(alias="minCost", ge=0, le=10**9, description="最小消耗门槛（元）"),
]


def get_review_service(session: SessionDep) -> ReviewService:
    return ReviewService(session)


ReviewServiceDep = Annotated[ReviewService, Depends(get_review_service)]


def get_experiment_service(session: SessionDep) -> ExperimentService:
    return ExperimentService(session)


ExperimentServiceDep = Annotated[ExperimentService, Depends(get_experiment_service)]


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


@router.get("/review/experiments", summary="内容实验台账：建议 → 采纳 → 结果")
async def list_review_experiments(
    service: ExperimentServiceDep,
    actor: ReviewReadDep,
    start_date: OptStartDate = None,
    end_date: OptEndDate = None,
) -> ApiResponse[list[ReviewExperimentOut]]:
    rows = await service.list_experiments(start_date=start_date, end_date=end_date)
    return ApiResponse.ok([ReviewExperimentOut.model_validate(row) for row in rows])


@router.post(
    "/review/experiments",
    status_code=201,
    summary="新建内容实验建议",
    dependencies=[Depends(rate_limit("teardown.review.experiment", limit=30))],
)
async def create_review_experiment(
    payload: ReviewExperimentCreateIn,
    service: ExperimentServiceDep,
    actor: ReviewManageDep,
) -> ApiResponse[ReviewExperimentOut]:
    row = await service.create(payload.model_dump(), created_by=actor.id)
    return ApiResponse.ok(ReviewExperimentOut.model_validate(row))


@router.patch(
    "/review/experiments/{experiment_id}",
    summary="更新内容实验（状态 / 结果备注 / 关联成片）",
    dependencies=[Depends(rate_limit("teardown.review.experiment", limit=60))],
)
async def update_review_experiment(
    experiment_id: str,
    payload: ReviewExperimentUpdateIn,
    service: ExperimentServiceDep,
    actor: ReviewManageDep,
) -> ApiResponse[ReviewExperimentOut]:
    row = await service.update(experiment_id, payload.model_dump(exclude_unset=True))
    return ApiResponse.ok(ReviewExperimentOut.model_validate(row))


@router.delete(
    "/review/experiments/{experiment_id}",
    summary="删除内容实验",
    dependencies=[Depends(rate_limit("teardown.review.experiment", limit=30))],
)
async def delete_review_experiment(
    experiment_id: str,
    service: ExperimentServiceDep,
    actor: ReviewManageDep,
) -> ApiResponse[OkOut]:
    await service.delete(experiment_id)
    return ApiResponse.ok(OkOut())
