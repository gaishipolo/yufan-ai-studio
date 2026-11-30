"""混剪路由：状态 + 剪辑素材库。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse

from api.deps import PageDep, rate_limit
from core.ports.reviewer_directory import get_reviewer_directory
from core.response import ApiResponse, Page
from db.session import get_session_factory
from infra import get_storage
from modules.mixcut.dependencies import (
    MixcutAssetManageDep,
    MixcutAssetReadDep,
    MixcutFrameworkReadDep,
    MixcutFrameworkWriteDep,
    MixcutOrderCreateDep,
    MixcutOrderReadDep,
    MixcutOrderServiceDep,
    MixcutOrderUpdateDep,
    MixcutReadDep,
    MixcutReviewDep,
    MixcutServiceDep,
    MixcutTaxonomyManageDep,
)
from modules.mixcut.frameworks import (
    MixcutFrameworkIn,
    MixcutFrameworkOut,
    MixcutFrameworkPatchIn,
)
from modules.mixcut.schema import (
    MixcutAssetOut,
    MixcutAssetPatchIn,
    MixcutAssetRemovedOut,
    MixcutAssetsAddedOut,
    MixcutAssetsIn,
    MixcutBulkIn,
    MixcutBulkOut,
    MixcutCategoryOut,
    MixcutEstimateIn,
    MixcutEstimateOut,
    MixcutOrderIn,
    MixcutOrderOut,
    MixcutOrderPatchIn,
    MixcutReviewBatchOut,
    MixcutReviewerOut,
    MixcutReviewIn,
    MixcutStatusOut,
    MixcutTagOut,
    MixcutTaxonomyNameIn,
    MixcutTaxonomyOut,
    MixcutTaxonomyPatchIn,
)

router = APIRouter(
    prefix="/mixcut",
    tags=["混剪"],
    dependencies=[Depends(rate_limit("mixcut.api", limit=120))],
)


@router.get("", summary="混剪工作台状态")
async def mixcut_status(actor: MixcutReadDep) -> ApiResponse[MixcutStatusOut]:
    return ApiResponse.ok(MixcutStatusOut(ready=True))


@router.post("/orders/estimate", summary="预估能出几条")
async def estimate_order(
    payload: MixcutEstimateIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[MixcutEstimateOut]:
    return ApiResponse.ok(
        await service.estimate(
            actor,
            framework_id=payload.framework_id,
            config=payload.config,
            cut_count=payload.cut_count,
            scope_asset_ids=payload.scope_asset_ids,
            preview_seed=payload.preview_seed,
        )
    )


@router.post("/orders", status_code=status.HTTP_201_CREATED, summary="创建混剪工单")
async def create_order(
    payload: MixcutOrderIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(
        await service.create(
            actor,
            title=payload.title,
            framework_id=payload.framework_id,
            config=payload.config,
            cut_count=payload.cut_count,
            scope_asset_ids=payload.scope_asset_ids,
            preview_seed=payload.preview_seed,
            reviewer_id=payload.reviewer_id,
        )
    )


@router.get("/orders", summary="我的混剪工单")
async def list_orders(
    service: MixcutOrderServiceDep,
    actor: MixcutOrderReadDep,
) -> ApiResponse[list[MixcutOrderOut]]:
    return ApiResponse.ok(await service.list(actor))


@router.get("/orders/{order_id}", summary="混剪工单详情")
async def get_order(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderReadDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(await service.get(actor, order_id))


@router.patch("/orders/{order_id}", summary="编辑草稿")
async def update_draft(
    order_id: str,
    payload: MixcutOrderPatchIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderUpdateDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(
        await service.update_draft(
            actor,
            order_id,
            title=payload.title,
            config=payload.config,
            cut_count=payload.cut_count,
            scope_asset_ids=payload.scope_asset_ids,
            reviewer_id=payload.reviewer_id,
        )
    )


@router.post("/orders/{order_id}/submit", summary="提交工单开始渲染")
async def submit_order(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderUpdateDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(await service.submit(actor, order_id))


@router.post("/cuts/{cut_id}/retry", summary="重试失败的片子")
async def retry_cut(
    cut_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderUpdateDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(await service.retry_cut(actor, cut_id))


@router.post("/orders/{order_id}/cancel", summary="取消工单")
async def cancel_order(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderUpdateDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(await service.cancel(actor, order_id))


@router.get("/renders/{render_id}/video", summary="播放临时成片")
async def render_video(
    render_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderReadDep,
) -> StreamingResponse:
    key = await service.video_key(actor, render_id)
    return StreamingResponse(get_storage().iter_chunks(key), media_type="video/mp4")


@router.get("/review/orders", summary="待审工单")
async def review_orders(
    service: MixcutOrderServiceDep,
    actor: MixcutReviewDep,
) -> ApiResponse[list[MixcutOrderOut]]:
    return ApiResponse.ok(await service.review_orders(actor))


@router.post("/cuts/{cut_id}/review", summary="审核一条成片")
async def review_cut(
    cut_id: str,
    payload: MixcutReviewIn,
    service: MixcutOrderServiceDep,
    actor: MixcutReviewDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(
        await service.review_cut(
            actor,
            cut_id,
            decision=payload.decision,
            reason=payload.reason,
            on_reject=payload.on_reject,
        )
    )


@router.post("/orders/{order_id}/review/approve-all", summary="批量通过")
async def approve_all(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutReviewDep,
) -> ApiResponse[MixcutReviewBatchOut]:
    return ApiResponse.ok(await service.approve_all(actor, order_id))


@router.get("/reviewers", summary="可选审片人")
async def list_reviewers(
    actor: MixcutOrderCreateDep,
) -> ApiResponse[list[MixcutReviewerOut]]:
    directory = get_reviewer_directory()
    if directory is None:
        return ApiResponse.ok([])
    async with get_session_factory()() as session:
        rows = await directory.reviewers(session, "mixcut:review")
    return ApiResponse.ok([MixcutReviewerOut(id=row.id, name=row.name) for row in rows])


@router.get("/frameworks", summary="我的框架")
async def list_frameworks(
    service: MixcutServiceDep,
    actor: MixcutFrameworkReadDep,
) -> ApiResponse[list[MixcutFrameworkOut]]:
    return ApiResponse.ok(await service.list_frameworks(actor))


@router.post("/frameworks", status_code=status.HTTP_201_CREATED, summary="新建框架")
async def create_framework(
    payload: MixcutFrameworkIn,
    service: MixcutServiceDep,
    actor: MixcutFrameworkWriteDep,
) -> ApiResponse[MixcutFrameworkOut]:
    return ApiResponse.ok(
        await service.create_framework(actor, name=payload.name, config=payload.config)
    )


@router.get("/frameworks/{framework_id}", summary="框架详情")
async def get_framework(
    framework_id: str,
    service: MixcutServiceDep,
    actor: MixcutFrameworkReadDep,
) -> ApiResponse[MixcutFrameworkOut]:
    return ApiResponse.ok(await service.get_framework(framework_id, actor))


@router.patch("/frameworks/{framework_id}", summary="编辑框架")
async def update_framework(
    framework_id: str,
    payload: MixcutFrameworkPatchIn,
    service: MixcutServiceDep,
    actor: MixcutFrameworkWriteDep,
) -> ApiResponse[MixcutFrameworkOut]:
    return ApiResponse.ok(
        await service.update_framework(
            framework_id, actor, name=payload.name, config=payload.config
        )
    )


@router.delete("/frameworks/{framework_id}", summary="删除框架")
async def delete_framework(
    framework_id: str,
    service: MixcutServiceDep,
    actor: MixcutFrameworkWriteDep,
) -> ApiResponse[dict[str, bool]]:
    await service.delete_framework(framework_id, actor)
    return ApiResponse.ok({"removed": True})


@router.get("/taxonomy", summary="类别与标签")
async def taxonomy(
    service: MixcutServiceDep,
    actor: MixcutAssetReadDep,
) -> ApiResponse[MixcutTaxonomyOut]:
    return ApiResponse.ok(await service.taxonomy())


@router.get("/assets", summary="剪辑素材列表")
async def list_assets(
    service: MixcutServiceDep,
    actor: MixcutAssetReadDep,
    page: PageDep,
    category_id: Annotated[str | None, Query(alias="categoryId")] = None,
    tag_ids: Annotated[list[str] | None, Query(alias="tagIds")] = None,
    keyword: Annotated[str | None, Query(alias="q")] = None,
    invalid: Annotated[bool | None, Query()] = None,
) -> ApiResponse[Page[MixcutAssetOut]]:
    return ApiResponse.ok(
        await service.list_assets(
            category_id=category_id,
            tag_ids=tag_ids or [],
            keyword=keyword,
            invalid=invalid,
            params=page,
        )
    )


@router.post("/categories", status_code=status.HTTP_201_CREATED, summary="新增类别")
async def create_category(
    payload: MixcutTaxonomyNameIn,
    service: MixcutServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutCategoryOut]:
    return ApiResponse.ok(
        await service.create_category(name=payload.name, sort_order=payload.sort_order)
    )


@router.patch("/categories/{category_id}", summary="改类别")
async def update_category(
    category_id: str,
    payload: MixcutTaxonomyPatchIn,
    service: MixcutServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutCategoryOut]:
    return ApiResponse.ok(
        await service.update_category(category_id, name=payload.name, sort_order=payload.sort_order)
    )


@router.delete("/categories/{category_id}", summary="删除类别")
async def delete_category(
    category_id: str,
    service: MixcutServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[dict[str, bool]]:
    await service.delete_category(category_id)
    return ApiResponse.ok({"removed": True})


@router.post("/tags", status_code=status.HTTP_201_CREATED, summary="新增标签")
async def create_tag(
    payload: MixcutTaxonomyNameIn,
    service: MixcutServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutTagOut]:
    return ApiResponse.ok(
        await service.create_tag(name=payload.name, sort_order=payload.sort_order)
    )


@router.patch("/tags/{tag_id}", summary="改标签")
async def update_tag(
    tag_id: str,
    payload: MixcutTaxonomyPatchIn,
    service: MixcutServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutTagOut]:
    return ApiResponse.ok(
        await service.update_tag(tag_id, name=payload.name, sort_order=payload.sort_order)
    )


@router.delete("/tags/{tag_id}", summary="删除标签")
async def delete_tag(
    tag_id: str,
    service: MixcutServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[dict[str, bool]]:
    await service.delete_tag(tag_id)
    return ApiResponse.ok({"removed": True})


@router.post("/assets/bulk", summary="批量整理素材")
async def bulk_assets(
    payload: MixcutBulkIn,
    service: MixcutServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutBulkOut]:
    return ApiResponse.ok(
        await service.bulk_assets(
            payload.library_asset_ids,
            action=payload.action,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
        )
    )


@router.post(
    "/assets",
    status_code=status.HTTP_201_CREATED,
    summary="从素材库加入剪辑库",
)
async def add_assets(
    payload: MixcutAssetsIn,
    service: MixcutServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetsAddedOut]:
    return ApiResponse.ok(
        await service.add_assets(
            actor,
            library_asset_ids=payload.library_asset_ids,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
        )
    )


@router.patch("/assets/{library_asset_id}", summary="改类别或标签")
async def patch_asset(
    library_asset_id: str,
    payload: MixcutAssetPatchIn,
    service: MixcutServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetOut]:
    return ApiResponse.ok(
        await service.patch_asset(
            library_asset_id,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
        )
    )


@router.delete("/assets/{library_asset_id}", summary="移出剪辑库")
async def remove_asset(
    library_asset_id: str,
    service: MixcutServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetRemovedOut]:
    await service.remove_asset(library_asset_id)
    return ApiResponse.ok(MixcutAssetRemovedOut(removed=True))
