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
#: AI 分类的生产权限：发起任务、取消任务、重试失败建议、应用建议都用它。
#: 读取任务与建议不在这里：那是只读回看，用 `mixcut:asset:read`（看结果不等于
#: 能再花钱发起一次）。刻意**不并入** `mixcut:asset:manage`：分类会花真钱调用付费
#: 模型，而「管理素材」是日常整理动作；把两者绑在一起意味着每个能改标签的人都
#: 自动获得了花钱的开关。
MixcutClassifyDep = Annotated[CurrentUser, Depends(require("mixcut:asset:classify"))]
#: 素材分类**测试**属于 LLM 配置页的调试能力，用现有配置写权限控制；
#: 与生产分类的 `mixcut:asset:classify` 分开：调提示词的人不必同时获得生产发起权。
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
