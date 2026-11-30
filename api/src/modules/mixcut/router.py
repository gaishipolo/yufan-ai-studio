"""混剪路由：状态 + 剪辑素材库。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, status

from api.deps import PageDep
from core.response import ApiResponse, Page
from modules.mixcut.dependencies import (
    MixcutAssetManageDep,
    MixcutAssetReadDep,
    MixcutReadDep,
    MixcutServiceDep,
)
from modules.mixcut.schema import (
    MixcutAssetOut,
    MixcutAssetPatchIn,
    MixcutAssetRemovedOut,
    MixcutAssetsAddedOut,
    MixcutAssetsIn,
    MixcutStatusOut,
    MixcutTaxonomyOut,
)

router = APIRouter(prefix="/mixcut", tags=["混剪"])


@router.get("", summary="混剪工作台状态")
async def mixcut_status(actor: MixcutReadDep) -> ApiResponse[MixcutStatusOut]:
    return ApiResponse.ok(MixcutStatusOut(ready=True))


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
) -> ApiResponse[Page[MixcutAssetOut]]:
    return ApiResponse.ok(
        await service.list_assets(
            category_id=category_id,
            tag_ids=tag_ids or [],
            keyword=keyword,
            params=page,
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