"""浏览器采集插件接口：设备配对/授权与采集条目入库。

设备凭证是扩展本地生成的 64 位十六进制密钥（请求头 `Authorization: Bearer <设备密钥>`）；
服务端只保存它的 SHA-256 指纹，不存明文。配对申请是唯一匿名写接口，按客户端 IP 限流。
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.authn import resolve_principal
from api.deps import (
    BEARER_SCHEME,
    SessionDep,
    rate_limit,
    rate_limit_by_ip,
    rate_limit_by_subject,
    require,
)
from core.context import CurrentUser
from core.exceptions import Forbidden, Unauthorized
from core.response import ApiResponse
from db.base import utcnow
from modules.teardown.capture import fingerprint_for_key, is_valid_device_key
from modules.teardown.models import TeardownCaptureDevice
from modules.teardown.multipart import TeardownUploadService
from modules.teardown.schema import (
    CreativeItemOut,
    OkOut,
    TeardownCaptureDeviceOut,
    TeardownCaptureItemIn,
    TeardownCaptureMeOut,
    TeardownCaptureOptionsOut,
    TeardownCaptureRequestCreatedOut,
    TeardownCaptureRequestIn,
    TeardownCaptureRequestOut,
)
from modules.teardown.service import TeardownService
from modules.teardown.uploads import save_upload_stream, upload_meta

router = APIRouter(prefix="/capture")


def get_capture_service(session: SessionDep) -> TeardownService:
    return TeardownService(session)


CaptureServiceDep = Annotated[TeardownService, Depends(get_capture_service)]
CaptureManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]


@dataclass(frozen=True, slots=True)
class CaptureDeviceAuth:
    device: TeardownCaptureDevice
    actor: CurrentUser


async def _device_row_or_401(
    credentials: HTTPAuthorizationCredentials | None, session: AsyncSession
) -> TeardownCaptureDevice:
    if credentials is None or (credentials.scheme or "").lower() != "bearer":
        raise Unauthorized("请先在采集扩展里连接设备")
    token = (credentials.credentials or "").strip()
    if not is_valid_device_key(token):
        raise Unauthorized("采集设备凭证无效，请在扩展里重新连接")
    fingerprint = fingerprint_for_key(token)
    row = await session.scalar(
        select(TeardownCaptureDevice).where(TeardownCaptureDevice.fingerprint == fingerprint)
    )
    if row is None:
        raise Unauthorized("采集设备未登记，请在扩展里重新连接")
    return row


async def get_capture_device_any(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER_SCHEME)] = None,
) -> TeardownCaptureDevice:
    """按设备密钥找设备行（允许待授权/已撤销，供 /me 轮询状态）。"""
    return await _device_row_or_401(credentials, session)


async def require_capture_device(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER_SCHEME)] = None,
) -> CaptureDeviceAuth:
    """已授权设备：校验状态、绑定账号实时权限，并刷新最近使用时间。"""
    row = await _device_row_or_401(credentials, session)
    if row.status == "pending":
        if row.expires_at is not None:
            expires = row.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            if expires <= utcnow():
                raise Unauthorized("采集设备授权已过期，请在扩展里重新发起连接")
        raise Unauthorized("采集设备尚未授权，请在创意库的采集设备里批准")
    if row.status == "revoked":
        raise Unauthorized("采集设备已被撤销，请在扩展里重置设备后重新连接")
    if row.status != "approved":
        raise Unauthorized("采集设备状态异常，请在扩展里重新连接")
    claimed = CurrentUser(id=row.owner_id, name="", roles=(), permissions=frozenset())
    actor = await resolve_principal(claimed, session)
    if actor is None:
        raise Unauthorized("采集设备所属账号已失效")
    if not actor.has("teardown:manage"):
        raise Forbidden("采集设备所属账号没有创意库管理权限")
    row.last_used_at = utcnow()
    await session.commit()
    await session.refresh(row)
    return CaptureDeviceAuth(device=row, actor=actor)


CaptureAnyDep = Annotated[TeardownCaptureDevice, Depends(get_capture_device_any)]
CaptureAuthDep = Annotated[CaptureDeviceAuth, Depends(require_capture_device)]


def _device_token_subject(credentials: HTTPAuthorizationCredentials | None) -> str:
    """设备凭证的限流主体：密钥有效时用其 SHA-256 指纹，否则回落到客户端 IP。"""
    if credentials is None or (credentials.scheme or "").lower() != "bearer":
        return ""
    token = (credentials.credentials or "").strip()
    return fingerprint_for_key(token) if is_valid_device_key(token) else ""


@router.post(
    "/devices/requests",
    status_code=201,
    summary="发起采集设备配对申请（扩展未登录可调）",
    dependencies=[Depends(rate_limit_by_ip("teardown.capture.pair", limit=12, window=60.0))],
)
async def create_capture_device_request(
    payload: TeardownCaptureRequestIn,
    service: CaptureServiceDep,
) -> ApiResponse[TeardownCaptureRequestCreatedOut]:
    return ApiResponse.ok(
        await service.create_capture_request(
            fingerprint=payload.fingerprint, name=payload.name, browser=payload.browser
        )
    )


@router.get("/devices/requests/{request_id}", summary="查看采集设备配对申请")
async def get_capture_device_request(
    request_id: str,
    service: CaptureServiceDep,
    _actor: CaptureManageDep,
) -> ApiResponse[TeardownCaptureRequestOut]:
    return ApiResponse.ok(await service.get_capture_request(request_id))


@router.post(
    "/devices/requests/{request_id}/approve",
    summary="批准采集设备配对申请",
    dependencies=[Depends(rate_limit("teardown.capture.approve", limit=30))],
)
async def approve_capture_device_request(
    request_id: str,
    service: CaptureServiceDep,
    actor: CaptureManageDep,
) -> ApiResponse[TeardownCaptureDeviceOut]:
    return ApiResponse.ok(await service.approve_capture_request(actor, request_id))


@router.post(
    "/devices/requests/{request_id}/reject",
    summary="拒绝采集设备配对申请",
    dependencies=[Depends(rate_limit("teardown.capture.reject", limit=30))],
)
async def reject_capture_device_request(
    request_id: str,
    service: CaptureServiceDep,
    _actor: CaptureManageDep,
) -> ApiResponse[OkOut]:
    await service.reject_capture_request(request_id)
    return ApiResponse.ok(OkOut())


@router.get("/devices", summary="已配对的采集设备列表")
async def list_capture_devices(
    service: CaptureServiceDep,
    actor: CaptureManageDep,
) -> ApiResponse[list[TeardownCaptureDeviceOut]]:
    return ApiResponse.ok(await service.list_capture_devices(actor))


@router.delete(
    "/devices/{device_id}",
    summary="撤销采集设备（立即失效）",
    dependencies=[Depends(rate_limit("teardown.capture.revoke", limit=30))],
)
async def revoke_capture_device(
    device_id: str,
    service: CaptureServiceDep,
    actor: CaptureManageDep,
) -> ApiResponse[TeardownCaptureDeviceOut]:
    return ApiResponse.ok(await service.revoke_capture_device(actor, device_id))


@router.get("/me", summary="采集设备自检/配对状态轮询")
async def capture_me(
    service: CaptureServiceDep,
    device: CaptureAnyDep,
) -> ApiResponse[TeardownCaptureMeOut]:
    return ApiResponse.ok(service.capture_me(device))


@router.get("/options", summary="采集时可选的归一化产品与竞品")
async def capture_options(
    service: CaptureServiceDep,
    _auth: CaptureAuthDep,
) -> ApiResponse[TeardownCaptureOptionsOut]:
    return ApiResponse.ok(await service.get_capture_options())


@router.post(
    "/items",
    summary="登记一条浏览器采集的视频元数据（已授权设备）",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.capture.items", _device_token_subject, limit=60
            )
        )
    ],
)
async def create_capture_item(
    payload: TeardownCaptureItemIn,
    service: CaptureServiceDep,
    auth: CaptureAuthDep,
) -> ApiResponse[CreativeItemOut]:
    return ApiResponse.ok(await service.create_capture_item(auth.actor, auth.device, payload))


@router.post(
    "/items/{item_id}/source",
    summary="上传浏览器采集到的视频文件（已授权设备）",
    dependencies=[
        Depends(
            rate_limit_by_subject(
                "teardown.capture.upload", _device_token_subject, limit=10
            )
        )
    ],
)
async def upload_capture_source(
    item_id: str,
    request: Request,
    service: CaptureServiceDep,
    auth: CaptureAuthDep,
    upload_id: Annotated[str, Query(alias="uploadId", max_length=32)] = "",
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[CreativeItemOut]:
    uploads = TeardownUploadService(service.session)
    file_name, content_type = upload_meta(request, x_file_name)
    with tempfile.TemporaryDirectory(prefix="teardown-capture-") as folder:
        path = Path(folder) / "upload.bin"
        if upload_id:
            file_name, content_type, _, _ = await uploads.download_to_temp(
                auth.actor, upload_id, path
            )
        else:
            await save_upload_stream(request, path)
        data = await service.backfill_item_source(
            auth.actor,
            item_id,
            local_path=path,
            file_name=file_name,
            title="",
            content_type=content_type,
        )
    if upload_id:
        await uploads.mark_consumed(auth.actor, upload_id)
    return ApiResponse.ok(data)
