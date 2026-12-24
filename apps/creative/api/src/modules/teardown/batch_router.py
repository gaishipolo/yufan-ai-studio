"""批次与任务进度接口（Phase 2）：批次操作 / 领取租约 / 任务进度。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.batches import TeardownBatchesService
from modules.teardown.jobs import TeardownJobsService
from modules.teardown.schema import (
    TeardownBatchClaimOut,
    TeardownBatchDetailOut,
    TeardownBatchFailIn,
    TeardownBatchItemStateOut,
    TeardownBatchRerunIn,
    TeardownBatchTransferIn,
    TeardownJobListOut,
    TeardownJobOut,
)

router = APIRouter(tags=["创意拆解·批次"])


def get_batches_service(session: SessionDep) -> TeardownBatchesService:
    return TeardownBatchesService(session)


def get_jobs_service(session: SessionDep) -> TeardownJobsService:
    return TeardownJobsService(session)


BatchesServiceDep = Annotated[TeardownBatchesService, Depends(get_batches_service)]
JobsServiceDep = Annotated[TeardownJobsService, Depends(get_jobs_service)]
BatchReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
BatchManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]


@router.post(
    "/batches/{batch_id}/start",
    summary="开始 / 继续批次",
    dependencies=[Depends(rate_limit("teardown.batch_ops", limit=60))],
)
async def start_batch(
    batch_id: str,
    service: BatchesServiceDep,
    actor: BatchManageDep,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.start(batch_id, actor))


@router.post(
    "/batches/{batch_id}/pause",
    summary="暂停批次（停止领取新条目）",
    dependencies=[Depends(rate_limit("teardown.batch_ops", limit=60))],
)
async def pause_batch(
    batch_id: str,
    service: BatchesServiceDep,
    actor: BatchManageDep,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.pause(batch_id, actor))


@router.post(
    "/batches/{batch_id}/retry",
    summary="重试失败项（清零失败次数并重新处理）",
    dependencies=[Depends(rate_limit("teardown.batch_ops", limit=60))],
)
async def retry_batch(
    batch_id: str,
    service: BatchesServiceDep,
    actor: BatchManageDep,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.retry(batch_id, actor))


@router.post(
    "/batches/{batch_id}/rerun",
    summary="换规则重拆（新建批次，引用统计区间 / 原表 / 原片 / 归类）",
    dependencies=[Depends(rate_limit("teardown.batch_ops", limit=30))],
)
async def rerun_batch(
    batch_id: str,
    service: BatchesServiceDep,
    actor: BatchManageDep,
    payload: TeardownBatchRerunIn | None = None,
) -> ApiResponse[TeardownBatchDetailOut]:
    template_id = payload.template_id if payload is not None else ""
    return ApiResponse.ok(await service.rerun(batch_id, actor, template_id))


@router.post(
    "/batches/{batch_id}/claim",
    summary="领取一条待取址条目（租约 95 秒）",
    dependencies=[Depends(rate_limit("teardown.batch_claim", limit=120))],
)
async def claim_batch_item(
    batch_id: str,
    service: BatchesServiceDep,
    actor: BatchManageDep,
) -> ApiResponse[TeardownBatchClaimOut | None]:
    return ApiResponse.ok(await service.claim(batch_id))


@router.post(
    "/batches/{batch_id}/items/{video_id}/fail",
    summary="回报条目失败（每轮最多 3 次，失败退避）",
    dependencies=[Depends(rate_limit("teardown.batch_claim", limit=120))],
)
async def fail_batch_item(
    batch_id: str,
    video_id: str,
    payload: TeardownBatchFailIn,
    service: BatchesServiceDep,
    actor: BatchManageDep,
) -> ApiResponse[TeardownBatchItemStateOut]:
    return ApiResponse.ok(
        await service.fail(batch_id, video_id, payload.lease, payload.error, actor)
    )


@router.post(
    "/batches/{batch_id}/items/{video_id}/transfer",
    summary="条目转插件中转（租约延长 600 秒）",
    dependencies=[Depends(rate_limit("teardown.batch_claim", limit=120))],
)
async def transfer_batch_item(
    batch_id: str,
    video_id: str,
    payload: TeardownBatchTransferIn,
    service: BatchesServiceDep,
    actor: BatchManageDep,
) -> ApiResponse[TeardownBatchItemStateOut]:
    return ApiResponse.ok(await service.transfer(batch_id, video_id, payload.lease, actor))


@router.get("/jobs", summary="拆解任务进度列表（排队 / 拆解中 / 失败）")
async def list_jobs(
    service: JobsServiceDep,
    actor: BatchReadDep,
    status: Annotated[str, Query(max_length=16)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ApiResponse[TeardownJobListOut]:
    return ApiResponse.ok(await service.list_jobs(status=status, limit=limit))


@router.get("/jobs/{report_id}", summary="单个拆解任务进度")
async def get_job(
    report_id: str,
    service: JobsServiceDep,
    actor: BatchReadDep,
) -> ApiResponse[TeardownJobOut]:
    return ApiResponse.ok(await service.get_job(report_id))
