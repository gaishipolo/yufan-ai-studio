"""适配器管理路由（Phase 6.2）：列表 / 安装示例 / 管理员启用 / 运行。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from api.deps import rate_limit, require
from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, NotFound
from core.response import ApiResponse
from modules.teardown import adapters as adapters_mod
from modules.teardown.schema import (
    TeardownAdapterOut,
    TeardownAdapterRunIn,
    TeardownAdapterRunOut,
    TeardownAdapterToggleIn,
)

router = APIRouter(tags=["创意拆解·适配器"])

AdapterReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
#: 适配器启用 / 运行属于管理员级操作（沿用运维侧的 llm_config:write 权限，超管 * 自动通过）
AdapterAdminDep = Annotated[CurrentUser, Depends(require("llm_config:write"))]


def _out(info: adapters_mod.AdapterInfo) -> TeardownAdapterOut:
    return TeardownAdapterOut(
        name=info.name,
        version=info.version,
        kind=info.kind,
        description=info.description,
        enabled=info.enabled,
        ready=info.ready,
        reason=info.reason,
        sha256=info.sha256,
        admin_only=info.admin_only,
        timeout_sec=info.timeout_sec,
        memory_mb=info.memory_mb,
        max_output_bytes=info.max_output_bytes,
    )


@router.get("/adapters", summary="适配器列表与就绪状态（Phase 6.2）")
async def list_adapters(
    actor: AdapterReadDep,
) -> ApiResponse[list[TeardownAdapterOut]]:
    return ApiResponse.ok([_out(info) for info in adapters_mod.list_adapters()])


@router.post(
    "/adapters/samples",
    summary="安装自带示例适配器（structure / vision，默认不启用）",
    dependencies=[Depends(rate_limit("teardown.adapter.samples", limit=10))],
)
async def install_sample_adapters(
    actor: AdapterAdminDep,
) -> ApiResponse[dict[str, list[str]]]:
    created = adapters_mod.seed_sample_adapters()
    return ApiResponse.ok({"created": created})


@router.put(
    "/adapters/{name}/enabled",
    summary="启用 / 停用适配器（仅管理员）",
    dependencies=[Depends(rate_limit("teardown.adapter.toggle", limit=30))],
)
async def set_adapter_enabled(
    name: str,
    payload: TeardownAdapterToggleIn,
    actor: AdapterAdminDep,
) -> ApiResponse[TeardownAdapterOut]:
    try:
        info = adapters_mod.set_adapter_enabled(name, bool(payload.enabled))
    except adapters_mod.AdapterNotFound as exc:
        raise NotFound(str(exc)) from exc
    except adapters_mod.AdapterError as exc:
        raise BadRequest(str(exc)) from exc
    return ApiResponse.ok(_out(info))


@router.post(
    "/adapters/{name}/run",
    summary="运行适配器（校验摘要 / 超时 / 输出结构）",
    dependencies=[Depends(rate_limit("teardown.adapter.run", limit=20))],
)
async def run_adapter_route(
    name: str,
    payload: TeardownAdapterRunIn,
    actor: AdapterAdminDep,
) -> ApiResponse[TeardownAdapterRunOut]:
    try:
        result = await adapters_mod.run_adapter(
            name,
            base=payload.base,
            input_data=payload.input,
            expected_digest=payload.expected_digest,
        )
    except adapters_mod.AdapterNotFound as exc:
        raise NotFound(str(exc)) from exc
    except adapters_mod.AdapterDigestMismatch as exc:
        raise Conflict(str(exc)) from exc
    except adapters_mod.AdapterError as exc:
        raise BadRequest(str(exc)) from exc
    return ApiResponse.ok(TeardownAdapterRunOut.model_validate(result))
