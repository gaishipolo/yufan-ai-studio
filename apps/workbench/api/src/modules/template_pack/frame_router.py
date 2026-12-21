"""模板帧候选批次路由：走 `/template-specs/{key}/frame-batches...`。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response

from api.deps import SessionDep, rate_limit
from core.config import settings
from core.response import ApiResponse
from modules.template_pack.dependencies import TemplatePackReadDep
from modules.template_pack.frame_schema import (
    FrameBatchIn,
    FrameBatchOut,
    FrameBatchRetryIn,
    FrameBatchSelectIn,
)
from modules.template_pack.frame_service import (
    candidate_image,
    create_batch,
    discard_batch,
    get_batch,
    list_batches,
    retry_batch,
    select_candidates,
)

router = APIRouter(prefix="/template-specs", tags=["模板规格"])

_FRAME_WRITE_LIMIT = Depends(
    rate_limit(
        "template_pack.frame_batch",
        limit=settings.rate_limit_default_per_min,
        cost=2,
    )
)


@router.post(
    "/{key}/frame-batches",
    status_code=status.HTTP_201_CREATED,
    summary="创建帧候选批次：抽帧并调用生图模型生成候选新帧",
    dependencies=[_FRAME_WRITE_LIMIT],
)
async def create_frame_batch(
    key: str,
    payload: FrameBatchIn,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> ApiResponse[FrameBatchOut]:
    return ApiResponse.ok(await create_batch(session, actor, key, payload))


@router.get("/{key}/frame-batches", summary="本人未过期/未丢弃的帧候选批次（恢复用）")
async def list_frame_batches(
    key: str,
    session: SessionDep,
    actor: TemplatePackReadDep,
    version: int | None = Query(default=None, ge=1),
) -> ApiResponse[list[FrameBatchOut]]:
    return ApiResponse.ok(await list_batches(session, actor, key, version=version))


@router.get("/{key}/frame-batches/{batch_id}", summary="帧候选批次详情")
async def get_frame_batch(
    key: str,
    batch_id: str,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> ApiResponse[FrameBatchOut]:
    return ApiResponse.ok(await get_batch(session, actor, key, batch_id))


@router.post(
    "/{key}/frame-batches/{batch_id}/select",
    summary="选择候选帧（只允许 succeeded 候选）",
    dependencies=[_FRAME_WRITE_LIMIT],
)
async def select_frame_batch(
    key: str,
    batch_id: str,
    payload: FrameBatchSelectIn,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> ApiResponse[FrameBatchOut]:
    return ApiResponse.ok(
        await select_candidates(session, actor, key, batch_id, payload)
    )


@router.post(
    "/{key}/frame-batches/{batch_id}/retry",
    summary="重试失败候选（attempts 达上限拒绝）",
    dependencies=[_FRAME_WRITE_LIMIT],
)
async def retry_frame_batch(
    key: str,
    batch_id: str,
    payload: FrameBatchRetryIn,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> ApiResponse[FrameBatchOut]:
    return ApiResponse.ok(await retry_batch(session, actor, key, batch_id, payload))


@router.delete(
    "/{key}/frame-batches/{batch_id}",
    summary="丢弃批次（未终态标记 discarded，并清理候选 blob）",
    dependencies=[_FRAME_WRITE_LIMIT],
)
async def delete_frame_batch(
    key: str,
    batch_id: str,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> ApiResponse[None]:
    await discard_batch(session, actor, key, batch_id)
    return ApiResponse.ok(None)


@router.get(
    "/{key}/frame-batches/{batch_id}/candidates/{candidate_id}/image",
    summary="读取候选帧图片（仅批次 owner、未过期/未丢弃）",
)
async def frame_candidate_image(
    key: str,
    batch_id: str,
    candidate_id: str,
    session: SessionDep,
    actor: TemplatePackReadDep,
) -> Response:
    data, mime = await candidate_image(session, actor, key, batch_id, candidate_id)
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )
