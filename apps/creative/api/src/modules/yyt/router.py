"""柚柚兔数据接口：平台/账户列表、投放报表与任务进度（只读）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse

from api.deps import require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.yyt import service
from modules.yyt.schema import (
    AccountsOut,
    InvestmentOverviewOut,
    MaterialsOut,
    OrgOptionsOut,
    PlatformOut,
    TagGroupOut,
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


@router.get("/org/options", summary="素材下钻的团队 / 小组 / 成员选项")
async def org_options(_: YytReadDep) -> ApiResponse[OrgOptionsOut]:
    return ApiResponse.ok(await service.get_org_options())


@router.get("/tags", summary="公共标签组与标签（素材明细筛选用）")
async def material_tags(
    _: YytReadDep,
    refresh: Annotated[bool, Query(description="忽略缓存重新查询")] = False,
) -> ApiResponse[list[TagGroupOut]]:
    return ApiResponse.ok(await service.get_material_tags(refresh=refresh))


@router.get("/materials", summary="按团队 / 小组 / 成员查看每个素材的投放表现（分页）")
async def materials(
    _: YytReadDep,
    author_id: Annotated[str, Query(alias="authorId", description="团队 / 小组 / 成员 ID")],
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
    author_type: Annotated[
        int, Query(alias="authorType", ge=1, le=3, description="1 团队，2 小组，3 成员")
    ] = 1,
    sort: Annotated[
        str,
        Query(description="排序字段：stat_cost / pay_order_amount / roi / pay_order_count"),
    ] = "stat_cost",
    public_tag: Annotated[
        str | None,
        Query(alias="publicTag", description="公共标签 ID，多个用英文逗号分隔，任一命中"),
    ] = None,
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100, description="每页数量")] = 20,
    refresh: Annotated[bool, Query(description="忽略缓存重新查询")] = False,
) -> ApiResponse[MaterialsOut]:
    return ApiResponse.ok(
        await service.get_materials(
            author_type=author_type,
            author_id=author_id,
            start_date=start_date,
            end_date=end_date,
            sort=sort,
            public_tag=public_tag,
            page=page,
            page_size=page_size,
            refresh=refresh,
        )
    )


@router.get(
    "/materials/cover",
    summary="素材封面图片（服务端代理，需登录）",
    response_class=Response,
)
async def material_cover(
    _: YytReadDep,
    path: Annotated[str, Query(description="封面相对路径，来自素材明细的 coverPath")],
) -> Response:
    content, media_type = await service.fetch_material_cover(path)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get(
    "/materials/video",
    summary="素材视频播放（服务端代理，支持 Range，需登录）",
    response_class=StreamingResponse,
)
async def material_video(
    _: YytReadDep,
    request: Request,
    path: Annotated[str, Query(description="视频相对路径，来自素材明细的 videoPath")],
) -> StreamingResponse:
    client, upstream = await service.open_material_video(path, request.headers.get("range"))
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
    for key in ("content-range", "content-length"):
        value = upstream.headers.get(key)
        if value:
            headers[key] = value

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes(64 * 1024):
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        body(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type") or "video/mp4",
        headers=headers,
    )
