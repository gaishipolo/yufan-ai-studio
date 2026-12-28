"""柚柚兔单条采集接口（Phase 4.1 / 4.2）与扩展批次页辅助。

挂在 teardown 主路由下；接受登录用户令牌或已配对采集设备密钥：
- POST /youyou/links                    只贴详情链接建单条批次（待扩展领取）
- POST /youyou/items                    扩展解析详情页后提交（服务端下载或返回需中转）
- POST /youyou/items/{item_id}/source   扩展中转上传原片（原始字节流或 uploadId）
- GET  /capture/templates               扩展「换规则重拆」用的模板列表
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import select

from api.deps import SessionDep, rate_limit_by_subject
from core.response import ApiResponse
from modules.teardown.auth import TeardownManageActor, teardown_rate_subject
from modules.teardown.limits import get_limits
from modules.teardown.models import TeardownTemplate
from modules.teardown.multipart import TeardownUploadService
from modules.teardown.schema import (
    TeardownBatchDetailOut,
    TeardownCaptureTemplateOut,
    TeardownCaptureTemplatesOut,
    TeardownYouyouLinkIn,
    TeardownYouyouSubmitIn,
    TeardownYouyouSubmitOut,
)
from modules.teardown.uploads import save_upload_stream, upload_meta
from modules.teardown.youyou_capture import TeardownYouyouService

router = APIRouter(tags=["创意拆解·柚柚兔采集"])


def get_youyou_service(session: SessionDep) -> TeardownYouyouService:
    return TeardownYouyouService(session)


def get_upload_service(session: SessionDep) -> TeardownUploadService:
    return TeardownUploadService(session)


YouyouServiceDep = Annotated[TeardownYouyouService, Depends(get_youyou_service)]
YouyouUploadDep = Annotated[TeardownUploadService, Depends(get_upload_service)]


@router.post(
    "/youyou/links",
    status_code=201,
    summary="粘贴柚柚兔详情链接建单条批次",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.youyou.link", teardown_rate_subject, limit=30)
        )
    ],
)
async def create_youyou_link_batch(
    payload: TeardownYouyouLinkIn,
    service: YouyouServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownBatchDetailOut]:
    return ApiResponse.ok(await service.create_link_batch(actor, payload))


@router.post(
    "/youyou/items",
    summary="提交柚柚兔详情解析结果（服务端下载或返回需中转）",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.youyou.submit", teardown_rate_subject, limit=60)
        )
    ],
)
async def submit_youyou_detail(
    payload: TeardownYouyouSubmitIn,
    service: YouyouServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownYouyouSubmitOut]:
    return ApiResponse.ok(await service.submit_detail(actor, payload))


@router.post(
    "/youyou/items/{item_id}/source",
    summary="扩展中转上传柚柚兔原片",
    dependencies=[
        Depends(
            rate_limit_by_subject("teardown.youyou.relay", teardown_rate_subject, limit=30)
        )
    ],
)
async def relay_youyou_source(
    item_id: str,
    request: Request,
    service: YouyouServiceDep,
    uploads: YouyouUploadDep,
    actor: TeardownManageActor,
    upload_id: Annotated[str, Query(alias="uploadId", max_length=32)] = "",
    batch_id: Annotated[str, Query(alias="batchId", max_length=32)] = "",
    lease: Annotated[str, Query(max_length=64)] = "",
    video_id: Annotated[str, Query(alias="videoId", max_length=20)] = "",
    detail_url: Annotated[str, Query(alias="detailUrl", max_length=2000)] = "",
    source_version: Annotated[str, Query(alias="sourceVersion", max_length=16)] = "原片",
    file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[TeardownYouyouSubmitOut]:
    limits = get_limits()
    with tempfile.TemporaryDirectory(prefix="teardown-youyou-relay-") as folder:
        path = Path(folder) / "original.mp4"
        if upload_id:
            clean_name, _, _, _ = await uploads.download_to_temp(actor, upload_id, path)
        else:
            clean_name, _ = upload_meta(request, file_name or quote("original.mp4"))
            await save_upload_stream(request, path, max_bytes=limits.youyou_max_bytes)
        try:
            data = await service.attach_relay_video(
                actor,
                item_id,
                local_path=path,
                file_name=clean_name,
                video_id=video_id,
                detail_url=detail_url,
                batch_id=batch_id,
                lease=lease,
                source_version=source_version or "原片",
            )
        except BaseException:
            if upload_id:
                await uploads.release_claim(actor, upload_id)
            raise
    if upload_id:
        await uploads.mark_consumed(actor, upload_id)
    return ApiResponse.ok(data)


@router.get("/capture/templates", summary="采集扩展可用的拆解模板列表")
async def list_capture_templates(
    session: SessionDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownCaptureTemplatesOut]:
    rows = list(
        await session.scalars(
            select(TeardownTemplate).order_by(
                TeardownTemplate.created_at.asc(), TeardownTemplate.id.asc()
            )
        )
    )
    return ApiResponse.ok(
        TeardownCaptureTemplatesOut(
            items=[
                TeardownCaptureTemplateOut(id=row.id, name=row.name or "未命名模板")
                for row in rows
            ]
        )
    )
