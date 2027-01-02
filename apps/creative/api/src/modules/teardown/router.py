"""创意拆解接口：创意库、上传、标签词表、模板与报告、产品/竞品归类。"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from api.deps import SessionDep, rate_limit, require
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.response import ApiResponse
from modules.teardown import llm_debug
from modules.teardown.adapters_router import router as adapters_router
from modules.teardown.batch_router import router as batch_router
from modules.teardown.capture_batch_router import router as capture_batch_router
from modules.teardown.capture_router import router as capture_router
from modules.teardown.clips import cleanup_clip
from modules.teardown.compliance_router import router as compliance_router
from modules.teardown.content_script_router import router as content_script_router
from modules.teardown.deliverable_router import router as deliverable_router
from modules.teardown.exports import (
    JSONL_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    TeardownExportService,
)
from modules.teardown.metrics_router import router as metrics_router
from modules.teardown.multipart import TeardownUploadService
from modules.teardown.performance_router import router as performance_router
from modules.teardown.review_order_router import router as review_order_router
from modules.teardown.review_router import router as review_router
from modules.teardown.rules_router import router as rules_router
from modules.teardown.schema import (
    BatchClassificationIn,
    BatchClassificationOut,
    ClassificationIn,
    CreateReportIn,
    CreativeItemOut,
    CreativeLibraryPageOut,
    OkOut,
    ReportFeedbackAdminItemOut,
    ReportFeedbackAdminListOut,
    ReportFeedbackHandleIn,
    ReportFeedbackIn,
    ReportFeedbackListOut,
    ReportOut,
    ReportTagUpdateIn,
    ScriptBriefIn,
    TagGroupWithTagsOut,
    TeardownAgentAskIn,
    TeardownAgentInsightOut,
    TeardownAgentMessageOut,
    TeardownAgentThreadCreateIn,
    TeardownAgentThreadOut,
    TeardownAgentThreadSummaryOut,
    TeardownBatchReportIn,
    TeardownBatchReportOut,
    TeardownCollectIn,
    TeardownCompareCreateIn,
    TeardownComparisonHistoryOut,
    TeardownComparisonOut,
    TeardownCompetitorIn,
    TeardownCompetitorOut,
    TeardownCompetitorUpdateIn,
    TeardownCompetitorWithCountOut,
    TeardownCreativeLinksIn,
    TeardownCreativeLinksOut,
    TeardownInsightOverviewOut,
    TeardownInsightSummaryOut,
    TeardownLanAddressOut,
    TeardownLlmDebugIn,
    TeardownLlmDebugOptionsOut,
    TeardownLlmDebugOut,
    TeardownLlmFeatureOut,
    TeardownLlmSettingsIn,
    TeardownMixcutDraftOut,
    TeardownProductIn,
    TeardownProductOut,
    TeardownProductUpdateIn,
    TeardownProductWithCountOut,
    TeardownRemakeAddIn,
    TeardownRemakeAddOut,
    TeardownRemakeItemOut,
    TeardownReportEvidenceOut,
    TeardownReportOriginalsOut,
    TeardownReportRawOut,
    TeardownReportResplitIn,
    TeardownReportRestoreIn,
    TeardownReportRevisionIn,
    TeardownScriptOut,
    TeardownScriptPackageIn,
    TeardownScriptTaskOut,
    TeardownScriptUpdateIn,
    TeardownTagIn,
    TeardownTagOut,
    TeardownTagUpdateIn,
    TeardownTemplateIn,
    TeardownTemplateUpdateIn,
    TeardownUpdatedOut,
    TeardownYoumiImportIn,
    TeardownYoumiImportOut,
    TeardownYoumiPreviewIn,
    TeardownYoumiPreviewOut,
    TeardownYoumiSearchIn,
    TeardownYoumiSearchOut,
    TeardownYoumiStatusIn,
    TeardownYoumiStatusOut,
    TeardownYytBatchIn,
    TeardownYytBatchOut,
    TemplateOut,
)
from modules.teardown.service import TeardownService
from modules.teardown.share_router import router as share_router
from modules.teardown.upload_router import router as upload_router
from modules.teardown.uploads import save_upload_stream, upload_meta
from modules.teardown.work_order_router import router as work_order_router
from modules.teardown.youyou_router import router as youyou_router
from modules.teardown.yyt_batch import TeardownYytService

router = APIRouter(prefix="/teardown", tags=["创意拆解"])
router.include_router(capture_router)
router.include_router(metrics_router)
router.include_router(rules_router)
router.include_router(batch_router)
router.include_router(performance_router)
router.include_router(review_router)
router.include_router(content_script_router)
router.include_router(compliance_router)
router.include_router(review_order_router)
router.include_router(work_order_router)
router.include_router(deliverable_router)
router.include_router(capture_batch_router)
router.include_router(upload_router)
router.include_router(youyou_router)
router.include_router(share_router)
router.include_router(adapters_router)


def get_teardown_service(session: SessionDep) -> TeardownService:
    return TeardownService(session)


TeardownServiceDep = Annotated[TeardownService, Depends(get_teardown_service)]


def get_teardown_upload_service(session: SessionDep) -> TeardownUploadService:
    return TeardownUploadService(session)


TeardownUploadServiceDep = Annotated[TeardownUploadService, Depends(get_teardown_upload_service)]


def get_yyt_batch_service(session: SessionDep) -> TeardownYytService:
    return TeardownYytService(session)


TeardownYytBatchServiceDep = Annotated[
    TeardownYytService, Depends(get_yyt_batch_service)
]

TeardownReadDep = Annotated[CurrentUser, Depends(require("teardown:read"))]
TeardownManageDep = Annotated[CurrentUser, Depends(require("teardown:manage"))]
TeardownAnalyzeDep = Annotated[CurrentUser, Depends(require("teardown:analyze"))]
#: LLM 配置页的「创意拆解调试」挂在拆解模块（要读报告/模板/词表），权限沿用
#: `llm_config:write`：它是 LLM 配置页里的运维工具，不该要求拆解权限。
TeardownLlmDebugDep = Annotated[CurrentUser, Depends(require("llm_config:write"))]


# ---------------- 创意库 ----------------
@router.get("/creative/items", summary="创意库列表")
async def list_creative_items(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    q: Annotated[str, Query(max_length=200)] = "",
) -> ApiResponse[list[CreativeItemOut]]:
    return ApiResponse.ok(await service.list_items(q=q))


def _csv_values(raw: str) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


@router.get("/creative/library", summary="创意库分页列表（服务端筛选/分面/对比统计）")
async def list_creative_library(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    q: Annotated[str, Query(max_length=200)] = "",
    owner: Annotated[str, Query(max_length=64)] = "all",
    product_ids: Annotated[str, Query(alias="productIds", max_length=2000)] = "",
    competitor_ids: Annotated[str, Query(alias="competitorIds", max_length=2000)] = "",
    ownership: Annotated[str, Query(max_length=16)] = "all",
    origin: Annotated[str, Query(max_length=60)] = "all",
    form_tags: Annotated[str, Query(alias="formTags", max_length=4000)] = "",
    technique_tags: Annotated[str, Query(alias="techniqueTags", max_length=4000)] = "",
    custom_tags: Annotated[str, Query(alias="customTags", max_length=2000)] = "",
    manual_only: Annotated[bool, Query(alias="manualOnly")] = False,
    sort: Annotated[str, Query(max_length=16)] = "default",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[CreativeLibraryPageOut]:
    return ApiResponse.ok(
        await service.list_library_page(
            actor,
            q=q,
            owner=owner,
            product_ids=_csv_values(product_ids),
            competitor_ids=_csv_values(competitor_ids),
            ownership=ownership,
            origin=origin,
            form_tags=_csv_values(form_tags),
            technique_tags=_csv_values(technique_tags),
            custom_tags=_csv_values(custom_tags),
            manual_only=manual_only,
            sort=sort,
            limit=limit,
            offset=offset,
        )
    )


@router.post(
    "/creative/upload",
    status_code=201,
    summary="上传创意视频（原始字节流）",
    dependencies=[Depends(rate_limit("teardown.upload", limit=10))],
)
async def upload_creative(
    request: Request,
    service: TeardownServiceDep,
    uploads: TeardownUploadServiceDep,
    actor: TeardownManageDep,
    title: Annotated[str, Query(max_length=120)] = "",
    upload_id: Annotated[str, Query(alias="uploadId", max_length=32)] = "",
    product_id: Annotated[str, Query(alias="productId", max_length=32)] = "",
    period: Annotated[str, Query(max_length=80)] = "",
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[CreativeItemOut]:
    file_name, content_type = upload_meta(request, x_file_name)
    with tempfile.TemporaryDirectory(prefix="teardown-upload-") as folder:
        path = Path(folder) / "upload.bin"
        if upload_id:
            file_name, content_type, _, _ = await uploads.download_to_temp(actor, upload_id, path)
        else:
            await save_upload_stream(request, path)
        try:
            data = await service.register_upload(
                actor,
                local_path=path,
                file_name=file_name,
                title=title,
                content_type=content_type,
                product_id=product_id,
                period=period,
            )
        except BaseException:
            if upload_id:
                await uploads.release_claim(actor, upload_id)
            raise
    if upload_id:
        await uploads.mark_consumed(actor, upload_id)
    return ApiResponse.ok(data)


@router.post(
    "/creative/links",
    status_code=201,
    summary="粘贴抖音分享文本/链接：登记并自动下载原片补片（失败保持待补片可手动上传）",
    dependencies=[Depends(rate_limit("teardown.links", limit=20))],
)
async def create_creative_links(
    payload: TeardownCreativeLinksIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownCreativeLinksOut]:
    return ApiResponse.ok(await service.create_link_items(actor, payload))


@router.post(
    "/creative/yyt-batch",
    summary="从柚柚兔素材明细批量发起拆解（同步投放数据快照）",
    dependencies=[Depends(rate_limit("teardown.yyt.batch", limit=20))],
)
async def batch_teardown_from_yyt(
    payload: TeardownYytBatchIn,
    service: TeardownYytBatchServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownYytBatchOut]:
    return ApiResponse.ok(await service.batch_teardown(actor, payload))


@router.post(
    "/creative/items/{item_id}/source",
    summary="上传视频补片（链接条目转可拆解）",
    dependencies=[Depends(rate_limit("teardown.upload", limit=10))],
)
async def backfill_creative_source(
    item_id: str,
    request: Request,
    service: TeardownServiceDep,
    uploads: TeardownUploadServiceDep,
    actor: TeardownManageDep,
    title: Annotated[str, Query(max_length=120)] = "",
    upload_id: Annotated[str, Query(alias="uploadId", max_length=32)] = "",
    x_file_name: Annotated[str, Header(alias="X-File-Name", max_length=512)] = "",
) -> ApiResponse[CreativeItemOut]:
    file_name, content_type = upload_meta(request, x_file_name)
    with tempfile.TemporaryDirectory(prefix="teardown-backfill-") as folder:
        path = Path(folder) / "upload.bin"
        if upload_id:
            file_name, content_type, _, _ = await uploads.download_to_temp(actor, upload_id, path)
        else:
            await save_upload_stream(request, path)
        try:
            data = await service.backfill_item_source(
                actor,
                item_id,
                local_path=path,
                file_name=file_name,
                title=title,
                content_type=content_type,
            )
        except BaseException:
            if upload_id:
                await uploads.release_claim(actor, upload_id)
            raise
    if upload_id:
        await uploads.mark_consumed(actor, upload_id)
    return ApiResponse.ok(data)


@router.get("/creative/items/{item_id}", summary="创意视频详情")
async def get_creative_item(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[CreativeItemOut]:
    return ApiResponse.ok(await service.get_item(item_id))


@router.get(
    "/creative/items/{item_id}/shot-clips",
    summary="下载单个镜头或连续多个镜头合并后的视频（mp4）",
    response_class=FileResponse,
    dependencies=[Depends(rate_limit("teardown.shot_clip", limit=30))],
)
async def download_shot_clip(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    shots: Annotated[
        str,
        Query(min_length=1, max_length=200, description="镜头编号，逗号分隔；多个必须是连续镜头"),
    ],
    report_id: Annotated[str, Query(alias="reportId", max_length=32)] = "",
) -> FileResponse:
    indexes: list[int] = []
    for part in shots.split(","):
        text = part.strip()
        if not text:
            continue
        try:
            value = int(text)
        except ValueError:
            raise BadRequest("镜头编号不合法") from None
        if value <= 0:
            raise BadRequest("镜头编号不合法")
        indexes.append(value)
    if not indexes:
        raise BadRequest("请选择要下载的镜头")
    path, file_name = await service.shot_clip(
        item_id, report_id=report_id, shot_indexes=indexes
    )
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=file_name,
        background=BackgroundTask(cleanup_clip, path),
    )


@router.delete(
    "/creative/items/{item_id}",
    summary="删除创意视频",
    dependencies=[Depends(rate_limit("teardown.delete", limit=30))],
)
async def delete_creative_item(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[OkOut]:
    await service.delete_item(item_id)
    return ApiResponse.ok(OkOut())


@router.put(
    "/creative/items/classification/batch",
    summary="批量更新创意视频归类（1–200 条，乐观锁）",
    dependencies=[Depends(rate_limit("teardown.classify", limit=60))],
)
async def batch_classify_creative_items(
    payload: BatchClassificationIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[BatchClassificationOut]:
    return ApiResponse.ok(await service.batch_classify_items(payload))


@router.put(
    "/creative/items/{item_id}/classification",
    summary="更新创意视频归类",
    dependencies=[Depends(rate_limit("teardown.classify", limit=60))],
)
async def classify_creative_item(
    item_id: str,
    payload: ClassificationIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[CreativeItemOut]:
    return ApiResponse.ok(await service.classify_item(item_id, payload))


# ---------------- 词表 / 模板读取 ----------------
@router.get("/tag-groups", summary="拆解标签词表（按组）")
async def list_tag_groups(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[TagGroupWithTagsOut]]:
    return ApiResponse.ok(await service.list_tag_groups())


@router.get("/templates", summary="拆解模板列表")
async def list_templates(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[TemplateOut]]:
    return ApiResponse.ok(await service.list_templates())


@router.get("/templates/{template_id}", summary="拆解模板详情")
async def get_template(
    template_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[TemplateOut]:
    return ApiResponse.ok(await service.get_template(template_id))


# ---------------- 报告 ----------------
@router.post(
    "/items/{item_id}/reports",
    status_code=201,
    summary="发起拆解",
    dependencies=[Depends(rate_limit("teardown.analyze", limit=10))],
)
async def create_report(
    item_id: str,
    payload: CreateReportIn,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.create_report(item_id, payload.template_id or ""))


@router.get(
    "/reports/{report_id}/mixcut-draft",
    summary="从拆解报告生成混剪框架草稿（只读，不落库）",
)
async def get_mixcut_draft(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[TeardownMixcutDraftOut]:
    return ApiResponse.ok(await service.mixcut_draft_for_report(report_id))


@router.get("/items/{item_id}/reports", summary="某条创意视频的报告列表")
async def list_reports(
    item_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[list[ReportOut]]:
    return ApiResponse.ok(await service.list_reports(item_id))


@router.post(
    "/reports/{report_id}/resume",
    summary="继续拆解（复用已完成阶段与镜头，仅失败报告可用）",
    dependencies=[Depends(rate_limit("teardown.resume", limit=10))],
)
async def resume_report(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.resume_report(report_id))


@router.post(
    "/reports/{report_id}/retry-failed-shots",
    summary="补跑失败镜头（只重跑 vision_failed 镜头并重算综合，原地更新已完成报告）",
    dependencies=[Depends(rate_limit("teardown.retry_failed_shots", limit=10))],
)
async def retry_failed_shots(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.retry_failed_shots(report_id))


@router.get("/reports/{report_id}", summary="拆解报告状态与结果")
async def get_report(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.get_report(report_id))


@router.get("/reports/{report_id}/raw", summary="拆解报告原始档案（脱敏只读）")
async def get_report_raw(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[TeardownReportRawOut]:
    return ApiResponse.ok(await service.get_report_raw(report_id))


@router.get(
    "/reports/{report_id}/evidence",
    summary="拆解报告证据包（逐镜头多帧拼图、词级时间、语速与停顿）",
)
async def get_report_evidence(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[TeardownReportEvidenceOut]:
    return ApiResponse.ok(await service.get_report_evidence(report_id))


# ---------------- 拆解结果反馈（报告页：点赞/点踩；运维面板：点踩处理队列） ----------------
# 运维面板的「拆解结果反馈」区块与运维页同一道门：page:ops。
OpsFeedbackDep = Annotated[CurrentUser, Depends(require("page:ops"))]


@router.get("/feedback", summary="运维：拆解结果反馈队列（点踩，按处理状态筛选）")
async def list_feedback_for_ops(
    service: TeardownServiceDep,
    actor: OpsFeedbackDep,
    status: Annotated[str, Query(max_length=16)] = "open",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ApiResponse[ReportFeedbackAdminListOut]:
    return ApiResponse.ok(await service.list_feedback_for_ops(status=status, limit=limit))


@router.put(
    "/feedback/{feedback_id}/handle",
    summary="运维：标记/撤销点踩反馈的处理状态（可带处理备注）",
    dependencies=[Depends(rate_limit("teardown.feedback.handle", limit=60))],
)
async def handle_report_feedback(
    feedback_id: str,
    payload: ReportFeedbackHandleIn,
    service: TeardownServiceDep,
    actor: OpsFeedbackDep,
) -> ApiResponse[ReportFeedbackAdminItemOut]:
    return ApiResponse.ok(await service.handle_report_feedback(feedback_id, payload, actor))


@router.get("/reports/{report_id}/feedback", summary="拆解报告反馈：点赞/点踩与评价列表")
async def get_report_feedback(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[ReportFeedbackListOut]:
    return ApiResponse.ok(await service.list_report_feedback(report_id))


@router.put(
    "/reports/{report_id}/feedback",
    summary="点踩这份拆解结果并写评价（选填，可修改）",
    dependencies=[Depends(rate_limit("teardown.feedback", limit=30))],
)
async def set_report_feedback(
    report_id: str,
    payload: ReportFeedbackIn,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[ReportFeedbackListOut]:
    return ApiResponse.ok(await service.set_report_feedback(report_id, payload, actor))


@router.delete(
    "/reports/{report_id}/feedback",
    summary="取消本人对这份拆解结果的点踩与评价",
    dependencies=[Depends(rate_limit("teardown.feedback", limit=30))],
)
async def clear_report_feedback(
    report_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[ReportFeedbackListOut]:
    return ApiResponse.ok(await service.clear_report_feedback(report_id, actor))


@router.put(
    "/reports/{report_id}/tags",
    summary="修改报告标签（整条 / 逐镜头 / 结构段落）",
    dependencies=[Depends(rate_limit("teardown.tags", limit=60))],
)
async def update_report_tags(
    report_id: str,
    payload: ReportTagUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.update_report_tags(report_id, payload))


@router.post(
    "/reports/batch",
    status_code=201,
    summary="批量开始拆解（跳过不可用视频）",
    dependencies=[Depends(rate_limit("teardown.batch", limit=10))],
)
async def batch_create_reports(
    payload: TeardownBatchReportIn,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[TeardownBatchReportOut]:
    return ApiResponse.ok(await service.batch_create_reports(payload))


@router.put(
    "/reports/{report_id}/revision",
    summary="人工修订报告（整条字段 / 逐镜头字段 / 卖点举证 / 画面文字）",
    dependencies=[Depends(rate_limit("teardown.revision", limit=60))],
)
async def revise_report(
    report_id: str,
    payload: TeardownReportRevisionIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.revise_report(report_id, payload, actor))


@router.get(
    "/reports/{report_id}/originals",
    summary="报告的 AI 原值（人工修订前）",
)
async def get_report_originals(
    report_id: str,
    service: TeardownServiceDep,
    _actor: TeardownReadDep,
) -> ApiResponse[TeardownReportOriginalsOut]:
    return ApiResponse.ok(await service.get_report_originals(report_id))


@router.post(
    "/reports/{report_id}/restore",
    summary="恢复 AI 原值（字段 / 镜头 / 标签 / 段落）",
    dependencies=[Depends(rate_limit("teardown.revision", limit=60))],
)
async def restore_report(
    report_id: str,
    payload: TeardownReportRestoreIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.restore_report(report_id, payload, actor))


@router.post(
    "/reports/{report_id}/resplit",
    summary="重新拆解单个镜头（按 1–4 个断点拆成 2–5 个镜头，只重跑新镜头与综合）",
    dependencies=[Depends(rate_limit("teardown.resplit", limit=10))],
)
async def resplit_report(
    report_id: str,
    payload: TeardownReportResplitIn,
    service: TeardownServiceDep,
    _actor: TeardownManageDep,
) -> ApiResponse[ReportOut]:
    return ApiResponse.ok(await service.resplit_report(report_id, payload))


# ---------------- 产品 ----------------
@router.get("/products", summary="产品列表（含创意数）")
async def list_products(
    service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[list[TeardownProductWithCountOut]]:
    return ApiResponse.ok(await service.list_products())


@router.post(
    "/products",
    status_code=201,
    summary="新建产品",
    dependencies=[Depends(rate_limit("teardown.product.write", limit=60))],
)
async def create_product(
    payload: TeardownProductIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownProductOut]:
    return ApiResponse.ok(await service.create_product(payload))


@router.put(
    "/products/{product_id}",
    summary="编辑产品",
    dependencies=[Depends(rate_limit("teardown.product.write", limit=60))],
)
async def update_product(
    product_id: str,
    payload: TeardownProductUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownProductOut]:
    return ApiResponse.ok(await service.update_product(product_id, payload))


@router.delete(
    "/products/{product_id}",
    summary="删除产品",
    dependencies=[Depends(rate_limit("teardown.product.write", limit=30))],
)
async def delete_product(
    product_id: str, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[OkOut]:
    await service.delete_product(product_id)
    return ApiResponse.ok(OkOut())


@router.post(
    "/products/{product_id}/collect",
    summary="收录创意到产品",
    dependencies=[Depends(rate_limit("teardown.product.write", limit=60))],
)
async def collect_product(
    product_id: str,
    payload: TeardownCollectIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownUpdatedOut]:
    return ApiResponse.ok(await service.collect_product(product_id, payload))


# ---------------- 竞品 ----------------
@router.get("/competitors", summary="竞品列表（含创意/报告数）")
async def list_competitors(
    service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[list[TeardownCompetitorWithCountOut]]:
    return ApiResponse.ok(await service.list_competitors())


@router.post(
    "/competitors",
    status_code=201,
    summary="新建竞品",
    dependencies=[Depends(rate_limit("teardown.competitor.write", limit=60))],
)
async def create_competitor(
    payload: TeardownCompetitorIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownCompetitorOut]:
    return ApiResponse.ok(await service.create_competitor(payload))


@router.put(
    "/competitors/{competitor_id}",
    summary="编辑竞品",
    dependencies=[Depends(rate_limit("teardown.competitor.write", limit=60))],
)
async def update_competitor(
    competitor_id: str,
    payload: TeardownCompetitorUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownCompetitorOut]:
    return ApiResponse.ok(await service.update_competitor(competitor_id, payload))


@router.delete(
    "/competitors/{competitor_id}",
    summary="归档/恢复竞品",
    dependencies=[Depends(rate_limit("teardown.competitor.write", limit=30))],
)
async def toggle_competitor_archive(
    competitor_id: str, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownCompetitorOut]:
    return ApiResponse.ok(await service.toggle_competitor_archive(competitor_id))


@router.post(
    "/competitors/{competitor_id}/collect",
    summary="收录创意到竞品",
    dependencies=[Depends(rate_limit("teardown.competitor.write", limit=60))],
)
async def collect_competitor(
    competitor_id: str,
    payload: TeardownCollectIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownUpdatedOut]:
    return ApiResponse.ok(await service.collect_competitor(competitor_id, payload))


# ---------------- 标签 CRUD ----------------
@router.post(
    "/tag-groups/{group_id}/tags",
    status_code=201,
    summary="新增标签",
    dependencies=[Depends(rate_limit("teardown.tag.write", limit=60))],
)
async def add_tag(
    group_id: str,
    payload: TeardownTagIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownTagOut]:
    return ApiResponse.ok(await service.add_tag(group_id, payload))


@router.put(
    "/tags/{tag_id}",
    summary="编辑标签",
    dependencies=[Depends(rate_limit("teardown.tag.write", limit=60))],
)
async def update_tag(
    tag_id: str,
    payload: TeardownTagUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownTagOut]:
    return ApiResponse.ok(await service.update_tag(tag_id, payload))


@router.delete(
    "/tags/{tag_id}",
    summary="停用标签",
    dependencies=[Depends(rate_limit("teardown.tag.write", limit=60))],
)
async def delete_tag(
    tag_id: str, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[OkOut]:
    await service.delete_tag(tag_id)
    return ApiResponse.ok(OkOut())


# ---------------- 模板 CRUD ----------------
@router.post(
    "/templates",
    status_code=201,
    summary="新建拆解模板",
    dependencies=[Depends(rate_limit("teardown.template.write", limit=30))],
)
async def create_template(
    payload: TeardownTemplateIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TemplateOut]:
    return ApiResponse.ok(await service.create_template(payload))


@router.put(
    "/templates/{template_id}",
    summary="编辑拆解模板（内置模板只读）",
    dependencies=[Depends(rate_limit("teardown.template.write", limit=30))],
)
async def update_template(
    template_id: str,
    payload: TeardownTemplateUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TemplateOut]:
    return ApiResponse.ok(await service.update_template(template_id, payload))


@router.delete(
    "/templates/{template_id}",
    summary="删除拆解模板（内置模板不可删）",
    dependencies=[Depends(rate_limit("teardown.template.write", limit=30))],
)
async def delete_template(
    template_id: str, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[OkOut]:
    await service.delete_template(template_id)
    return ApiResponse.ok(OkOut())


@router.post(
    "/templates/{template_id}/duplicate",
    status_code=201,
    summary="复制拆解模板",
    dependencies=[Depends(rate_limit("teardown.template.write", limit=30))],
)
async def duplicate_template(
    template_id: str, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TemplateOut]:
    return ApiResponse.ok(await service.duplicate_template(template_id))


# ---------------- 翻拍片单 ----------------
@router.get("/remake-items", summary="翻拍片单列表")
async def list_remake_items(
    service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[list[TeardownRemakeItemOut]]:
    return ApiResponse.ok(await service.list_remake_items())


@router.post(
    "/remake-items",
    summary="加入翻拍片单",
    dependencies=[Depends(rate_limit("teardown.remake.write", limit=60))],
)
async def add_remake_items(
    payload: TeardownRemakeAddIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownRemakeAddOut]:
    return ApiResponse.ok(await service.add_remake_items(payload))


@router.delete(
    "/remake-items/{creative_item_id}",
    summary="移出翻拍片单",
    dependencies=[Depends(rate_limit("teardown.remake.write", limit=60))],
)
async def remove_remake_item(
    creative_item_id: str, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[OkOut]:
    await service.remove_remake_item(creative_item_id)
    return ApiResponse.ok(OkOut())


# ---------------- 有米云（CDP 已登录浏览器 + GraphQL） ----------------
@router.get("/creative/youmi/status", summary="有米云采集状态")
async def get_youmi_status(
    service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[TeardownYoumiStatusOut]:
    return ApiResponse.ok(await service.get_youmi_status())


@router.put(
    "/creative/youmi/status",
    summary="设置有米云采集状态",
    dependencies=[Depends(rate_limit("teardown.youmi", limit=30))],
)
async def set_youmi_status(
    payload: TeardownYoumiStatusIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownYoumiStatusOut]:
    return ApiResponse.ok(await service.set_youmi_status(payload))


@router.post(
    "/creative/youmi/search",
    summary="有米云搜索（按曝光量取前 10 条）",
    dependencies=[Depends(rate_limit("teardown.youmi", limit=30))],
)
async def search_youmi(
    payload: TeardownYoumiSearchIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownYoumiSearchOut]:
    return ApiResponse.ok(await service.search_youmi(payload))


@router.post(
    "/creative/youmi/import",
    summary="有米云导入（下载所选素材到创意库）",
    dependencies=[Depends(rate_limit("teardown.youmi", limit=30))],
)
async def import_youmi(
    payload: TeardownYoumiImportIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownYoumiImportOut]:
    return ApiResponse.ok(await service.import_youmi(actor, payload))


@router.post(
    "/creative/youmi/preview",
    summary="有米云素材视频预览（缓存并返回可播放地址）",
    dependencies=[Depends(rate_limit("teardown.youmi", limit=30))],
)
async def preview_youmi(
    payload: TeardownYoumiPreviewIn, service: TeardownServiceDep, actor: TeardownManageDep
) -> ApiResponse[TeardownYoumiPreviewOut]:
    return ApiResponse.ok(await service.youmi_preview(payload))


# ---------------- 手机看片地址 ----------------
@router.get("/lan-address", summary="手机看片局域网地址")
async def get_lan_address(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    path: Annotated[str, Query(max_length=500)] = "/",
) -> ApiResponse[TeardownLanAddressOut]:
    return ApiResponse.ok(service.lan_address(path))


# ---------------- 拆片对比 ----------------
@router.get("/compare", summary="拆片对比历史（可按报告对筛选）")
async def list_comparisons(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    left_report_id: Annotated[str, Query(alias="leftReportId", max_length=32)] = "",
    right_report_id: Annotated[str, Query(alias="rightReportId", max_length=32)] = "",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ApiResponse[list[TeardownComparisonHistoryOut]]:
    return ApiResponse.ok(
        await service.list_comparisons(
            left_report_id=left_report_id,
            right_report_id=right_report_id,
            limit=limit,
        )
    )


@router.post(
    "/compare",
    summary="创建拆片对比（异步生成结论）",
    dependencies=[Depends(rate_limit("teardown.compare", limit=20))],
)
async def create_comparison(
    payload: TeardownCompareCreateIn, service: TeardownServiceDep, actor: TeardownAnalyzeDep
) -> ApiResponse[TeardownComparisonOut]:
    return ApiResponse.ok(await service.create_comparison(payload))


@router.get("/compare/latest", summary="两条报告的最新一次对比")
async def latest_comparison(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    left_report_id: Annotated[str, Query(alias="leftReportId")] = "",
    right_report_id: Annotated[str, Query(alias="rightReportId")] = "",
) -> ApiResponse[TeardownComparisonOut | None]:
    return ApiResponse.ok(await service.latest_comparison(left_report_id, right_report_id))


@router.get("/compare/{comparison_id}", summary="拆片对比状态与结论")
async def get_comparison(
    comparison_id: str, service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[TeardownComparisonOut]:
    return ApiResponse.ok(await service.get_comparison(comparison_id))


@router.post(
    "/compare/{comparison_id}/refresh",
    summary="重新生成拆片对比",
    dependencies=[Depends(rate_limit("teardown.compare", limit=20))],
)
async def refresh_comparison(
    comparison_id: str, service: TeardownServiceDep, actor: TeardownAnalyzeDep
) -> ApiResponse[TeardownComparisonOut]:
    return ApiResponse.ok(await service.refresh_comparison(comparison_id))


# ---------------- 同款脚本 ----------------
@router.get("/reports/{report_id}/scripts", summary="该报告的脚本草稿列表（最新在前）")
async def list_report_scripts(
    report_id: str, service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[list[TeardownScriptOut]]:
    return ApiResponse.ok(await service.list_scripts_by_report(report_id))


@router.post(
    "/reports/{report_id}/scripts",
    status_code=201,
    summary="生成同款脚本草稿",
    dependencies=[Depends(rate_limit("teardown.script.generate", limit=20))],
)
async def create_script(
    report_id: str,
    payload: ScriptBriefIn,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[TeardownScriptOut]:
    return ApiResponse.ok(await service.create_script(report_id, payload))


@router.get("/scripts", summary="复刻任务列表（翻拍清单，最新在前）")
async def list_scripts(
    service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[list[TeardownScriptTaskOut]]:
    return ApiResponse.ok(await service.list_scripts())


@router.post(
    "/scripts/{script_id}/retry",
    summary="重试失败的复刻任务",
    dependencies=[Depends(rate_limit("teardown.script.generate", limit=20))],
)
async def retry_script(
    script_id: str, service: TeardownServiceDep, actor: TeardownAnalyzeDep
) -> ApiResponse[TeardownScriptTaskOut]:
    return ApiResponse.ok(await service.retry_script(script_id))


@router.get("/scripts/{script_id}", summary="同款脚本草稿详情")
async def get_script(
    script_id: str, service: TeardownServiceDep, actor: TeardownReadDep
) -> ApiResponse[TeardownScriptOut]:
    return ApiResponse.ok(await service.get_script(script_id))


@router.put(
    "/scripts/{script_id}",
    summary="保存同款脚本草稿",
    dependencies=[Depends(rate_limit("teardown.script.write", limit=60))],
)
async def update_script(
    script_id: str,
    payload: TeardownScriptUpdateIn,
    service: TeardownServiceDep,
    actor: TeardownManageDep,
) -> ApiResponse[TeardownScriptOut]:
    return ApiResponse.ok(await service.update_script(script_id, payload))


@router.post(
    "/scripts/{script_id}/package-template",
    summary="把复刻脚本的提示词封装为模板草稿（不发布、不生成）",
    dependencies=[Depends(rate_limit("teardown.script.package", limit=20))],
)
async def package_script_template(
    script_id: str,
    payload: TeardownScriptPackageIn,
    service: TeardownServiceDep,
    # 工作台侧的模板权限由 AI 工作台用该用户配置的工作台账号校验（403 会原样提示）
    actor: Annotated[CurrentUser, Depends(require("teardown:manage"))],
) -> ApiResponse[TeardownScriptOut]:
    return ApiResponse.ok(await service.package_script_template(script_id, payload, actor))


# ---------------- AI 洞察 ----------------
@router.get("/insights", summary="AI 洞察统计与已缓存结论")
async def get_insights(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    product_id: Annotated[str, Query(alias="productId", max_length=32)] = "",
    competitor_id: Annotated[str, Query(alias="competitorId", max_length=32)] = "",
    ownership_kind: Annotated[str, Query(alias="ownershipKind", max_length=16)] = "",
) -> ApiResponse[TeardownInsightOverviewOut]:
    return ApiResponse.ok(
        await service.get_insights(
            product_id=product_id,
            competitor_id=competitor_id,
            ownership_kind=ownership_kind,
        )
    )


@router.post(
    "/insights/summary",
    summary="生成 AI 洞察归纳（按筛选范围与数据指纹缓存）",
    dependencies=[Depends(rate_limit("teardown.insight", limit=10))],
)
async def create_insight_summary(
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
    product_id: Annotated[str, Query(alias="productId", max_length=32)] = "",
    competitor_id: Annotated[str, Query(alias="competitorId", max_length=32)] = "",
    ownership_kind: Annotated[str, Query(alias="ownershipKind", max_length=16)] = "",
) -> ApiResponse[TeardownInsightSummaryOut]:
    return ApiResponse.ok(
        await service.generate_insight_summary(
            product_id=product_id,
            competitor_id=competitor_id,
            ownership_kind=ownership_kind,
        )
    )


# ---------------- AI 洞察 Agent ----------------
@router.get("/insights/threads", summary="AI 洞察 Agent 对话列表")
async def list_insight_threads(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> ApiResponse[list[TeardownAgentThreadSummaryOut]]:
    return ApiResponse.ok(await service.list_agent_threads(limit=limit))


@router.post(
    "/insights/threads",
    summary="新建 AI 洞察 Agent 对话（可选带第一句问题）",
    dependencies=[Depends(rate_limit("teardown.insight.agent", limit=10))],
)
async def create_insight_thread(
    payload: TeardownAgentThreadCreateIn,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[TeardownAgentThreadOut]:
    return ApiResponse.ok(await service.create_agent_thread(payload))


@router.get("/insights/threads/{thread_id}", summary="AI 洞察 Agent 对话详情")
async def get_insight_thread(
    thread_id: str,
    service: TeardownServiceDep,
    actor: TeardownReadDep,
) -> ApiResponse[TeardownAgentThreadOut]:
    return ApiResponse.ok(await service.get_agent_thread(thread_id))


@router.post(
    "/insights/threads/{thread_id}/messages",
    summary="继续追问（入队生成回答）",
    dependencies=[Depends(rate_limit("teardown.insight.agent", limit=10))],
)
async def ask_insight_thread(
    thread_id: str,
    payload: TeardownAgentAskIn,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[TeardownAgentMessageOut]:
    return ApiResponse.ok(await service.ask_agent_thread(thread_id, payload))


@router.delete(
    "/insights/threads/{thread_id}",
    summary="删除 AI 洞察 Agent 对话（同时删消息与已存洞察）",
    dependencies=[Depends(rate_limit("teardown.insight.agent.delete", limit=20))],
)
async def delete_insight_thread(
    thread_id: str,
    service: TeardownServiceDep,
    actor: TeardownAnalyzeDep,
) -> ApiResponse[OkOut]:
    await service.delete_agent_thread(thread_id)
    return ApiResponse.ok(OkOut())


@router.get("/insights/saved", summary="已存成洞察的 AI 洞察 Agent 结论")
async def list_saved_insights(
    service: TeardownServiceDep,
    actor: TeardownReadDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 30,
) -> ApiResponse[list[TeardownAgentInsightOut]]:
    return ApiResponse.ok(await service.list_agent_insights(limit=limit))


# ---------------- LLM 配置与调试 ----------------


@router.get(
    "/llm-debug/options",
    summary="LLM 配置页：创意拆解各功能的 LLM 配置与可调试样例",
)
async def teardown_llm_debug_options(
    session: SessionDep,
    actor: TeardownLlmDebugDep,
) -> ApiResponse[TeardownLlmDebugOptionsOut]:
    return ApiResponse.ok(await llm_debug.debug_options(session))


@router.put(
    "/llm-debug/features/{feature}",
    summary="LLM 配置页：保存创意拆解某项功能的生产配置",
    dependencies=[Depends(rate_limit("teardown.llm_debug.settings", limit=60))],
)
async def teardown_llm_debug_save_feature(
    feature: str,
    payload: TeardownLlmSettingsIn,
    session: SessionDep,
    actor: TeardownLlmDebugDep,
) -> ApiResponse[TeardownLlmFeatureOut]:
    return ApiResponse.ok(await llm_debug.save_feature(session, feature, payload, actor=actor.id))


@router.post(
    "/llm-debug/run",
    summary="LLM 配置页：用样例运行一次创意拆解某项功能（不创建任务、不改生产配置）",
    dependencies=[Depends(rate_limit("teardown.llm_debug.run", limit=20))],
)
async def teardown_llm_debug_run(
    payload: TeardownLlmDebugIn,
    session: SessionDep,
    actor: TeardownLlmDebugDep,
) -> ApiResponse[TeardownLlmDebugOut]:
    return ApiResponse.ok(await llm_debug.run_debug(session, payload))


# ---------------- 导出（Phase 5.5） ----------------
def _attachment_response(data: bytes, file_name: str, media_type: str, ascii_name: str) -> Response:
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''" + quote(file_name)
    return Response(
        content=data, media_type=media_type, headers={"Content-Disposition": disposition}
    )


@router.get("/reports/{report_id}/export.xlsx", summary="导出单报告四表 Excel（xlsx）")
async def export_report_xlsx(
    report_id: str,
    session: SessionDep,
    actor: TeardownReadDep,
) -> Response:
    data, file_name = await TeardownExportService(session).report_xlsx(actor, report_id)
    return _attachment_response(data, file_name, XLSX_MEDIA_TYPE, "report-export.xlsx")


@router.get("/batches/{batch_id}/report.xlsx", summary="导出批次四表 Excel（xlsx）")
async def export_batch_xlsx(
    batch_id: str,
    session: SessionDep,
    actor: TeardownReadDep,
) -> Response:
    data, file_name = await TeardownExportService(session).batch_xlsx(actor, batch_id)
    return _attachment_response(data, file_name, XLSX_MEDIA_TYPE, "batch-report.xlsx")


@router.get("/batches/{batch_id}/export.jsonl", summary="导出批次 JSONL 台账")
async def export_batch_jsonl(
    batch_id: str,
    session: SessionDep,
    actor: TeardownReadDep,
) -> Response:
    data, file_name = await TeardownExportService(session).batch_jsonl(actor, batch_id)
    return _attachment_response(data, file_name, JSONL_MEDIA_TYPE, "batch-ledger.jsonl")
