"""混剪依赖装配。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from api.deps import SessionDep, require
from core.context import CurrentUser
from modules.mixcut.orders import MixcutOrderService
from modules.mixcut.service import MixcutAssetService


def get_mixcut_service(session: SessionDep) -> MixcutAssetService:
    return MixcutAssetService(session)


MixcutAssetServiceDep = Annotated[MixcutAssetService, Depends(get_mixcut_service)]
MixcutAssetReadDep = Annotated[CurrentUser, Depends(require("mixcut:asset:read"))]
MixcutAssetManageDep = Annotated[CurrentUser, Depends(require("mixcut:asset:manage"))]
MixcutTaxonomyManageDep = Annotated[CurrentUser, Depends(require("mixcut:taxonomy:manage"))]
MixcutFrameworkReadDep = Annotated[CurrentUser, Depends(require("mixcut:framework:read"))]
MixcutFrameworkWriteDep = Annotated[CurrentUser, Depends(require("mixcut:framework:write"))]
MixcutFrameworkWriteAnyDep = Annotated[
    CurrentUser,
    Depends(
        require(
            "mixcut:framework:write",
            "mixcut:framework:manage:any",
            mode="any",
        )
    ),
]


def get_mixcut_order_service(session: SessionDep) -> MixcutOrderService:
    return MixcutOrderService(session)


MixcutOrderServiceDep = Annotated[MixcutOrderService, Depends(get_mixcut_order_service)]
MixcutOrderCreateDep = Annotated[CurrentUser, Depends(require("mixcut:order:create"))]
MixcutOrderReadDep = Annotated[CurrentUser, Depends(require("mixcut:order:read"))]
MixcutOrderUpdateDep = Annotated[CurrentUser, Depends(require("mixcut:order:update"))]
MixcutReviewDep = Annotated[CurrentUser, Depends(require("mixcut:review"))]
