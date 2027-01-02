"""成片接口（V9.2 06）：/api/v1/teardown/deliverables/*

- GET    /deliverables                    成片列表（可按制作单/脚本筛选 + 分页）
- POST   /deliverables/upload             上传成片文件到现有对象存储
- POST   /deliverables                    回填成片（挂制作单 + 锁定版本，同一 W 多条）
- GET    /deliverables/{id}               成片详情（含 F → W → P → Q → S·v → 对标谱系）
- PATCH  /deliverables/{id}               修改成片回填内容
- GET    /deliverables/{id}/file          读取成片上传文件
"""

from __future__ import annotations

import mimetypes
from typing import Annotated
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import FileResponse, StreamingResponse

from api.deps import SessionDep, StorageDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown import deliverable_service
from modules.teardown.deliverable_schema import (
    DeliverableCreateIn,
    DeliverableDetailOut,
    DeliverableListOut,
    DeliverableUpdateIn,
    DeliverableUploadOut,
)

router = APIRouter(tags=["创意拆解·成片"])

DeliverableReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
DeliverableWriteDep = Annotated[CurrentUser, Depends(require("teardown:produce"))]


@router.get("/deliverables", summary="成片列表（可按制作单/脚本筛选 + 分页）")
async def list_deliverables(
    session: SessionDep,
    actor: DeliverableReadDep,
    work_order_id: Annotated[str, Query(alias="workOrderId", max_length=32)] = "",
    script_id: Annotated[str, Query(alias="scriptId", max_length=32)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[DeliverableListOut]:
    return ApiResponse.ok(
        await deliverable_service.list_deliverables(
            session,
            work_order_id=work_order_id,
            script_id=script_id,
            page=page,
            page_size=page_size,
        )
    )


@router.post(
    "/deliverables/upload",
    summary="上传成片文件到现有存储（原始字节流 + X-File-Name）",
    dependencies=[Depends(rate_limit("teardown.deliverable.upload", limit=60))],
)
async def upload_deliverable_file(
    request: Request,
    storage: StorageDep,
    actor: DeliverableWriteDep,
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[DeliverableUploadOut]:
    data = await request.body()
    file_name = unquote(x_file_name).strip() or "成片文件"
    content_type = request.headers.get("content-type", "")
    return ApiResponse.ok(
        await deliverable_service.upload_file(
            storage,
            file_name=file_name,
            data=data,
            content_type=content_type,
        )
    )


@router.post(
    "/deliverables",
    status_code=201,
    summary="回填成片（挂制作单，链接与上传文件至少填一个）",
    dependencies=[Depends(rate_limit("teardown.deliverable.write", limit=60))],
)
async def create_deliverable(
    payload: DeliverableCreateIn,
    session: SessionDep,
    actor: DeliverableWriteDep,
) -> ApiResponse[DeliverableDetailOut]:
    return ApiResponse.ok(await deliverable_service.create_deliverable(session, actor, payload))


@router.get("/deliverables/{deliverable_id}", summary="成片详情（含谱系）")
async def get_deliverable(
    deliverable_id: str,
    session: SessionDep,
    actor: DeliverableReadDep,
) -> ApiResponse[DeliverableDetailOut]:
    return ApiResponse.ok(await deliverable_service.get_deliverable(session, deliverable_id))


@router.patch(
    "/deliverables/{deliverable_id}",
    summary="修改成片回填内容",
    dependencies=[Depends(rate_limit("teardown.deliverable.update", limit=120))],
)
async def update_deliverable(
    deliverable_id: str,
    payload: DeliverableUpdateIn,
    session: SessionDep,
    actor: DeliverableWriteDep,
) -> ApiResponse[DeliverableDetailOut]:
    return ApiResponse.ok(
        await deliverable_service.update_deliverable(session, actor, deliverable_id, payload)
    )


@router.get("/deliverables/{deliverable_id}/file", summary="读取成片上传文件")
async def get_deliverable_file(
    deliverable_id: str,
    session: SessionDep,
    storage: StorageDep,
    actor: DeliverableReadDep,
):
    key, file_name = await deliverable_service.get_deliverable_file(session, deliverable_id)
    mime = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
    local = storage.local_path(key)
    if local is not None and local.exists():
        return FileResponse(local, media_type=mime, filename=file_name)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"}

    async def _stream():
        async for chunk in storage.iter_chunks(key):
            yield chunk

    return StreamingResponse(_stream(), media_type=mime, headers=headers)
