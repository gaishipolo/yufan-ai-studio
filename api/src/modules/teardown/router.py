"""创意拆解接口：创意库、上传、标签词表、模板与报告。"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, Query, Request

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.response import ApiResponse
from modules.teardown.schema import (
    ClassificationIn,
    CreateReportIn,
    CreativeItemOut,
    OkOut,
    ReportOut,
    ReportTagUpdateIn,
    TagGroupWithTagsOut,
    TemplateOut,
)
from modules.teardown.service import TeardownService

router = APIRouter(prefix="/teardown", tags=["创意拆解"])

MAX_UPLOAD_BYTES = 200 * 1024 * 1024


def get_teardown_service(session: SessionDep) -> TeardownService:
    return TeardownService(session)


TeardownServiceDep = Annotated[TeardownService, Depends(get_teardown_service)]

TeardownReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
TeardownManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]
TeardownAnalyzeDep = Annotated[CurrentUser, Depends(require("teardown:analyze"))]


# ---------------- 创意库 ----------------
@router.get("/creative/items", summary="创意库列表")
async def list_creative_items(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[CreativeItemOut]]:
    return ApiResponse.ok(await service.list_items())


@router.post(
    "/creative/upload",
    status_code=201,
    summary="上传创意视频（原始字节流）",
    dependencies=[Depends(rate_limit("teardown.upload", limit=10))],
)
async def upload_creative(
    request: Request,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
    title: Annotated[str, Query(max_length=120)] = "",
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[CreativeItemOut]:
    file_name = unquote(x_file_name).strip() or "upload.mp4"
    content_type = (request.headers.get("content-type") or "video/mp4").split(";")[
        0
    ].strip() or "video/mp4"
    with tempfile.TemporaryDirectory(prefix="teardown-upload-") as folder:
        path = Path(folder) / "upload.bin"
        total = 0
        with path.open("wb") as handle:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise BadRequest(f"视频文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB 上限")
                await asyncio.to_thread(handle.write, chunk)
        if total == 0:
            raise BadRequest("上传内容为空，请选择视频文件")
        data = await service.register_upload(
            actor, local_path=path, file_name=file_name, title=title, content_type=content_type
        )
    return ApiResponse.ok(data)


@router.get("/creative/items/{item_id}", summary="创意视频详情")
async def get_creative_item(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[CreativeItemOut]:
    return ApiResponse.ok(await service.get_item(item_id))


@router.delete(
    "/creative/items/{item_id}",
    summary="删除创意视频",
    dependencies=[Depends(rate_limit("teardown.delete", limit=30))],
)
async def delete_creative_item(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[OkOut]:
    await service.delete_item(item_id)
    return ApiResponse.ok(OkOut())


@router.put(
    "/creative/items/{item_id}/classification",
    summary="更新创意视频归类",
    dependencies=[Depends(rate_limit("teardown.classify", limit=60))],
)
async def classify_creative_item(
    item_id: str,
    payload: ClassificationIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[CreativeItemOut]:
    return ApiResponse.ok(await service.classify_item(item_id, payload))


# ---------------- 词表 / 模板 ----------------
@router.get("/tag-groups", summary="拆解标签词表（按组）")
async def list_tag_groups(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[TagGroupWithTagsOut]]:
    return ApiResponse.ok(await service.list_tag_groups())


@router.get("/templates", summary="拆解模板列表")
async def list_templates(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[TemplateOut]]:
    return ApiResponse.ok(await service.list_templates())


@router.get("/templates/{template_id}", summary="拆解模板详情")
async def get_template(
    template_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[TemplateOut]:
    return ApiResponse.ok(await service.get_template(template_id))


# ---------------- 报告 ----------------
@router.post(
    "/items/{item_id}/reports",
    status_code=201,
    summary="发起拆解",
    dependencies=[Depends(rate_limit("teardown.analyze", limit=10))],
)
async def create_report(
    item_id: str,
    payload: CreateReportIn,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.create_report(item_id, payload.template_id))


@router.get("/items/{item_id}/reports", summary="某条创意视频的报告列表")
async def list_reports(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[ReportOut]]:
    return ApiResponse.ok(await service.list_reports(item_id))


@router.get("/reports/{report_id}", summary="拆解报告状态与结果")
async def get_report(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.get_report(report_id))


@router.put(
    "/reports/{report_id}/tags",
    summary="修改报告标签（整条 / 逐镜头 / 结构段落）",
    dependencies=[Depends(rate_limit("teardown.tags", limit=60))],
)
async def update_report_tags(
    report_id: str,
    payload: ReportTagUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.update_report_tags(report_id, payload))
