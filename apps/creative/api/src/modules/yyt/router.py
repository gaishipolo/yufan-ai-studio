"""数据复盘接口：平台/账户列表、投放报表、任务进度与复盘分析（只读）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.yyt import analytics, assets, collector, service
from modules.yyt.schema import (
    AccountsOut,
    AnalyticsDetailOut,
    AnalyticsFacetsOut,
    AnalyticsPivotOut,
    AnalyticsVideoTrendOut,
    InvestmentOverviewOut,
    MaterialsOut,
    OrgOptionsOut,
    PlatformOut,
    TagGroupOut,
    TaskReportOut,
    TaskStatesOut,
    YytSyncStatusOut,
    YytSyncTriggerIn,
    YytSyncTriggerOut,
)

router = APIRouter(prefix="/yyt", tags=["数据复盘"])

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


# ---- 投放日明细透视（读本地落库数据，不调 yyt-cli） ----


def analytics_filters(
    team_id: Annotated[str, Query(alias="teamId", max_length=32)] = "",
    group_id: Annotated[str, Query(alias="groupId", max_length=32)] = "",
    author_id: Annotated[str, Query(alias="authorId", max_length=32)] = "",
    cate1: Annotated[str, Query(max_length=80)] = "",
    cate2: Annotated[str, Query(max_length=80)] = "",
    cate3: Annotated[str, Query(max_length=80)] = "",
    status: Annotated[str, Query(max_length=32)] = "",
    tag_id: Annotated[str, Query(alias="tagId", max_length=32)] = "",
    q: Annotated[str, Query(max_length=100)] = "",
) -> analytics.AnalyticsFilters:
    return analytics.AnalyticsFilters(
        team_id=team_id,
        group_id=group_id,
        author_id=author_id,
        cate1=cate1,
        cate2=cate2,
        cate3=cate3,
        status=status,
        tag_id=tag_id,
        q=q,
    )


AnalyticsFiltersDep = Annotated[analytics.AnalyticsFilters, Depends(analytics_filters)]


@router.get(
    "/analytics/videos/{video_id}/video",
    summary="成片视频内容（首次拉取后缓存到对象存储，后续直接读缓存）",
    response_class=StreamingResponse,
)
async def analytics_video(
    video_id: str,
    request: Request,
    _: YytReadDep,
    session: SessionDep,
) -> Response:
    asset = await assets.ensure_video_asset(session, video_id)
    return assets.build_video_response(asset, request.headers.get("range"))


@router.get("/analytics/videos/{video_id}/cover", summary="成片封面（首次拉取后缓存到对象存储）")
async def analytics_cover(
    video_id: str,
    _: YytReadDep,
    session: SessionDep,
) -> Response:
    asset = await assets.ensure_cover_asset(session, video_id)
    return await assets.build_cover_response(asset)


@router.get("/analytics/videos/{video_id}/trend", summary="单个成片逐日趋势（时间序列指标）")
async def analytics_video_trend(
    video_id: str,
    _: YytReadDep,
    session: SessionDep,
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
) -> ApiResponse[AnalyticsVideoTrendOut]:
    return ApiResponse.ok(
        await analytics.get_video_trend(
            session, video_id=video_id, start_date=start_date, end_date=end_date
        )
    )


@router.get("/analytics/facets", summary="复盘分析筛选项与数据日期范围")
async def analytics_facets(
    _: YytReadDep,
    session: SessionDep,
) -> ApiResponse[AnalyticsFacetsOut]:
    return ApiResponse.ok(await analytics.get_facets(session))


@router.get("/analytics/pivot", summary="投放日明细透视（行列维度交叉聚合）")
async def analytics_pivot(
    _: YytReadDep,
    session: SessionDep,
    filters: AnalyticsFiltersDep,
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
    row_dim: Annotated[str, Query(alias="rowDim", max_length=16)] = "team",
    col_dim: Annotated[str, Query(alias="colDim", max_length=16)] = "",
    metrics: Annotated[str, Query(description="指标键，英文逗号分隔")] = "",
    sort_metric: Annotated[str, Query(alias="sortMetric", max_length=32)] = "",
    sort_order: Annotated[str, Query(alias="sortOrder", pattern="^(asc|desc)$")] = "desc",
) -> ApiResponse[AnalyticsPivotOut]:
    return ApiResponse.ok(
        await analytics.get_pivot(
            session,
            start_date=start_date,
            end_date=end_date,
            row_dim=row_dim,
            col_dim=col_dim,
            metrics=metrics,
            filters=filters,
            sort_metric=sort_metric,
            sort_order=sort_order,
        )
    )


@router.get("/analytics/detail", summary="投放日明细下钻（成片×日，分页）")
async def analytics_detail(
    _: YytReadDep,
    session: SessionDep,
    filters: AnalyticsFiltersDep,
    start_date: Annotated[str, Query(alias="startDate", description="统计开始日期 YYYY-MM-DD")],
    end_date: Annotated[str, Query(alias="endDate", description="统计结束日期 YYYY-MM-DD")],
    row_dim: Annotated[str, Query(alias="rowDim", max_length=16)] = "",
    row_value: Annotated[str, Query(alias="rowValue", max_length=120)] = "",
    col_dim: Annotated[str, Query(alias="colDim", max_length=16)] = "",
    col_value: Annotated[str, Query(alias="colValue", max_length=120)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
    sort_metric: Annotated[str, Query(alias="sortMetric", max_length=32)] = "stat_cost",
    sort_order: Annotated[str, Query(alias="sortOrder", pattern="^(asc|desc)$")] = "desc",
) -> ApiResponse[AnalyticsDetailOut]:
    return ApiResponse.ok(
        await analytics.get_detail(
            session,
            start_date=start_date,
            end_date=end_date,
            filters=filters,
            row_dim=row_dim,
            row_value=row_value,
            col_dim=col_dim,
            col_value=col_value,
            page=page,
            page_size=page_size,
            sort_metric=sort_metric,
            sort_order=sort_order,
        )
    )


@router.get("/analytics/sync-status", summary="投放日明细同步状态（数据范围与最近运行）")
async def analytics_sync_status(
    _: YytReadDep,
    session: SessionDep,
) -> ApiResponse[YytSyncStatusOut]:
    return ApiResponse.ok(await collector.get_sync_status(session))


@router.post(
    "/analytics/sync",
    summary="手动补采投放日明细（最多 31 天，入队后台任务）",
    dependencies=[Depends(rate_limit("yyt.analytics.sync", limit=6))],
)
async def analytics_sync(
    _: YytReadDep,
    payload: YytSyncTriggerIn,
) -> ApiResponse[YytSyncTriggerOut]:
    days = await collector.enqueue_manual_sync(payload.start_date, payload.end_date)
    return ApiResponse.ok(
        YytSyncTriggerOut(queued=True, days=days, message="已加入后台队列，完成后刷新查看")
    )
