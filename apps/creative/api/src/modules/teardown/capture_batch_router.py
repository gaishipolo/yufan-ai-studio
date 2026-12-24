"""采集扩展「我的批次」接口（Phase 4.4）：设备密钥可用，只暴露批次操作与 Excel 导入。

不替换原有 /batches、/performance/metrics 接口的权限；设备能做的事情仅限批次页所需：
列表 / 详情、开始 / 暂停 / 重试 / 重拆 / 领取 / 失败 / 中转、Excel 导入。
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, Request

from api.deps import SessionDep, rate_limit_by_subject
from core.exceptions import BadRequest
from core.response import ApiResponse
from modules.teardown.auth import TeardownManageActor, teardown_rate_subject
from modules.teardown.batches import TeardownBatchesService
from modules.teardown.metrics import EXCEL_MAX_BYTES, TeardownMetricsService
from modules.teardown.schema import (
    TeardownBatchClaimOut,
    TeardownBatchDetailOut,
    TeardownBatchFailIn,
    TeardownBatchItemStateOut,
    TeardownBatchOut,
    TeardownBatchRerunIn,
    TeardownBatchTransferIn,
)

router = APIRouter(prefix="/capture", tags=["创意拆解·扩展批次"])


def get_batches_service(session: SessionDep) -> TeardownBatchesService:
    return TeardownBatchesService(session)


def get_metrics_service(session: SessionDep) -> TeardownMetricsService:
    return TeardownMetricsService(session)


BatchesDep = Annotated[TeardownBatchesService, Depends(get_batches_service)]
MetricsDep = Annotated[TeardownMetricsService, Depends(get_metrics_service)]


@router.get("/batches", summary="扩展：批次列表")
async def capture_list_batches(
    service: MetricsDep,
    actor: TeardownManageActor,
) -> ApiResponse[list[TeardownBatchOut]]:
    return ApiResponse.ok(await service.list_batches())


@router.get("/batches/{batch_id}", summary="扩展：批次详情（含条目与事件）")
async def capture_get_batch(
    batch_id: str,
    service: MetricsDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.get_batch(batch_id))


@router.post(
    "/batches/{batch_id}/start",
    summary="扩展：开始 / 继续批次",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.ops", teardown_rate_subject, limit=60)
        )
    ],
)
async def capture_start_batch(
    batch_id: str,
    service: BatchesDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.start(batch_id, actor))


@router.post(
    "/batches/{batch_id}/pause",
    summary="扩展：暂停批次",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.ops", teardown_rate_subject, limit=60)
        )
    ],
)
async def capture_pause_batch(
    batch_id: str,
    service: BatchesDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.pause(batch_id, actor))


@router.post(
    "/batches/{batch_id}/retry",
    summary="扩展：重试失败项",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.ops", teardown_rate_subject, limit=60)
        )
    ],
)
async def capture_retry_batch(
    batch_id: str,
    service: BatchesDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.retry(batch_id, actor))


@router.post(
    "/batches/{batch_id}/rerun",
    summary="扩展：换规则重拆",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.ops", teardown_rate_subject, limit=60)
        )
    ],
)
async def capture_rerun_batch(
    batch_id: str,
    service: BatchesDep,
    actor: TeardownManageActor,
    payload: TeardownBatchRerunIn | None = None,
) -> ApiResponse[TeardownBatchDetailOut]:
    template_id = payload.template_id if payload is not None else ""
    return ApiResponse.ok(await service.rerun(batch_id, actor, template_id))


@router.post(
    "/batches/{batch_id}/claim",
    summary="扩展：领取一条待取址条目",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.claim", teardown_rate_subject, limit=120)
        )
    ],
)
async def capture_claim_batch(
    batch_id: str,
    service: BatchesDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchClaimOut | None]:
    return ApiResponse.ok(await service.claim(batch_id))


@router.post(
    "/batches/{batch_id}/items/{video_id}/fail",
    summary="扩展：回报条目失败",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.item", teardown_rate_subject, limit=120)
        )
    ],
)
async def capture_fail_batch_item(
    batch_id: str,
    video_id: str,
    payload: TeardownBatchFailIn,
    service: BatchesDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchItemStateOut]:
    return ApiResponse.ok(
        await service.fail(batch_id, video_id, payload.lease, payload.error, actor)
    )


@router.post(
    "/batches/{batch_id}/items/{video_id}/transfer",
    summary="扩展：条目转插件中转",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.item", teardown_rate_subject, limit=120)
        )
    ],
)
async def capture_transfer_batch_item(
    batch_id: str,
    video_id: str,
    payload: TeardownBatchTransferIn,
    service: BatchesDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchItemStateOut]:
    return ApiResponse.ok(await service.transfer(batch_id, video_id, payload.lease, actor))


@router.post(
    "/batches/import-excel",
    summary="扩展：导入柚柚兔报表 Excel（原始 xlsx 字节流）",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.capture_batch.import", teardown_rate_subject, limit=10)
        )
    ],
)
async def capture_import_excel(
    request: Request,
    service: MetricsDep,
    actor: TeardownManageActor,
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
