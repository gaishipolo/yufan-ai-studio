"""投放数据接口（Phase 1）：计量快照、Excel 模板与导入、yyt 拉取、视频匹配、批次查询。

挂在 teardown 主路由下（对外 /api/v1/teardown/...）：
- GET  /performance/metrics                         快照列表（按视频 / 来源 / 区间 / 批次筛选）
- GET  /performance/metrics/methodology             指标口径与净成交 ROI 暂缓说明
- GET  /performance/metrics/template.xlsx           下载柚柚兔投放数据导入模板
- POST /performance/metrics/pull-yyt                从柚柚兔素材接口拉取（主路）
- POST /performance/metrics/import-excel            导入柚柚兔报表 Excel（兜底）
- POST /performance/metrics/match                   重新匹配创意条目与投放快照
- GET  /creative/items/{item_id}/metrics            某个条目的匹配状态与指标快照
- POST/DELETE /creative/items/{item_id}/metric-link 手动关联 / 取消关联
- GET  /batches, /batches/{batch_id}                导入批次列表 / 详情
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.response import ApiResponse
from modules.teardown.metrics import (
    EXCEL_CONTENT_TYPE,
    EXCEL_MAX_BYTES,
    EXCEL_TEMPLATE_FILENAME,
    TeardownMetricsService,
)
from modules.teardown.schema import (
    TeardownBatchDetailOut,
    TeardownBatchOut,
    TeardownItemMetricOut,
    TeardownMetricLinkIn,
    TeardownMetricMatchOut,
    TeardownMetricMethodologyOut,
    TeardownMetricPullYytIn,
    TeardownMetricPullYytOut,
    TeardownMetricSnapshotListOut,
)

router = APIRouter(tags=["创意拆解·投放数据"])


def get_metrics_service(session: SessionDep) -> TeardownMetricsService:
    return TeardownMetricsService(session)


MetricsServiceDep = Annotated[TeardownMetricsService, Depends(get_metrics_service)]
MetricsReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
MetricsManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]


@router.get("/performance/metrics", summary="投放素材表现快照列表")
async def list_metric_snapshots(
    service: MetricsServiceDep,
    actor: MetricsReadDep,
    video_id: Annotated[str, Query(alias="videoId", max_length=100)] = "",
    source: Annotated[str, Query(max_length=16)] = "",
    period_start: Annotated[str, Query(alias="periodStart", max_length=10)] = "",
    period_end: Annotated[str, Query(alias="periodEnd", max_length=10)] = "",
    batch_id: Annotated[str, Query(alias="batchId", max_length=32)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[TeardownMetricSnapshotListOut]:
    data = await service.list_snapshots(
        video_id=video_id,
        source=source,
        period_start=period_start,
        period_end=period_end,
        batch_id=batch_id,
        page=page,
        page_size=page_size,
    )
    return ApiResponse.ok(data)


@router.get("/performance/metrics/methodology", summary="投放数据口径与暂缓项说明")
async def get_metric_methodology(
    actor: MetricsReadDep,
) -> ApiResponse[TeardownMetricMethodologyOut]:
    return ApiResponse.ok(TeardownMetricsService.methodology())


@router.get("/performance/metrics/template.xlsx", summary="下载柚柚兔投放数据导入模板（xlsx）")
async def download_metric_template(actor: MetricsReadDep) -> Response:
    data = TeardownMetricsService.template_xlsx()
    disposition = (
        'attachment; filename="yyt-metric-import-template.xlsx"; filename*=UTF-8\'\'' 
        + quote(EXCEL_TEMPLATE_FILENAME)
    )
    return Response(
        content=data,
        media_type=EXCEL_CONTENT_TYPE,
        headers={"Content-Disposition": disposition},
    )


@router.post(
    "/performance/metrics/pull-yyt",
    summary="从柚柚兔素材接口拉取投放表现快照",
    dependencies=[Depends(rate_limit("teardown.metrics_pull", limit=10))],
)
async def pull_yyt_metrics(
    payload: TeardownMetricPullYytIn,
    service: MetricsServiceDep,
    actor: MetricsManageDep,
) -> ApiResponse[TeardownMetricPullYytOut]:
    return ApiResponse.ok(await service.pull_yyt(actor, payload))


@router.post(
    "/performance/metrics/import-excel",
    summary="导入柚柚兔报表 Excel（原始 xlsx 字节流）",
    dependencies=[Depends(rate_limit("teardown.metrics_import", limit=10))],
)
async def import_metrics_excel(
    request: Request,
    service: MetricsServiceDep,
    actor: MetricsManageDep,
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
    x_period_start: Annotated[str, Header(alias="X-Period-Start", max_length=10)] = "",
    x_period_end: Annotated[str, Header(alias="X-Period-End", max_length=10)] = "",
    x_period: Annotated[str, Header(alias="X-Period", max_length=80)] = "",
    x_include_unspent: Annotated[str, Header(alias="X-Include-Unspent", max_length=8)] = "",
) -> ApiResponse[TeardownBatchDetailOut]:
    data = await request.body()
    if len(data) > EXCEL_MAX_BYTES:
        raise BadRequest("Excel 文件超过 8MB 上限，请拆分导出")
    file_name = unquote(x_file_name).strip() or "投放数据.xlsx"
    include_unspent = x_include_unspent.strip().lower() in ("1", "true", "yes")
    result = await service.import_excel(
        actor,
        file_name=file_name,
        data=data,
        period_start=x_period_start,
        period_end=x_period_end,
        period_text=x_period,
        include_unspent=include_unspent,
    )
    return ApiResponse.ok(result)


@router.post(
    "/performance/metrics/match",
    summary="重新匹配创意条目与投放快照",
    dependencies=[Depends(rate_limit("teardown.metrics_match", limit=30))],
)
async def match_metrics(
    service: MetricsServiceDep,
    actor: MetricsManageDep,
) -> ApiResponse[TeardownMetricMatchOut]:
    return ApiResponse.ok(await service.match_items())


@router.get("/creative/items/{item_id}/metrics", summary="某个创意条目的投放匹配与指标快照")
async def get_item_metrics(
    item_id: str,
    service: MetricsServiceDep,
    actor: MetricsReadDep,
) -> ApiResponse[TeardownItemMetricOut]:
    return ApiResponse.ok(await service.item_metrics(item_id))


@router.post(
    "/creative/items/{item_id}/metric-link",
    summary="手动关联创意条目与投放视频编号",
    dependencies=[Depends(rate_limit("teardown.metrics_link", limit=60))],
)
async def link_item_metric(
    item_id: str,
    payload: TeardownMetricLinkIn,
    service: MetricsServiceDep,
    actor: MetricsManageDep,
) -> ApiResponse[TeardownItemMetricOut]:
    return ApiResponse.ok(await service.link_item(actor, item_id, payload))


@router.delete(
    "/creative/items/{item_id}/metric-link",
    summary="取消手动关联并重新自动匹配",
    dependencies=[Depends(rate_limit("teardown.metrics_link", limit=60))],
)
async def unlink_item_metric(
    item_id: str,
    service: MetricsServiceDep,
    actor: MetricsManageDep,
) -> ApiResponse[TeardownItemMetricOut]:
    return ApiResponse.ok(await service.link_item(actor, item_id, None))


@router.get("/batches", summary="拆解批次列表（含进度汇总，支持名称/编号搜索）")
async def list_metric_batches(
    service: MetricsServiceDep,
    actor: MetricsReadDep,
    q: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ApiResponse[list[TeardownBatchOut]]:
    return ApiResponse.ok(await service.list_batches(q=q, limit=limit))


@router.get("/batches/{batch_id}", summary="拆解批次详情（概要 + 逐条进度，支持筛选/搜索）")
async def get_metric_batch(
    batch_id: str,
    service: MetricsServiceDep,
    actor: MetricsReadDep,
    state: Annotated[str, Query(max_length=20)] = "",
    q: Annotated[str, Query(max_length=120)] = "",
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.get_batch(batch_id, state=state, q=q))
