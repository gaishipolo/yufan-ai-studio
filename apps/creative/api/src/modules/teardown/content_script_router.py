"""创意脚本（V9.2 04）接口：/api/v1/teardown/content-scripts/*

- GET    /content-scripts                               列表（全部 / 我的、标题搜索、分页）
- POST   /content-scripts                               新建脚本（生成 v1 版本快照）
- GET    /content-scripts/{id}                          详情（当前版本 + 版本历史）
- POST   /content-scripts/{id}/versions                 保存新版本（每次保存新增版本，旧版本只读）
- GET    /content-scripts/{id}/versions/{version_id}    某版本快照

路径用 `content-scripts` 而不是 `scripts`：`/teardown/scripts` 是翻拍片单的旧接口。
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.content_script_schema import (
    ContentScriptCreateIn,
    ContentScriptDetailOut,
    ContentScriptListOut,
    ContentScriptVersionCreateIn,
    ContentScriptVersionOut,
)
from modules.teardown.content_script_service import (
    create_script,
    get_script_detail,
    get_script_version,
    list_scripts,
    save_script_version,
)

router = APIRouter(tags=["创意拆解·创意脚本"])

ScriptReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
ScriptWriteDep = Annotated[CurrentUser, Depends(require("teardown:script_write"))]


@router.get("/content-scripts", summary="创意脚本列表（全部 / 我的、标题搜索）")
async def list_content_scripts(
    session: SessionDep,
    actor: ScriptReadDep,
    scope: Annotated[Literal["all", "mine"], Query(description="全部 / 我的")] = "all",
    q: Annotated[str, Query(max_length=80, description="搜标题")] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[ContentScriptListOut]:
    return ApiResponse.ok(
        await list_scripts(
            session, actor, scope=scope, q=q, page=page, page_size=page_size
        )
    )


@router.post(
    "/content-scripts",
    status_code=201,
    summary="新建创意脚本（生成 v1 版本）",
    dependencies=[Depends(rate_limit("teardown.content_script.write", limit=60))],
)
async def create_content_script(
    payload: ContentScriptCreateIn,
    session: SessionDep,
    actor: ScriptWriteDep,
) -> ApiResponse[ContentScriptDetailOut]:
    return ApiResponse.ok(await create_script(session, actor, payload))


@router.get("/content-scripts/{script_id}", summary="创意脚本详情（当前版本 + 版本历史）")
async def get_content_script(
    script_id: str,
    session: SessionDep,
    actor: ScriptReadDep,
) -> ApiResponse[ContentScriptDetailOut]:
    return ApiResponse.ok(await get_script_detail(session, script_id))


@router.post(
    "/content-scripts/{script_id}/versions",
    status_code=201,
    summary="保存新版本（旧版本只读）",
    dependencies=[Depends(rate_limit("teardown.content_script.write", limit=120))],
)
async def create_content_script_version(
    script_id: str,
    payload: ContentScriptVersionCreateIn,
    session: SessionDep,
    actor: ScriptWriteDep,
) -> ApiResponse[ContentScriptDetailOut]:
    return ApiResponse.ok(
        await save_script_version(session, actor, script_id, payload)
    )


@router.get(
    "/content-scripts/{script_id}/versions/{version_id}",
    summary="创意脚本版本快照",
)
async def get_content_script_version(
    script_id: str,
    version_id: str,
    session: SessionDep,
    actor: ScriptReadDep,
) -> ApiResponse[ContentScriptVersionOut]:
    return ApiResponse.ok(await get_script_version(session, script_id, version_id))
