"""分块上传与上限配置接口（Phase 4.3 / 4.5）。

支持登录用户令牌与已配对采集设备密钥（由 auth.TeardownManageActor 解析）：
- GET  /limits                             当前上传 / 拆解 / 柚柚兔原片上限
- POST /uploads/multipart/start            开始或续传（同文件指纹幂等）
- POST /uploads/multipart/{id}/part-urls   取分块预签名地址（直传）或已传状态
- PUT  /uploads/multipart/{id}/parts/{n}   服务器中转上传一块
- POST /uploads/multipart/{id}/fallback    直传 CORS 不可用时切换到中转
- POST /uploads/multipart/{id}/complete    完成并校验大小 / sha256
- POST /uploads/multipart/{id}/abort       取消会话
- GET  /uploads/multipart/{id}             查看会话状态
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from api.deps import SessionDep, rate_limit_by_subject
from core.response import ApiResponse
from modules.teardown.auth import TeardownManageActor, TeardownReadActor, teardown_rate_subject
from modules.teardown.limits import get_limits
from modules.teardown.multipart import TeardownUploadService
from modules.teardown.schema import (
    TeardownLimitsOut,
    TeardownUploadCompleteIn,
    TeardownUploadPartOut,
    TeardownUploadPartUrlIn,
    TeardownUploadPartUrlOut,
    TeardownUploadSessionOut,
    TeardownUploadStartIn,
    TeardownUploadStartOut,
)

router = APIRouter(tags=["创意拆解·分块上传"])


def get_upload_service(session: SessionDep) -> TeardownUploadService:
    return TeardownUploadService(session)


UploadServiceDep = Annotated[TeardownUploadService, Depends(get_upload_service)]


@router.get("/limits", summary="拆解上传 / 时长 / 柚柚兔原片上限配置")
async def get_teardown_limits(actor: TeardownReadActor) -> ApiResponse[TeardownLimitsOut]:
    return ApiResponse.ok(TeardownLimitsOut.model_validate(get_limits().out()))


@router.post(
    "/uploads/multipart/start",
    status_code=201,
    summary="开始或续传分块上传",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.upload_session.start", teardown_rate_subject, limit=30
            )
        )
    ],
)
async def start_multipart_upload(
    payload: TeardownUploadStartIn,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadStartOut]:
    return ApiResponse.ok(await service.start(actor, payload))


@router.post(
    "/uploads/multipart/{session_id}/part-urls",
    summary="取分块预签名地址 / 已传分块",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.upload_session.part_urls", teardown_rate_subject, limit=120
            )
        )
    ],
)
async def get_multipart_part_urls(
    session_id: str,
    payload: TeardownUploadPartUrlIn,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadPartUrlOut]:
    return ApiResponse.ok(await service.part_urls(actor, session_id, payload.part_numbers))


@router.put(
    "/uploads/multipart/{session_id}/parts/{part_number}",
    summary="服务器中转：上传一块",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.upload_session.part", teardown_rate_subject, limit=300
            )
        )
    ],
)
async def put_multipart_relay_part(
    session_id: str,
    part_number: int,
    request: Request,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadPartOut]:
    return ApiResponse.ok(
        await service.put_relay_part(actor, session_id, part_number, request)
    )


@router.post(
    "/uploads/multipart/{session_id}/fallback",
    summary="直传不可用时切换服务器中转",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.upload_session.fallback", teardown_rate_subject, limit=30
            )
        )
    ],
)
async def fallback_multipart_relay(
    session_id: str,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadStartOut]:
    return ApiResponse.ok(await service.fallback_relay(actor, session_id))


@router.post(
    "/uploads/multipart/{session_id}/complete",
    summary="完成分块上传并校验",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.upload_session.complete", teardown_rate_subject, limit=60
            )
        )
    ],
)
async def complete_multipart_upload(
    session_id: str,
    payload: TeardownUploadCompleteIn,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadSessionOut]:
    return ApiResponse.ok(await service.complete(actor, session_id, payload))


@router.post(
    "/uploads/multipart/{session_id}/abort",
    summary="取消分块上传",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.upload_session.abort", teardown_rate_subject, limit=60
            )
        )
    ],
)
async def abort_multipart_upload(
    session_id: str,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadSessionOut]:
    return ApiResponse.ok(await service.abort(actor, session_id))


@router.get("/uploads/multipart/{session_id}", summary="查看分块上传会话")
async def get_multipart_upload(
    session_id: str,
    service: UploadServiceDep,
    actor: TeardownManageActor,
) -> ApiResponse[TeardownUploadSessionOut]:
    return ApiResponse.ok(await service.get(actor, session_id))
