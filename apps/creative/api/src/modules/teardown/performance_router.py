"""表现分析看板接口（Phase 3，挂在 teardown 主路由下 /api/v1/teardown/performance/*）。

- GET  /performance/data              数据集（筛选、口径聚合、排行分组、素材分页）
- GET  /performance/pivot             元素透视矩阵
- GET  /performance/pivot/cell        某个格子的命中素材与镜头
- GET  /performance/reuse             相似片段复用对照列表
- GET  /performance/methodology       口径说明与免责声明
- GET/PUT /performance/vocab          九维元素词表配置（PUT 需 manage）
- POST /performance/review            元素复核（需 manage；版本 + rev 乐观锁）
- GET  /performance/reviews           元素复核历史
- POST /performance/similarity/scan   发起相似片段近似扫描（需 manage，后台任务）
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from infra import get_queue
from infra.queue.base import Job
from modules.teardown import similarity
from modules.teardown.performance import (
    DEFAULT_THRESHOLD,
    PIVOT_METRICS,
    DataFilters,
    PivotOptions,
    TeardownPerformanceService,
)
from modules.teardown.schema import (
    TeardownPerformanceDataOut,
    TeardownPerformanceGroupDetailOut,
    TeardownPerformanceItemOut,
    TeardownPerformanceMethodologyOut,
    TeardownPerformancePivotDetailOut,
    TeardownPerformancePivotOut,
    TeardownPerformanceReuseListOut,
    TeardownPerformanceReviewIn,
    TeardownPerformanceReviewListOut,
    TeardownPerformanceReviewOut,
    TeardownPerformanceScanOut,
    TeardownPerformanceVocabIn,
    TeardownPerformanceVocabOut,
)

router = APIRouter(tags=["创意拆解·表现分析"])


def get_performance_service(session: SessionDep) -> TeardownPerformanceService:
    return TeardownPerformanceService(session)


PerfServiceDep = Annotated[TeardownPerformanceService, Depends(get_performance_service)]
PerfReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
PerfManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]


def data_filters(
    duration: Annotated[str, Query(max_length=8)] = "all",
    scope: Annotated[str, Query(max_length=8)] = "normal",
    product_id: Annotated[str, Query(alias="productId", max_length=32)] = "",
    owner: Annotated[str, Query(max_length=16)] = "",
    brand: Annotated[str, Query(max_length=80)] = "",
    first_tag: Annotated[str, Query(alias="firstTag", max_length=40)] = "",
    mid_tag: Annotated[str, Query(alias="midTag", max_length=40)] = "",
    last_tag: Annotated[str, Query(alias="lastTag", max_length=40)] = "",
) -> DataFilters:
    return DataFilters(
        duration=duration,
        scope=scope,
        product_id=product_id,
        owner=owner,
        brand=brand,
        first_tag=first_tag,
        mid_tag=mid_tag,
        last_tag=last_tag,
    )


FiltersDep = Annotated[DataFilters, Depends(data_filters)]

_METRIC_PATTERN = "^(?:" + "|".join(PIVOT_METRICS) + ")$"


def pivot_options(
    row_dim: Annotated[int, Query(alias="rowDim", ge=0, le=14)] = 2,
    col_dim: Annotated[int, Query(alias="colDim", ge=0, le=14)] = 0,
    mode: Annotated[str, Query(pattern="^(shot|video)$")] = "shot",
    metric: Annotated[str, Query(pattern=_METRIC_PATTERN)] = "qualified",
    threshold: Annotated[float, Query(ge=0, le=999)] = DEFAULT_THRESHOLD,
    basis: Annotated[str, Query(pattern="^pay$")] = "pay",
    min_count: Annotated[int, Query(alias="minCount", ge=1, le=1000)] = 1,
    reviewed_only: Annotated[bool, Query(alias="reviewedOnly")] = False,
    where_dim: Annotated[int, Query(alias="whereDim", ge=-1, le=14)] = -1,
    where_term: Annotated[str, Query(alias="whereTerm", max_length=40)] = "",
    period_range: Annotated[
        str,
        Query(alias="range", pattern="^(all|first|last|opening|middle|ending|head3|custom)$"),
    ] = "all",
    from_sec: Annotated[float, Query(alias="fromSec", ge=0, le=100000)] = 0.0,
    to_sec: Annotated[float, Query(alias="toSec", ge=0, le=100000)] = 5.0,
) -> PivotOptions:
    return PivotOptions(
        row_dim=row_dim,
        col_dim=col_dim,
        mode=mode,
        metric=metric,
        threshold=threshold,
        basis=basis,
        min_count=min_count,
        reviewed_only=reviewed_only,
        where_dim=where_dim,
        where_term=where_term,
        period_range=period_range,
        from_sec=from_sec,
        to_sec=to_sec,
    )


PivotOptsDep = Annotated[PivotOptions, Depends(pivot_options)]


@router.get("/performance/data", summary="表现分析数据集（口径聚合、排行、素材明细）")
async def get_performance_data(
    service: PerfServiceDep,
    actor: PerfReadDep,
    filters: FiltersDep,
    threshold: Annotated[float, Query(ge=0, le=999)] = DEFAULT_THRESHOLD,
    basis: Annotated[str, Query(pattern="^pay$")] = "pay",
    q: Annotated[str, Query(max_length=100)] = "",
    status: Annotated[str, Query(pattern="^(all|pass|fail|pending)$")] = "all",
    by: Annotated[str, Query(pattern="^(frame|start|mid|end)$")] = "frame",
    min_sample: Annotated[int, Query(alias="minSample", ge=1, le=100)] = 1,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=500)] = 100,
) -> ApiResponse[TeardownPerformanceDataOut]:
    data = await service.get_data(
        filters=filters,
        threshold=threshold,
        basis=basis,
        q=q,
        status=status,
        by=by,
        min_sample=min_sample,
        page=page,
        page_size=page_size,
    )
    return ApiResponse.ok(data)


@router.get("/performance/item", summary="表现分析：单条素材的完整复盘数据")
async def get_performance_item(
    service: PerfServiceDep,
    actor: PerfReadDep,
    item_id: Annotated[str, Query(alias="itemId", min_length=1, max_length=64)],
    threshold: Annotated[float, Query(ge=0, le=999)] = DEFAULT_THRESHOLD,
    basis: Annotated[str, Query(pattern="^pay$")] = "pay",
) -> ApiResponse[TeardownPerformanceItemOut]:
    data = await service.get_item(item_id=item_id, threshold=threshold, basis=basis)
    return ApiResponse.ok(data)


@router.get("/performance/group", summary="表现排行：某个分组的素材明细")
async def get_performance_group(
    service: PerfServiceDep,
    actor: PerfReadDep,
    filters: FiltersDep,
    by: Annotated[str, Query(pattern="^(frame|start|mid|end)$")] = "frame",
    key: Annotated[str, Query(min_length=1, max_length=200)] = "",
    threshold: Annotated[float, Query(ge=0, le=999)] = DEFAULT_THRESHOLD,
    basis: Annotated[str, Query(pattern="^pay$")] = "pay",
) -> ApiResponse[TeardownPerformanceGroupDetailOut]:
    data = await service.get_group_detail(
        filters=filters, by=by, key=key, threshold=threshold, basis=basis
    )
    return ApiResponse.ok(data)


@router.get("/performance/pivot", summary="元素透视矩阵")
async def get_performance_pivot(
    service: PerfServiceDep,
    actor: PerfReadDep,
    filters: FiltersDep,
    opts: PivotOptsDep,
) -> ApiResponse[TeardownPerformancePivotOut]:
    return ApiResponse.ok(await service.get_pivot(filters=filters, opts=opts))


@router.get("/performance/pivot/cell", summary="元素透视：某个格子的命中素材与镜头")
async def get_performance_pivot_cell(
    service: PerfServiceDep,
    actor: PerfReadDep,
    filters: FiltersDep,
    opts: PivotOptsDep,
    row_value: Annotated[str, Query(alias="row", min_length=1, max_length=60)],
    col_value: Annotated[str, Query(alias="col", min_length=1, max_length=60)],
    limit: Annotated[int, Query(ge=0, le=200)] = 0,
) -> ApiResponse[TeardownPerformancePivotDetailOut]:
    data = await service.get_pivot_detail(
        filters=filters,
        opts=opts,
        row_value=row_value,
        col_value=col_value,
        limit=limit,
    )
    return ApiResponse.ok(data)


@router.get("/performance/reuse", summary="疑似复用：相似片段对（两段原片对照）")
async def get_performance_reuse(
    service: PerfServiceDep,
    actor: PerfReadDep,
    filters: FiltersDep,
    basis: Annotated[str, Query(pattern="^pay$")] = "pay",
) -> ApiResponse[TeardownPerformanceReuseListOut]:
    return ApiResponse.ok(await service.get_reuse(filters=filters, basis=basis))


@router.get("/performance/methodology", summary="表现分析口径与免责声明")
async def get_performance_methodology(
    actor: PerfReadDep,
) -> ApiResponse[TeardownPerformanceMethodologyOut]:
    return ApiResponse.ok(TeardownPerformanceService.methodology())


@router.get("/performance/vocab", summary="九维元素词表（选项与关键词）")
async def get_performance_vocab(
    service: PerfServiceDep,
    actor: PerfReadDep,
) -> ApiResponse[TeardownPerformanceVocabOut]:
    return ApiResponse.ok(await service.get_vocab())


@router.put(
    "/performance/vocab",
    summary="保存九维元素词表（选项 / 关键词，需管理权限）",
    dependencies=[Depends(rate_limit("teardown.performance.vocab", limit=30))],
)
async def put_performance_vocab(
    payload: TeardownPerformanceVocabIn,
    service: PerfServiceDep,
    actor: PerfManageDep,
) -> ApiResponse[TeardownPerformanceVocabOut]:
    return ApiResponse.ok(await service.set_vocab(actor, payload))


@router.post(
    "/performance/review",
    summary="元素复核（追加版本，rev 乐观锁；需管理权限）",
    dependencies=[Depends(rate_limit("teardown.performance.review", limit=120))],
)
async def post_performance_review(
    payload: TeardownPerformanceReviewIn,
    service: PerfServiceDep,
    actor: PerfManageDep,
) -> ApiResponse[TeardownPerformanceReviewOut]:
    return ApiResponse.ok(await service.create_review(actor, payload))


@router.get("/performance/reviews", summary="元素复核历史")
async def get_performance_reviews(
    service: PerfServiceDep,
    actor: PerfReadDep,
    report_id: Annotated[str, Query(alias="reportId", min_length=1, max_length=32)],
    shot_index: Annotated[int, Query(alias="shotIndex", ge=1)],
    version: Annotated[str, Query(max_length=64)] = "",
) -> ApiResponse[TeardownPerformanceReviewListOut]:
    data = await service.list_reviews(
        report_id=report_id, shot_index=shot_index, version=version
    )
    return ApiResponse.ok(data)


@router.post(
    "/performance/similarity/scan",
    summary="发起相似片段近似扫描（关键帧 + 口播，后台任务；需管理权限）",
    dependencies=[Depends(rate_limit("teardown.performance.scan", limit=6))],
)
async def post_performance_similarity_scan(
    actor: PerfManageDep,
) -> ApiResponse[TeardownPerformanceScanOut]:
    await get_queue().enqueue(
        Job(
            name=similarity.SAME_JOB_NAME,
            payload={},
            max_attempts=1,
            timeout_sec=1800,
        )
    )
    return ApiResponse.ok(
        TeardownPerformanceScanOut(
            queued=True,
            scanned=False,
            scanner_version=similarity.CURRENT_SCANNER_VERSION,
            note="已加入后台队列；扫描完成后刷新查看结果（未扫描前不推断相似片段）。",
        )
    )
