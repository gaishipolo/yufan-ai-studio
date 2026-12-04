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
#: 素材分类**测试**属于 LLM 配置页的调试能力，用现有配置写权限控制；
#: 生产分类的 `mixcut:asset:classify` 尚未实现，测试不占用也不依赖它。
MixcutClassifyTestDep = Annotated[
    CurrentUser, Depends(require("llm_config:write"))
]
#: 生产分类配置属于 LLM 配置页：读沿用配置读权限，写沿用配置写权限。
MixcutClassifySettingsReadDep = Annotated[
    CurrentUser, Depends(require("llm_config:read"))
]
MixcutClassifySettingsWriteDep = Annotated[
    CurrentUser, Depends(require("llm_config:write"))
]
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
