"""混剪路由：状态 + 镜头库。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from api.deps import ActorDep, PageDep, SessionDep, mark_rate_limited, rate_limit
from core.config import settings
from core.response import ApiResponse, Page
from infra import get_storage
from modules.mixcut import classification_tasks
from modules.mixcut.classification import run_classification_test
from modules.mixcut.classification_config import settings_payload
from modules.mixcut.classification_settings import (
    ClassificationSettingsState,
    read_classification_settings,
    save_classification_settings,
)
from modules.mixcut.dependencies import (
    MixcutAssetManageDep,
    MixcutAssetReadDep,
    MixcutAssetServiceDep,
    MixcutClassifyDep,
    MixcutClassifyReadDep,
    MixcutClassifySettingsReadDep,
    MixcutClassifySettingsWriteDep,
    MixcutClassifyTestDep,
    MixcutFrameworkReadDep,
    MixcutFrameworkWriteAnyDep,
    MixcutFrameworkWriteDep,
    MixcutLibraryReadDep,
    MixcutLimitsReadDep,
    MixcutOrderCreateDep,
    MixcutOrderReadDep,
    MixcutOrderServiceDep,
    MixcutOrderSummaryServiceDep,
    MixcutOrderUpdateDep,
    MixcutOrderVideoAccessDep,
    MixcutRenderErrorServiceDep,
    MixcutReviewDep,
    MixcutTaxonomyManageDep,
    MixcutThumbnailReadDep,
    MixcutVoiceoverTermsReadDep,
)
from modules.mixcut.frameworks import (
    MixcutFrameworkIn,
    MixcutFrameworkOut,
    MixcutFrameworkPatchIn,
)
from modules.mixcut.schema import (
    MixcutAssetCopyIn,
    MixcutAssetMoveIn,
    MixcutAssetOut,
    MixcutAssetPatchIn,
    MixcutAssetRemovedOut,
    MixcutAssetsAddedOut,
    MixcutAssetsCopiedOut,
    MixcutAssetsIn,
    MixcutAssetsMovedOut,
    MixcutAssetSummaryOut,
    MixcutBulkIn,
    MixcutBulkOut,
    MixcutCategoryOut,
    MixcutClassificationSettingsIn,
    MixcutClassificationSettingsOut,
    MixcutClassifyApplyIn,
    MixcutClassifyApplyOut,
    MixcutClassifyModelOut,
    MixcutClassifyTaskIn,
    MixcutClassifyTaskOut,
    MixcutClassifyTaskSummaryOut,
    MixcutClassifyTestIn,
    MixcutClassifyTestOut,
    MixcutCutSubtitleOut,
    MixcutCutSubtitleUpdateIn,
    MixcutEstimateIn,
    MixcutEstimateOut,
    MixcutFolderCopyIn,
    MixcutFolderCopyOut,
    MixcutFolderIn,
    MixcutFolderOut,
    MixcutFolderPatchIn,
    MixcutLibraryPageOut,
    MixcutLibrarySort,
    MixcutLimitsOut,
    MixcutOrderIn,
    MixcutOrderOut,
    MixcutOrderPatchIn,
    MixcutOrderPhase,
    MixcutOrderReuseOut,
    MixcutOrderReviewOut,
    MixcutOrderSummaryOut,
    MixcutOrderSummarySort,
    MixcutPoolPreviewIn,
    MixcutPoolPreviewOut,
    MixcutProductIn,
    MixcutProductOut,
    MixcutProductPatchIn,
    MixcutReferencedIdsOut,
    MixcutRemovedOut,
    MixcutRenderErrorOut,
    MixcutReviewBatchOut,
    MixcutReviewerOut,
    MixcutReviewIn,
    MixcutTagCreateIn,
    MixcutTagOut,
    MixcutTaskCenterPageOut,
    MixcutTaxonomyNameIn,
    MixcutTaxonomyOut,
    MixcutTaxonomyPatchIn,
    MixcutVoiceoverPrepareIn,
    MixcutVoiceoverStatusOut,
    MixcutVoiceoverTermOut,
)
from modules.mixcut.scope_config import get_scope_limits
from modules.mixcut.voiceover_terms import VOICEOVER_TERMS

_mixcut_api_limit = rate_limit("mixcut.api", limit=120)
#: 缩略图 / 预览流这类媒体读取单独计额度：一个素材墙一次渲染几十上百张封面，
#: 和普通接口共用一个 120/min 的桶时，一次加载就能把额度打满、后面的封面全部 429。
#: 1200/min 只是基线，运维可通过 `RATE_LIMIT_OVERRIDES={"mixcut.media": ...}` 调。
_mixcut_media_limit = rate_limit("mixcut.media", limit=1200)


async def _mixcut_rate_limit(request: Request, actor: ActorDep) -> None:
    """模块级限流入口：媒体读取走 `mixcut.media`，其余接口走 `mixcut.api`。

    为什么要按路径分流而不是把 router 级依赖拆掉：整个 router 的写接口都靠
    这一条 router 级依赖满足「写接口必须声明限流」的守卫；拆掉要么逐条补、
    要么漏掉。在依赖内部只把媒体读取分到独立桶，守卫看到的仍是 `mixcut.api`。
    """
    path = request.url.path.rstrip("/")
    if path.endswith(("/thumbnail", "/stream", "/video")):
        await _mixcut_media_limit(request, actor)
    else:
        await _mixcut_api_limit(request, actor)


mark_rate_limited(_mixcut_rate_limit, "mixcut.api")

router = APIRouter(
    prefix="/mixcut",
    tags=["混剪"],
    dependencies=[Depends(_mixcut_rate_limit)],
)


@router.get("/limits", summary="混剪范围限制（只读）")
async def get_mixcut_limits(actor: MixcutLimitsReadDep) -> ApiResponse[MixcutLimitsOut]:
    # 每次请求现读访问器：运维改值后下一次调用即生效，不做进程内缓存。
    limits = get_scope_limits()
    return ApiResponse.ok(
        MixcutLimitsOut(cut_max_duration_sec=float(limits.cut_max_duration_sec))
    )


@router.get("/voiceover-terms", summary="口播词表（只读，展示用）")
async def list_voiceover_terms(
    actor: MixcutVoiceoverTermsReadDep,
) -> ApiResponse[list[MixcutVoiceoverTermOut]]:
    """ASR 校对中反复出现的错误形式 → 正确形式（ADR-0010 决策 5）。

    - 只读、静态：无 DB、无编辑/CRUD/版本化，重复调用返回同一份内容；
    - 权限：`mixcut:framework:read` / `mixcut:order:create` /
      `model_driver:config:read` **任一**；不新增权限点，`page:ops` 不作接口码；
    - 歧义项备注「待确认」，不写成已定论；该表不参与判重，也不写入 ASR prompt；
    - 沿用模块 `mixcut.api` 限流（120/min）。
    """
    return ApiResponse.ok(list(VOICEOVER_TERMS))


@router.post("/orders/estimate", summary="预估能出几条")
async def estimate_order(
    payload: MixcutEstimateIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[MixcutEstimateOut]:
    return ApiResponse.ok(
        await service.estimate(
            actor,
            product_id=payload.product_id,
            framework_id=payload.framework_id,
            config=payload.config,
            cut_count=payload.cut_count,
            preview_seed=payload.preview_seed,
        )
    )


@router.post(
    "/orders/voiceover-prepare",
    summary="准备语音转写候选池（口播去重/自动字幕共用；只入队，不等待）",
)
async def prepare_voiceover(
    payload: MixcutVoiceoverPrepareIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[MixcutVoiceoverStatusOut]:
    return ApiResponse.ok(
        await service.prepare_voiceover(
            actor,
            product_id=payload.product_id,
            framework_id=payload.framework_id,
            config=payload.config,
            retry_failed=payload.retry_failed,
        )
    )


@router.post("/orders/pool-preview", summary="某段的候选池明细（补充/取消用）")
async def pool_preview(
    payload: MixcutPoolPreviewIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[MixcutPoolPreviewOut]:
    return ApiResponse.ok(
        await service.pool_preview(
            actor=actor,
            product_id=payload.product_id,
            segment=payload.segment,
            limit=payload.limit,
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
            product_id=payload.product_id,
            framework_id=payload.framework_id,
            config=payload.config,
            cut_count=payload.cut_count,
            preview_seed=payload.preview_seed,
            reviewer_id=payload.reviewer_id,
            submit_now=payload.submit,
            reuse_order_id=payload.reuse_order_id,
        )
    )


@router.get("/orders", summary="我的混剪工单")
async def list_orders(
    service: MixcutOrderServiceDep,
    actor: MixcutOrderReadDep,
    page: PageDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    mine: bool = False,
) -> ApiResponse[Page[MixcutOrderOut]]:
    return ApiResponse.ok(
        await service.list_orders(actor, status=status_filter, mine=mine, params=page)
    )


@router.get("/orders/summary", summary="任务中心：工单轻量摘要")
async def order_summaries(
    service: MixcutOrderSummaryServiceDep,
    actor: MixcutOrderReadDep,
    page: PageDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    phase: Annotated[MixcutOrderPhase | None, Query()] = None,
    mine: bool = False,
    sort: Annotated[MixcutOrderSummarySort, Query()] = "createdAt_desc",
) -> ApiResponse[MixcutTaskCenterPageOut]:
    """列表只给状态与计数，不带 cuts/config；旧 `/orders` 保留。

    `phase` 与 `status` 互斥（同时传 400）；`phaseCounts` 只跟随权限与 `mine`，
    忽略当前 `phase` 过滤，供 tab/侧栏显示。
    """
    return ApiResponse.ok(
        await service.page(
            actor,
            status=status_filter,
            phase=phase,
            mine=mine,
            params=page,
            sort=sort,
        )
    )


@router.get("/library/cuts", summary="混剪成片库：已通过并入库的成片")
async def list_library_cuts(
    service: MixcutOrderServiceDep,
    actor: MixcutLibraryReadDep,
    page: PageDep,
    keyword: Annotated[str, Query(max_length=100)] = "",
    product_id: Annotated[str | None, Query(alias="productId", max_length=32)] = None,
    date_from: Annotated[
        datetime | None,
        Query(alias="dateFrom", description="起始时间（含），ISO 8601；本地自然日零点转 UTC"),
    ] = None,
    date_to: Annotated[
        datetime | None,
        Query(alias="dateTo", description="结束时间（不含），ISO 8601；结束日次日零点转 UTC"),
    ] = None,
    sort: Annotated[MixcutLibrarySort, Query()] = "generatedAt_desc",
) -> ApiResponse[MixcutLibraryPageOut]:
    """只列能播放的成片：可见性与 `/cuts/{id}/video` 同一口径。

    支持按工单产品、生成时间范围、工单名筛选；按生成时间 / 时长 / 大小排序。
    """
    return ApiResponse.ok(
        await service.library_cuts(
            actor,
            keyword=keyword,
            product_id=product_id,
            date_from=date_from,
            date_to=date_to,
            sort=sort,
            params=page,
        )
    )


@router.get("/orders/{order_id}", summary="混剪工单详情")
async def get_order(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderReadDep,
) -> ApiResponse[MixcutOrderOut]:
    return ApiResponse.ok(await service.get(actor, order_id))


@router.get("/orders/{order_id}/reuse", summary="同款再下单预填")
async def reuse_order(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[MixcutOrderReuseOut]:
    return ApiResponse.ok(await service.reuse(actor, order_id))


@router.get("/orders/{order_id}/review", summary="审片数据")
async def order_review(
    order_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutReviewDep,
) -> ApiResponse[MixcutOrderReviewOut]:
    return ApiResponse.ok(await service.review_detail(actor, order_id))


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
    actor: MixcutOrderVideoAccessDep,
) -> StreamingResponse:
    key = await service.video_key(actor, render_id)
    return StreamingResponse(get_storage().iter_chunks(key), media_type="video/mp4")


@router.get("/renders/{render_id}/error", summary="渲染失败的受控错误详情")
async def render_error(
    render_id: str,
    service: MixcutRenderErrorServiceDep,
    actor: MixcutOrderVideoAccessDep,
) -> ApiResponse[MixcutRenderErrorOut]:
    """code/message/stage/exitCode/stderrTail/createdAt（stderr 已脱敏且 ≤4KB）。"""
    return ApiResponse.ok(await service.get(actor, render_id))


@router.get("/cuts/{cut_id}/video", summary="播放一条成片")
async def cut_video(
    cut_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderVideoAccessDep,
) -> StreamingResponse:
    key = await service.video_key_for_cut(actor, cut_id)
    return StreamingResponse(get_storage().iter_chunks(key), media_type="video/mp4")


@router.get("/cuts/{cut_id}/thumbnail", summary="一条成片的缩略图")
async def cut_thumbnail(
    cut_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderVideoAccessDep,
) -> Response:
    """审片页左侧成片列表等处的封面；权限与成片视频同一读边界。"""
    return (await service.cut_thumbnail(actor, cut_id)).response()


@router.get("/cuts/{cut_id}/subtitle", summary="审片字幕文本（自动字幕识别结果）")
async def get_cut_subtitle(
    cut_id: str,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderVideoAccessDep,
) -> ApiResponse[MixcutCutSubtitleOut]:
    return ApiResponse.ok(await service.cut_subtitle(actor, cut_id))


@router.patch("/cuts/{cut_id}/subtitle", summary="保存审片字幕文本（只改文字，不改时间点）")
async def patch_cut_subtitle(
    cut_id: str,
    payload: MixcutCutSubtitleUpdateIn,
    service: MixcutOrderServiceDep,
    actor: MixcutOrderVideoAccessDep,
) -> ApiResponse[MixcutCutSubtitleOut]:
    return ApiResponse.ok(
        await service.update_cut_subtitle(
            actor,
            cut_id,
            expected_version=payload.expected_version,
            texts=payload.texts,
        )
    )


@router.get("/review/orders/summary", summary="审片：队列轻量摘要")
async def review_order_summaries(
    service: MixcutOrderSummaryServiceDep,
    actor: MixcutReviewDep,
) -> ApiResponse[list[MixcutOrderSummaryOut]]:
    """受派且处于 queued/rendering/pending_review 的工单摘要。

    比旧 `/review/orders`（只给 pending_review 的完整工单）多覆盖「渲染中」：
    重做后能自动看到重新排队/渲染的进度，且不装载 cuts/renders 全量。
    """
    return ApiResponse.ok(await service.review_queue(actor))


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
    service: MixcutOrderServiceDep,
    actor: MixcutOrderCreateDep,
) -> ApiResponse[list[MixcutReviewerOut]]:
    return ApiResponse.ok(await service.reviewers())


@router.get("/frameworks", summary="我的框架")
async def list_frameworks(
    service: MixcutAssetServiceDep,
    actor: MixcutFrameworkReadDep,
    mine: bool = False,
) -> ApiResponse[list[MixcutFrameworkOut]]:
    return ApiResponse.ok(await service.list_frameworks(actor, mine=mine))


@router.post("/frameworks", status_code=status.HTTP_201_CREATED, summary="新建框架")
async def create_framework(
    payload: MixcutFrameworkIn,
    service: MixcutAssetServiceDep,
    actor: MixcutFrameworkWriteDep,
) -> ApiResponse[MixcutFrameworkOut]:
    return ApiResponse.ok(
        await service.create_framework(actor, name=payload.name, config=payload.config)
    )


@router.get("/frameworks/{framework_id}", summary="框架详情")
async def get_framework(
    framework_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutFrameworkReadDep,
) -> ApiResponse[MixcutFrameworkOut]:
    return ApiResponse.ok(await service.get_framework(framework_id, actor))


@router.patch("/frameworks/{framework_id}", summary="编辑框架")
async def update_framework(
    framework_id: str,
    payload: MixcutFrameworkPatchIn,
    service: MixcutAssetServiceDep,
    actor: MixcutFrameworkWriteAnyDep,
) -> ApiResponse[MixcutFrameworkOut]:
    return ApiResponse.ok(
        await service.update_framework(
            framework_id, actor, name=payload.name, config=payload.config
        )
    )


@router.delete("/frameworks/{framework_id}", summary="删除框架")
async def delete_framework(
    framework_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutFrameworkWriteAnyDep,
) -> ApiResponse[MixcutRemovedOut]:
    await service.delete_framework(framework_id, actor)
    return ApiResponse.ok(MixcutRemovedOut(removed=True))


@router.get("/taxonomy", summary="类别与标签（计数跟随当前范围）")
async def taxonomy(
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
    product_id: Annotated[str | None, Query(alias="productId")] = None,
    folder_id: Annotated[str | None, Query(alias="folderId")] = None,
    unassigned_product: Annotated[bool, Query(alias="unassignedProduct")] = False,
    unfiled: Annotated[bool, Query()] = False,
    invalid: Annotated[bool | None, Query()] = None,
) -> ApiResponse[MixcutTaxonomyOut]:
    return ApiResponse.ok(
        await service.taxonomy(
            product_id=product_id,
            folder_id=folder_id,
            unassigned_product=unassigned_product,
            unfiled=unfiled,
            invalid=invalid,
        )
    )


@router.get("/products", summary="产品列表（只读，可选是否包含归档）")
async def list_products(
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
    include_archived: Annotated[bool, Query(alias="includeArchived")] = True,
) -> ApiResponse[list[MixcutProductOut]]:
    # 默认包含归档，保持产品墙（01/02）语义；产品选择器这类「只给可选项」的
    # 消费方应显式传 includeArchived=false。
    return ApiResponse.ok(
        await service.list_products(actor, include_archived=include_archived)
    )


@router.get("/folders", summary="文件夹列表（只读，前端自己拼树）")
async def list_folders(
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
    product_id: Annotated[str | None, Query(alias="productId")] = None,
) -> ApiResponse[list[MixcutFolderOut]]:
    return ApiResponse.ok(await service.list_folders(product_id))


@router.post(
    "/products",
    status_code=status.HTTP_201_CREATED,
    summary="新建产品（需 taxonomy 管理权限）",
)
async def create_product(
    payload: MixcutProductIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutProductOut]:
    return ApiResponse.ok(
        await service.create_product(actor, name=payload.name, sort_order=payload.sort_order)
    )


@router.patch("/products/{product_id}", summary="改名 / 排序 / 归档产品")
async def update_product(
    product_id: str,
    payload: MixcutProductPatchIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutProductOut]:
    return ApiResponse.ok(
        await service.update_product(
            product_id,
            name=payload.name,
            sort_order=payload.sort_order,
            archived=payload.archived,
        )
    )


@router.delete("/products/{product_id}", summary="删除未使用的产品")
async def delete_product(
    product_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutRemovedOut]:
    await service.delete_product(product_id)
    return ApiResponse.ok(MixcutRemovedOut(removed=True))


@router.post(
    "/folders",
    status_code=status.HTTP_201_CREATED,
    summary="新建文件夹（受深度上限约束）",
)
async def create_folder(
    payload: MixcutFolderIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutFolderOut]:
    return ApiResponse.ok(
        await service.create_folder(
            product_id=payload.product_id,
            parent_id=payload.parent_id,
            name=payload.name,
            sort_order=payload.sort_order,
        )
    )


@router.patch("/folders/{folder_id}", summary="改名 / 排序 / 移动文件夹")
async def update_folder(
    folder_id: str,
    payload: MixcutFolderPatchIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutFolderOut]:
    return ApiResponse.ok(
        await service.update_folder(
            folder_id,
            name=payload.name,
            parent_id=payload.parent_id,
            sort_order=payload.sort_order,
        )
    )


@router.delete("/folders/{folder_id}", summary="删除空文件夹")
async def delete_folder(
    folder_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutRemovedOut]:
    await service.delete_folder(folder_id)
    return ApiResponse.ok(MixcutRemovedOut(removed=True))


# 复制目录会创建新的素材引用：归 mixcut:asset:manage（2026-12-05 决策），
# 改目录结构的移动/改名/删除仍归 mixcut:taxonomy:manage。
@router.post(
    "/folders/{folder_id}/copy",
    status_code=status.HTTP_201_CREATED,
    summary="复制文件夹（目录结构 + 其中的引用）",
)
async def copy_folder(
    folder_id: str,
    payload: MixcutFolderCopyIn,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutFolderCopyOut]:
    return ApiResponse.ok(
        await service.copy_folder(
            actor,
            folder_id,
            product_id=payload.product_id,
            parent_id=payload.parent_id,
            name=payload.name,
        )
    )


@router.get("/assets/summary", summary="素材特殊范围计数")
async def asset_summary(
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
) -> ApiResponse[MixcutAssetSummaryOut]:
    return ApiResponse.ok(await service.asset_summary())


@router.post(
    "/classification/test",
    summary="用一条现有素材测试视频分类（只读，不写素材/建议/生产配置）",
)
async def classification_test(
    payload: MixcutClassifyTestIn,
    session: SessionDep,
    actor: MixcutClassifyTestDep,
    _: None = Depends(
        rate_limit(
            "mixcut.classify.test",
            # 一次测试会把整段视频发给付费模型；模块默认 60/min 对这条太宽，
            # 收到 20/min（与 `rate_limit_default_per_min` 取小，配置调低时仍然生效）。
            limit=min(settings.rate_limit_default_per_min, 20),
        )
    ),
) -> ApiResponse[MixcutClassifyTestOut]:
    """LLM 配置页的「素材分类测试」。

    - 权限：现有 `llm_config:write`（测试不是生产分类，不占用 `mixcut:asset:classify`）；
    - 只读：不写素材、不写建议、不改模型/提示词配置；
    - 限制：原片 ≤50MB、时长 ≤30 秒，超限在发送前 400，不抽帧/压缩；
    - 模型必须已标记「视频」能力；
    - 解析失败返回 HTTP 200 + `ok=false` + 原始响应与原因（调用已计费，不是传输错误）。
    """
    return ApiResponse.ok(await run_classification_test(session, actor, payload))


def _classification_settings_out(
    state: ClassificationSettingsState,
) -> MixcutClassificationSettingsOut:
    return MixcutClassificationSettingsOut(
        **settings_payload(state.settings), customized=state.customized
    )


@router.get(
    "/classification/model",
    summary="读取当前生产分类模型 id（轻量只读，不含提示词/参数）",
)
async def get_classification_model(
    session: SessionDep,
    actor: MixcutClassifyDep,
) -> ApiResponse[MixcutClassifyModelOut]:
    """素材库发起确认用：只回答「会调用哪个付费模型」。

    - 权限：`mixcut:asset:classify`，与发起任务同一口径；发起的人不必额外持有
      `llm_config:read` 才能看到模型；
    - 只回模型 id：system prompt、采样参数与预算仍由
      `GET /classification/settings`（`llm_config:read`）管理；
    - `model` 为空串表示还没保存视频模型，此时发起任务会被后端拒绝。
    """
    state = await read_classification_settings(session)
    return ApiResponse.ok(MixcutClassifyModelOut(model=state.settings.model))


@router.get(
    "/classification/settings",
    summary="读取素材分类生产配置（未保存过返回代码默认值）",
)
async def get_classification_settings(
    session: SessionDep,
    actor: MixcutClassifySettingsReadDep,
) -> ApiResponse[MixcutClassificationSettingsOut]:
    """LLM 配置页「素材分类测试」读取生产配置。

    - 权限：`llm_config:read`（测试页受 LLM 配置管理权限控制）；
    - `customized=false` 表示库里没有保存过，各字段是代码默认值；
    - `model` 为空串说明还没有选择视频模型，需要显式保存后才能用于生产任务。
    """
    state = await read_classification_settings(session)
    return ApiResponse.ok(_classification_settings_out(state))


@router.put(
    "/classification/settings",
    summary="保存素材分类生产配置（只有显式保存才写）",
)
async def put_classification_settings(
    payload: MixcutClassificationSettingsIn,
    session: SessionDep,
    actor: MixcutClassifySettingsWriteDep,
    _: None = Depends(
        rate_limit(
            "mixcut.classify.settings",
            limit=settings.rate_limit_default_per_min,
        )
    ),
) -> ApiResponse[MixcutClassificationSettingsOut]:
    """LLM 配置页「覆盖生产配置」：模型、提示词、temperature、token 与预算。

    - 权限：`llm_config:write`；
    - 校验：模型必须已标记「视频」能力、prompt 不能为空或只有空白、
      总预算不小于单次超时、额外参数必须是 JSON 对象且不能覆盖结构字段；
    - 写入 `app_meta.mixcut.classification.settings`，带版本 CAS；并发保存 409；
    - 测试页的临时运行不经过这里，只有显式保存才会写。
    """
    state = await save_classification_settings(
        session,
        model=payload.model,
        fallback_model=payload.fallback_model,
        system_prompt=payload.system_prompt,
        user_prompt_template=payload.user_prompt_template,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        timeout_sec=payload.timeout_sec,
        budget_sec=payload.budget_sec,
        extra_params=payload.extra_params,
        actor=actor.id,
    )
    return ApiResponse.ok(_classification_settings_out(state))


@router.post(
    "/classification/tasks",
    status_code=status.HTTP_201_CREATED,
    summary="从未分类素材发起 AI 分类任务（排队，逐条产出建议）",
)
async def create_classification_task(
    payload: MixcutClassifyTaskIn,
    session: SessionDep,
    actor: MixcutClassifyDep,
    _: None = Depends(
        rate_limit(
            "mixcut.classify.task",
            # 一次任务最多 50 次付费调用（后台按每批 10 条自动分批）；
            # 按模块默认 60/min 太宽，收到 20/min。
            limit=min(settings.rate_limit_default_per_min, 20),
        )
    ),
) -> ApiResponse[MixcutClassifyTaskOut]:
    """校验通过后建任务与逐条建议占位，状态 `queued`；本接口不调用模型。

    - 权限：`mixcut:asset:classify`（会花钱，与「管理素材」分开）；
    - 素材：1–50 条（后台按每批 10 条自动分批）、不能重复、全部未分类、全部视频、
      原片 ≤50MB 且 ≤30 秒；
    - 模型：取 LLM 配置页保存的生产配置，必须已标记「视频」能力，发起时冻结成快照；
    - 同一素材同时只能有一条待处理/运行中的建议（不重复计费）。
    """
    return ApiResponse.ok(
        await classification_tasks.create_task(session, actor, payload.asset_ids)
    )


@router.get(
    "/classification/tasks",
    summary="分类任务历史（按发起时间倒序分页，只回汇总）",
)
async def list_classification_tasks(
    session: SessionDep,
    actor: MixcutClassifyReadDep,
    page: PageDep,
) -> ApiResponse[Page[MixcutClassifyTaskSummaryOut]]:
    """历史任务列表：重新打开一条旧任务之前的那一屏。

    - 权限：`mixcut:asset:read` 或 `mixcut:asset:classify` **任一**即可读——
      只读审计的人不必拿到花钱的开关，刚发起完任务的人也不必额外有素材读权限；
    - 入口：素材库页头「分类任务历史」在有两者任一时出现；
    - 可见范围：**全部任务**（与详情/取消同一共享口径），不按发起人过滤；
    - 排序：发起时间倒序（同一微秒用 id 兜底），分页参数 `page`/`pageSize`
      （不传时后端默认一页 24 条，历史弹窗显式要 10 条）；
    - 只回汇总（谁、何时、模型、提示词版本、总数/成功/失败/跳过、状态、起止时间），
      不逐条回建议——要看逐条结果点进详情。
    """
    return ApiResponse.ok(await classification_tasks.list_tasks(session, page))


@router.get(
    "/classification/tasks/{task_id}",
    summary="分类任务状态、汇总与逐条建议",
)
async def get_classification_task(
    task_id: str,
    session: SessionDep,
    actor: MixcutClassifyReadDep,
    include_raw: Annotated[
        bool,
        Query(
            alias="includeRaw",
            description="是否返回模型原始回复；默认不返回（可能几 KB/条）",
        ),
    ] = False,
) -> ApiResponse[MixcutClassifyTaskOut]:
    """重新打开历史任务的结果。

    - 权限：`mixcut:asset:read` 或 `mixcut:asset:classify` **任一**（查看结果不
      额外收钱；发起/取消/重试/应用仍只认 classify）；
    - 默认不返回 `rawResponse`（每条约几 KB），定位解析问题时带 `includeRaw=true`。
    """
    return ApiResponse.ok(
        await classification_tasks.get_task(session, task_id, include_raw=include_raw)
    )


@router.post(
    "/classification/tasks/{task_id}/cancel",
    summary="取消分类任务（未开始的素材不再发送）",
)
async def cancel_classification_task(
    task_id: str,
    session: SessionDep,
    actor: MixcutClassifyDep,
) -> ApiResponse[MixcutClassifyTaskOut]:
    """把任务标记为取消，未开始的建议置为「已跳过」。

    本接口不打断在途请求（它跑完但不会被自动应用）；已结束的任务返回 422。
    """
    return ApiResponse.ok(await classification_tasks.cancel_task(session, actor, task_id))


@router.post(
    "/classification/tasks/{task_id}/suggestions/{suggestion_id}/retry",
    summary="手动重试一条失败的分类建议（只重发这一条）",
)
async def retry_classification_suggestion(
    task_id: str,
    suggestion_id: str,
    session: SessionDep,
    actor: MixcutClassifyDep,
    _: None = Depends(
        rate_limit(
            "mixcut.classify.retry",
            # 一次重试 = 一次付费调用；与发起任务同一档（20/min）。
            limit=min(settings.rate_limit_default_per_min, 20),
        )
    ),
) -> ApiResponse[MixcutClassifyTaskOut]:
    """把一条失败建议退回待处理并投一条单条 job；任务退回 `running`。

    - 权限：`mixcut:asset:classify`（重试会再花一次钱）；
    - 只有「失败」的建议能重试；任务还在排队/运行中返回 422（同一任务不并发付费）；
    - 已发出的付费请求不会被自动重发（见 `classification_worker` 的重试口径）；
    - 素材已被人工分类或引用已删除时 422 / 404，不发出注定无用的调用。
    """
    return ApiResponse.ok(
        await classification_tasks.retry_suggestion(session, actor, task_id, suggestion_id)
    )


@router.post(
    "/classification/tasks/{task_id}/apply",
    summary="应用人工编辑后的分类建议（冲突条目跳过，不覆盖人工结果）",
)
async def apply_classification_suggestions(
    task_id: str,
    payload: MixcutClassifyApplyIn,
    session: SessionDep,
    actor: MixcutClassifyDep,
    _: None = Depends(
        rate_limit(
            "mixcut.classify.apply",
            # 应用不调用模型，但会写素材与审计；沿用模块默认档，避免批量刷写。
            limit=settings.rate_limit_default_per_min,
        )
    ),
) -> ApiResponse[MixcutClassifyApplyOut]:
    """把审核弹窗里勾选/编辑后的建议写进素材。

    - 权限：`mixcut:asset:classify`（与发起/取消/重试同一口径）；
    - 只有任务进入终态（完成/取消/失败）才能应用；排队/运行中返回 422，不写任何东西；
    - 入参：建议 id + 人工确认后的类别/标签；可只提交勾选中的部分；
    - `categoryId` 为空 = 明确跳过这条，素材保持未分类；只写类别、标签留空也允许；
    - 服务端重新校验：建议属于该任务且已完成、类别存在、标签属于类别、素材仍为
      未分类且版本与发起快照一致；
    - 素材已被人工分类/删除、明确不采纳 → 建议置「已跳过」；类别/标签写错等待修正
      的校验失败只报原因，建议保持可应用；
    - 冲突/已处理逐条跳过并返回原因，不让整批失败，也不覆盖人工结果；
    - 应用成功的条目在同一事务里写素材类别+标签并递增 `classification_version`；
      任务汇总按建议真实状态重算（`applied` 计入成功，另给 `skippedCount`），
      返回刷新后的任务。
    """
    return ApiResponse.ok(
        await classification_tasks.apply_suggestions(session, actor, task_id, payload)
    )


@router.get("/assets", summary="剪辑素材列表")
async def list_assets(
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
    page: PageDep,
    product_id: Annotated[str | None, Query(alias="productId")] = None,
    folder_id: Annotated[str | None, Query(alias="folderId")] = None,
    unassigned_product: Annotated[bool, Query(alias="unassignedProduct")] = False,
    unfiled: Annotated[bool, Query()] = False,
    library_asset_id: Annotated[str | None, Query(alias="libraryAssetId")] = None,
    category_id: Annotated[str | None, Query(alias="categoryId")] = None,
    tag_ids: Annotated[list[str] | None, Query(alias="tagIds")] = None,
    keyword: Annotated[str | None, Query(alias="q")] = None,
    invalid: Annotated[bool | None, Query()] = None,
    unclassified: Annotated[bool, Query()] = False,
    sort: Annotated[
        Literal["-createdAt", "createdAt", "name", "duration"], Query()
    ] = "-createdAt",
) -> ApiResponse[Page[MixcutAssetOut]]:
    return ApiResponse.ok(
        await service.list_assets(
            product_id=product_id,
            folder_id=folder_id,
            unassigned_product=unassigned_product,
            unfiled=unfiled,
            library_asset_id=library_asset_id,
            category_id=category_id,
            tag_ids=tag_ids or [],
            keyword=keyword,
            invalid=invalid,
            unclassified=unclassified,
            sort=sort,
            params=page,
        )
    )


@router.post("/categories", status_code=status.HTTP_201_CREATED, summary="新增类别")
async def create_category(
    payload: MixcutTaxonomyNameIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutCategoryOut]:
    return ApiResponse.ok(
        await service.create_category(name=payload.name, sort_order=payload.sort_order)
    )


@router.patch("/categories/{category_id}", summary="改类别")
async def update_category(
    category_id: str,
    payload: MixcutTaxonomyPatchIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutCategoryOut]:
    return ApiResponse.ok(
        await service.update_category(category_id, name=payload.name, sort_order=payload.sort_order)
    )


@router.delete("/categories/{category_id}", summary="删除类别")
async def delete_category(
    category_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutRemovedOut]:
    await service.delete_category(category_id)
    return ApiResponse.ok(MixcutRemovedOut(removed=True))


@router.post("/tags", status_code=status.HTTP_201_CREATED, summary="新增标签")
async def create_tag(
    payload: MixcutTagCreateIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutTagOut]:
    return ApiResponse.ok(
        await service.create_tag(
            category_id=payload.category_id,
            name=payload.name,
            sort_order=payload.sort_order,
        )
    )


@router.patch("/tags/{tag_id}", summary="改标签")
async def update_tag(
    tag_id: str,
    payload: MixcutTaxonomyPatchIn,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutTagOut]:
    return ApiResponse.ok(
        await service.update_tag(tag_id, name=payload.name, sort_order=payload.sort_order)
    )


@router.delete("/tags/{tag_id}", summary="删除标签")
async def delete_tag(
    tag_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutTaxonomyManageDep,
) -> ApiResponse[MixcutRemovedOut]:
    await service.delete_tag(tag_id)
    return ApiResponse.ok(MixcutRemovedOut(removed=True))


@router.post("/assets/bulk", summary="批量整理素材")
async def bulk_assets(
    payload: MixcutBulkIn,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutBulkOut]:
    return ApiResponse.ok(
        await service.bulk_assets(
            payload.asset_ids,
            action=payload.action,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
            product_id=payload.product_id,
            folder_id=payload.folder_id,
        )
    )


@router.post(
    "/assets",
    status_code=status.HTTP_201_CREATED,
    summary="从素材库加入镜头库",
)
async def add_assets(
    payload: MixcutAssetsIn,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetsAddedOut]:
    return ApiResponse.ok(
        await service.add_assets(
            actor,
            library_asset_ids=payload.library_asset_ids,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
            product_id=payload.product_id,
            folder_id=payload.folder_id,
        )
    )


@router.post("/assets/copy", summary="复制素材为新的引用（按引用 id）")
async def copy_assets(
    payload: MixcutAssetCopyIn,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetsCopiedOut]:
    return ApiResponse.ok(
        await service.copy_assets(
            actor,
            reference_ids=payload.asset_ids,
            product_id=payload.product_id,
            folder_id=payload.folder_id,
        )
    )


@router.post("/assets/move", summary="移动素材到产品/文件夹（按引用 id）")
async def move_assets(
    payload: MixcutAssetMoveIn,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetsMovedOut]:
    return ApiResponse.ok(
        await service.move_assets(
            reference_ids=payload.asset_ids,
            product_id=payload.product_id,
            folder_id=payload.folder_id,
        )
    )


@router.get(
    "/referenced-library-ids",
    summary="某目标位置已引用的素材库原片 id（选择器排除已添加项）",
)
async def referenced_library_ids(
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
    product_id: Annotated[str, Query(alias="productId", max_length=32)] = "",
    folder_id: Annotated[str, Query(alias="folderId", max_length=32)] = "",
) -> ApiResponse[MixcutReferencedIdsOut]:
    """按**精确** product+folder 返回该位置已经引用过的原片 id。

    - 权限与 `POST /mixcut/assets` 相同：能加入的人才需要知道「哪些已经在里面」；
    - 空串分别表示「未归属产品 / 未归档」，与引用的存法一致；
    - 去重、按 id 升序、不分页：调用方只需要一个可比较的集合；
    - 只读，不校验位置是否存在（不存在的目录就是空集）。
    """
    return ApiResponse.ok(
        await service.referenced_library_ids(product_id=product_id, folder_id=folder_id)
    )


@router.get("/assets/{reference_id}", summary="剪辑素材详情（按引用 id）")
async def get_asset(
    reference_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
) -> ApiResponse[MixcutAssetOut]:
    return ApiResponse.ok(await service.asset_detail(reference_id))


@router.get("/assets/{reference_id}/stream", summary="混剪引用素材的浏览器兼容视频预览")
async def asset_stream(
    reference_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetReadDep,
) -> Response:
    """混剪域读取通道：只要求 `mixcut:asset:read` 且该引用存在，不再查资产库逐资产 ACL。"""
    return (await service.asset_stream(reference_id, actor)).response()


@router.get("/assets/{reference_id}/thumbnail", summary="混剪引用素材的缩略图")
async def asset_thumbnail(
    reference_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutThumbnailReadDep,
) -> Response:
    """任务中心 / 审片卡片也会用封面：任意混剪读入口（素材读 / 工单读 / 审片）都可取缩略图。"""
    return (await service.asset_thumbnail(reference_id)).response()


@router.patch("/assets/{reference_id}", summary="改类别或标签（按引用 id）")
async def patch_asset(
    reference_id: str,
    payload: MixcutAssetPatchIn,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetOut]:
    return ApiResponse.ok(
        await service.patch_asset(
            reference_id,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
        )
    )


@router.delete("/assets/{reference_id}", summary="移出镜头库（按引用 id）")
async def remove_asset(
    reference_id: str,
    service: MixcutAssetServiceDep,
    actor: MixcutAssetManageDep,
) -> ApiResponse[MixcutAssetRemovedOut]:
    await service.remove_asset(reference_id)
    return ApiResponse.ok(MixcutAssetRemovedOut(removed=True))
