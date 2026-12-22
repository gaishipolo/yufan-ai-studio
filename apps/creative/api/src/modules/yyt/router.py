"""柚柚兔数据接口：平台/账户列表、投放报表与任务进度（只读）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.yyt import service
from modules.yyt.schema import (
    AccountsOut,
    InvestmentOverviewOut,
    PlatformOut,
    TaskReportOut,
    TaskStatesOut,
)

router = APIRouter(prefix="/yyt", tags=["柚柚兔数据"])

YytReadDep = Annotated[CurrentUser, Depends(require("yyt:read"))]


@router.get("/platforms", summary="当前账号可用的平台与授权账户数")
async def list_platforms(_: YytReadDep) -> ApiResponse[list[PlatformOut]]:
    return ApiResponse.ok(await service.list_platforms())


@router.get("/accounts", summary="平台下已授权账户（支持关键词搜索）")
async def list_accounts(
    _: YytReadDep,
    platform: Annotated[str, Query(description="平台标识：qianchuan/kuaishou/taobao/tiktok/adq")],
    keyword: Annotated[str, Query(description="账户名称或 ID 关键词")] = "",
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100, description="每页数量")] = 20,
) -> ApiResponse[AccountsOut]:
    return ApiResponse.ok(await service.list_accounts(platform, keyword, page, page_size))


@router.get("/reports/investment", summary="投放报表大盘与分日趋势（巨量千川）")
async def investment_overview(
    _: YytReadDep,
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
    platform: Annotated[str, Query(description="平台标识，目前仅支持 qianchuan")] = "qianchuan",
    advertiser_id: Annotated[
        str | None, Query(alias="advertiserId", description="千川广告账户 ID，可选")
    ] = None,
    advertiser_name: Annotated[
        str | None, Query(alias="advertiserName", description="广告账户名称，仅用于展示回显")
    ] = None,
    refresh: Annotated[bool, Query(description="忽略缓存重新查询")] = False,
) -> ApiResponse[InvestmentOverviewOut]:
    return ApiResponse.ok(
        await service.get_investment_overview(
            start_date=start_date,
            end_date=end_date,
            platform=platform,
            advertiser_id=advertiser_id,
            advertiser_name=advertiser_name,
            refresh=refresh,
        )
    )


@router.get("/tasks/report", summary="任务报表汇总与分日趋势")
async def task_report(
    _: YytReadDep,
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
    req_type: Annotated[
        int, Query(alias="reqType", ge=1, le=2, description="1 发布的任务，2 被指派的任务")
    ] = 1,
    dim: Annotated[int, Query(alias="type", ge=1, le=3, description="1 团队，2 小组，3 个人")] = 1,
    date_type: Annotated[
        int, Query(alias="dateType", ge=1, le=2, description="1 下单日期，2 出片日期")
    ] = 1,
) -> ApiResponse[TaskReportOut]:
    return ApiResponse.ok(
        await service.get_task_report(
            req_type=req_type,
            dim=dim,
            date_type=date_type,
            start_date=start_date,
            end_date=end_date,
        )
    )


@router.get("/tasks/states", summary="指定维度的任务视频审核状态分布")
async def task_states(
    _: YytReadDep,
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
    dimension_id: Annotated[str, Query(alias="dimensionId", description="团队/小组/个人 ID")],
    req_type: Annotated[
        int, Query(alias="reqType", ge=1, le=2, description="1 发布的任务，2 被指派的任务")
    ] = 1,
    dim: Annotated[int, Query(alias="type", ge=1, le=3, description="1 团队，2 小组，3 个人")] = 1,
    date_type: Annotated[
        int, Query(alias="dateType", ge=1, le=2, description="1 下单日期，2 出片日期")
    ] = 1,
) -> ApiResponse[TaskStatesOut]:
    return ApiResponse.ok(
        await service.get_task_states(
            req_type=req_type,
            dim=dim,
            date_type=date_type,
            start_date=start_date,
            end_date=end_date,
            dimension_id=dimension_id,
        )
    )
