"""脚本库（编导成稿）接口：/api/v1/teardown/creative-scripts/*

- GET    /creative-scripts                    列表（需改优先；筛选 / 搜索 / 效果排序）
- POST   /creative-scripts                    新建脚本（草稿）
- GET    /creative-scripts/{id}               详情（含关联成片清单与脚本级效果）
- PUT    /creative-scripts/{id}               保存标题 / 分类 / 分镜 / 引用（仅作者）
- POST   /creative-scripts/{id}/copy          复制改写为新草稿
- POST   /creative-scripts/{id}/videos        关联成片（柚柚兔 videoId）
- DELETE /creative-scripts/{id}/videos/{vid}  解除关联

路径用 `creative-scripts` 而不是 `scripts`：`/teardown/scripts` 是翻拍片单的
片段复刻脚本（`teardown_scripts` 表），两者不是一回事。
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.response import ApiResponse
from modules.teardown.script_assemble import assemble_script
from modules.teardown.script_comparison import compare_script_opening
from modules.teardown.script_duplicate import check_duplicates
from modules.teardown.script_library import (
    copy_script,
    create_script,
    create_task,
    get_script,
    link_videos,
    list_scripts,
    review_script,
    submit_script,
    unlink_video,
    update_script,
    update_task,
)
from modules.teardown.script_library_schema import (
    CreativeScriptAssembleIn,
    CreativeScriptCopyIn,
    CreativeScriptCreateIn,
    CreativeScriptDetailOut,
    CreativeScriptListOut,
    CreativeScriptOut,
    CreativeScriptUpdateIn,
    CreativeScriptVideoIn,
    DuplicateCheckIn,
    DuplicateCheckOut,
    ScriptComparisonOut,
    ScriptReviewIn,
    ScriptTaskCreateIn,
    ScriptTaskUpdateIn,
)

router = APIRouter(tags=["创意拆解·脚本库"])

ScriptReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
ScriptAnalyzeDep = Annotated[CurrentUser, Depends(require("teardown:analyze"))]
ScriptManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]

OptStartDate = Annotated[
    str | None,
    Query(alias="startDate", description="统计开始日期 YYYY-MM-DD（默认最近 30 天）"),
]
OptEndDate = Annotated[
    str | None,
    Query(alias="endDate", description="统计结束日期 YYYY-MM-DD（默认最近 30 天）"),
]


@router.get("/creative-scripts", summary="脚本库列表（需改优先 / 筛选 / 搜索 / 效果排序）")
async def list_creative_scripts(
    session: SessionDep,
    actor: ScriptReadDep,
    status: Annotated[
        str,
        Query(max_length=20, description="草稿 / 待审 / 需改 / 通过（不传 = 全部）"),
    ] = "",
    scope: Annotated[Literal["all", "mine"], Query(description="全部 / 我的")] = "all",
    has_videos: Annotated[bool | None, Query(alias="hasVideos", description="有无关联成片")] = None,
    q: Annotated[str, Query(max_length=80, description="搜标题或台词")] = "",
    sort: Annotated[
        Literal["fix", "time", "cost", "rate3s", "rate5s", "rate10s"],
        Query(
            description=(
                "fix=需改优先（默认）/ time=最近更新 / cost=消耗 / "
                "rate3s|5s|10s=前链路播放率（ROI 不参与排序）"
            )
        ),
    ] = "fix",
    start_date: OptStartDate = None,
    end_date: OptEndDate = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> ApiResponse[CreativeScriptListOut]:
    return ApiResponse.ok(
        await list_scripts(
            session,
            actor,
            status=status,
            scope=scope,
            has_videos=has_videos,
            q=q,
            sort=sort,
            start_date=start_date,
            end_date=end_date,
            page=page,
            page_size=page_size,
        )
    )


@router.post(
    "/creative-scripts",
    status_code=201,
    summary="新建脚本（草稿）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=60))],
)
async def create_creative_script(
    payload: CreativeScriptCreateIn,
    session: SessionDep,
    actor: ScriptAnalyzeDep,
) -> ApiResponse[CreativeScriptOut]:
    return ApiResponse.ok(await create_script(session, actor, payload))


@router.get("/creative-scripts/{script_id}", summary="脚本详情（含关联成片与脚本级效果）")
async def get_creative_script(
    script_id: str,
    session: SessionDep,
    actor: ScriptReadDep,
    start_date: OptStartDate = None,
    end_date: OptEndDate = None,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(
        await get_script(
            session, actor, script_id, start_date=start_date, end_date=end_date
        )
    )


@router.put(
    "/creative-scripts/{script_id}",
    summary="保存脚本（标题 / 分类 / 分镜 / 引用，仅作者）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=120))],
)
async def update_creative_script(
    script_id: str,
    payload: CreativeScriptUpdateIn,
    session: SessionDep,
    actor: ScriptManageDep,
) -> ApiResponse[CreativeScriptOut]:
    return ApiResponse.ok(await update_script(session, actor, script_id, payload))


@router.post(
    "/creative-scripts/{script_id}/copy",
    status_code=201,
    summary="复制改写为新草稿",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=60))],
)
async def copy_creative_script(
    script_id: str,
    payload: CreativeScriptCopyIn,
    session: SessionDep,
    actor: ScriptAnalyzeDep,
) -> ApiResponse[CreativeScriptOut]:
    return ApiResponse.ok(
        await copy_script(session, actor, script_id, title=payload.title)
    )


@router.post(
    "/creative-scripts/{script_id}/submit",
    summary="提交审核（作者；草稿 / 需改 → 待审）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=60))],
)
async def submit_creative_script(
    script_id: str,
    session: SessionDep,
    actor: ScriptAnalyzeDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await submit_script(session, actor, script_id))


@router.post(
    "/creative-scripts/{script_id}/review",
    summary="审核（通过 / 退回修改，可带分镜行批注）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=120))],
)
async def review_creative_script(
    script_id: str,
    payload: ScriptReviewIn,
    session: SessionDep,
    actor: ScriptManageDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await review_script(session, actor, script_id, payload))


@router.post(
    "/creative-scripts/duplicate-check",
    summary="实时查重：台词与库内脚本分镜 / 拆解报告句子比相似（字符二元组 Jaccard ≥ 0.45）",
    dependencies=[Depends(rate_limit("teardown.creative_script.duplicate_check", limit=120))],
)
async def duplicate_check_creative_script(
    payload: DuplicateCheckIn,
    session: SessionDep,
    actor: ScriptReadDep,
) -> ApiResponse[DuplicateCheckOut]:
    return ApiResponse.ok(await check_duplicates(session, payload))


@router.post(
    "/creative-scripts/assemble",
    summary="拼装生成：选段落模块 + brief 生成完整脚本草稿（脱敏、语速校验、卡审规则重试一次）",
    status_code=201,
    dependencies=[Depends(rate_limit("teardown.creative_script.assemble", limit=10))],
)
async def assemble_creative_script(
    payload: CreativeScriptAssembleIn,
    session: SessionDep,
    actor: ScriptAnalyzeDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await assemble_script(session, actor, payload))


@router.get(
    "/creative-scripts/{script_id}/comparison",
    summary="同结构对照（我的开头 vs 同结构赢家 + 前 3 秒播放率差值）",
)
async def get_creative_script_comparison(
    script_id: str,
    session: SessionDep,
    actor: ScriptReadDep,
    start_date: OptStartDate = None,
    end_date: OptEndDate = None,
) -> ApiResponse[ScriptComparisonOut]:
    return ApiResponse.ok(
        await compare_script_opening(
            session, script_id, start_date=start_date, end_date=end_date
        )
    )


@router.post(
    "/creative-scripts/{script_id}/tasks",
    summary="派发任务（只有审核通过的脚本可以派发）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=60))],
)
async def create_creative_script_task(
    script_id: str,
    payload: ScriptTaskCreateIn,
    session: SessionDep,
    actor: ScriptManageDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await create_task(session, actor, script_id, payload))


@router.patch(
    "/creative-scripts/{script_id}/tasks/{task_id}",
    summary="更新派发任务（状态 / 截止 / 备注）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=120))],
)
async def update_creative_script_task(
    script_id: str,
    task_id: str,
    payload: ScriptTaskUpdateIn,
    session: SessionDep,
    actor: ScriptManageDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await update_task(session, actor, script_id, task_id, payload))


@router.post(
    "/creative-scripts/{script_id}/videos",
    summary="关联成片（柚柚兔 videoId）",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=120))],
)
async def link_creative_script_videos(
    script_id: str,
    payload: CreativeScriptVideoIn,
    session: SessionDep,
    actor: ScriptManageDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await link_videos(session, actor, script_id, payload.video_ids))


@router.delete(
    "/creative-scripts/{script_id}/videos/{video_id}",
    summary="解除成片关联",
    dependencies=[Depends(rate_limit("teardown.creative_script.write", limit=120))],
)
async def unlink_creative_script_video(
    script_id: str,
    video_id: str,
    session: SessionDep,
    actor: ScriptManageDep,
) -> ApiResponse[CreativeScriptDetailOut]:
    return ApiResponse.ok(await unlink_video(session, actor, script_id, video_id))
