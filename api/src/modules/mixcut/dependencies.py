"""混剪依赖装配。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from api.deps import SessionDep, require
from core.context import CurrentUser
from modules.mixcut.order_summary import MixcutOrderSummaryService
from modules.mixcut.orders import MixcutOrderService
from modules.mixcut.render_errors import MixcutRenderErrorService
from modules.mixcut.service import MixcutAssetService


def get_mixcut_service(session: SessionDep) -> MixcutAssetService:
    return MixcutAssetService(session)


def get_mixcut_order_summary_service(
    session: SessionDep,
) -> MixcutOrderSummaryService:
    return MixcutOrderSummaryService(session)


MixcutOrderSummaryServiceDep = Annotated[
    MixcutOrderSummaryService, Depends(get_mixcut_order_summary_service)
]


def get_mixcut_render_error_service(
    session: SessionDep,
) -> MixcutRenderErrorService:
    return MixcutRenderErrorService(session)


MixcutRenderErrorServiceDep = Annotated[
    MixcutRenderErrorService, Depends(get_mixcut_render_error_service)
]


MixcutAssetServiceDep = Annotated[MixcutAssetService, Depends(get_mixcut_service)]
MixcutAssetReadDep = Annotated[CurrentUser, Depends(require("mixcut:asset:read"))]
MixcutAssetManageDep = Annotated[CurrentUser, Depends(require("mixcut:asset:manage"))]
#: AI 分类的生产权限：发起任务、取消任务、重试失败建议、应用建议都用它。
#: 刻意**不并入** `mixcut:asset:manage`：分类会花真钱调用付费模型，而「管理素材」
#: 是日常整理动作；把两者绑在一起意味着每个能改标签的人都自动获得了花钱的开关。
MixcutClassifyDep = Annotated[CurrentUser, Depends(require("mixcut:asset:classify"))]
#: 读取分类任务与建议：**读或分类任一**即可。
#: 只有读权限的人要看「AI 建议了什么、最后写了什么」是审计需求，不该逼他拿到
#: 花钱的开关；只有分类权限（没有素材读权限）的人刚发起完任务，也必须能打开
#: 自己那一批的结果。反过来，看结果绝不授予发起/取消/重试/应用——那四个动作
#: 仍只认 `MixcutClassifyDep`。
MixcutClassifyReadDep = Annotated[
    CurrentUser,
    Depends(
        require(
            "mixcut:asset:read",
            "mixcut:asset:classify",
            mode="any",
        )
    ),
]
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
#: 运维范围限制（当前只有成片时长上限）：**读框架或建单任一**即可。
#: 两类使用者本来就能通过不同路径看到同一个值（前者编辑配方、后者 estimate），
#: 所以复用既有权限码，不新增权限点。
MixcutLimitsReadDep = Annotated[
    CurrentUser,
    Depends(require("mixcut:framework:read", "mixcut:order:create", mode="any")),
]


def get_mixcut_order_service(session: SessionDep) -> MixcutOrderService:
    return MixcutOrderService(session)


MixcutOrderServiceDep = Annotated[MixcutOrderService, Depends(get_mixcut_order_service)]
MixcutOrderCreateDep = Annotated[CurrentUser, Depends(require("mixcut:order:create"))]
MixcutOrderReadDep = Annotated[CurrentUser, Depends(require("mixcut:order:read"))]
#: 成片视频的读权限：工单读、全局工单读或审片任一都可进门；具体归属
#: （本人 / 全局工单读 / 被指派审片人）由 `MixcutOrderService._require_video_access`
#: 再判。通过后的成片回放读资产库存档，不查资产库逐资产 ACL。
MixcutOrderVideoAccessDep = Annotated[
    CurrentUser,
    Depends(
        require(
            "mixcut:order:read",
            "mixcut:order:read:any",
            "mixcut:review",
            mode="any",
        )
    ),
]

#: 混剪成片库（已通过成片列表）：与成片播放通道同一组代码，能列出的一定能播。
MixcutLibraryReadDep = MixcutOrderVideoAccessDep

#: 混剪素材缩略图：任务中心 / 审片卡片也会展示 picks 原片封面，因此除素材库读权限外，
#: 只要持有任一混剪读入口（工单读 / 全局工单读 / 审片）也可以取缩略图；
#: 视频流仍只给 `mixcut:asset:read`（播放器只在素材页/详情用）。
MixcutThumbnailReadDep = Annotated[
    CurrentUser,
    Depends(
        require(
            "mixcut:asset:read",
            "mixcut:order:read",
            "mixcut:order:read:any",
            "mixcut:review",
            mode="any",
        )
    ),
]
MixcutOrderUpdateDep = Annotated[CurrentUser, Depends(require("mixcut:order:update"))]
MixcutReviewDep = Annotated[CurrentUser, Depends(require("mixcut:review"))]
#: 口播词表只读展示：没有通用 `ops:read`，复用 Ops 页与混剪的既有权限码（任一）。
#: `page:ops` 是页面码不是接口码；这样 Ops 用户与混剪用户都能看，且不新增权限点。
MixcutVoiceoverTermsReadDep = Annotated[
    CurrentUser,
    Depends(
        require(
            "mixcut:framework:read",
            "mixcut:order:create",
            "model_driver:config:read",
            mode="any",
        )
    ),
]
