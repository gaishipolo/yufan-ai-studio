import { api } from '@/shared/api/http';
import { uploadBlobChunked } from './chunkUpload';
import type {
  CardSubmissionCreateIn,
  CardSubmissionListOut,
  CardSubmissionOut,
  CardSubmissionResultIn,
  ComplianceCheckIn,
  ComplianceCheckListOut,
  ComplianceCheckOut,
  ComplianceRuleImportOut,
  ComplianceRuleIn,
  ComplianceRuleListOut,
  ComplianceRuleOut,
  ComplianceRuleUpdateIn,
  ReviewCommentIn,
  ReviewDecisionIn,
  ReviewOrderDetailOut,
  ReviewOrderGatesUpdateIn,
  ReviewOrderListOut,
  WorkOrderCreateIn,
  WorkOrderEligibleVersionOut,
  WorkOrderListOut,
  WorkOrderOut,
  WorkOrderSegmentsUpdateIn,
  WorkOrderUpdateIn,
  DeliverableCreateIn,
  DeliverableDetailOut,
  DeliverableListOut,
  DeliverableUpdateIn,
  DeliverableUploadOut,
  ContentScriptCreateIn,
  ContentScriptDetailOut,
  ContentScriptListOut,
  ContentScriptVersionCreateIn,
  ContentScriptVersionOut,
  ReviewDimensionOut,
  ReviewExperimentCreateIn,
  ReviewExperimentOut,
  ReviewExperimentUpdateIn,
  ReviewItemOut,
  ReviewOverviewOut,
  TeardownBatchDetailOut,
  TeardownMetricMatchOut,
  TeardownMetricPullYytIn,
  TeardownMetricPullYytOut,
  TeardownPerformanceDataOut,
  TeardownPerformanceGroupDetailOut,
  TeardownPerformanceItemOut,
  TeardownPerformanceMethodologyOut,
  TeardownPerformancePivotDetailOut,
  TeardownPerformancePivotOut,
  TeardownPerformanceReuseListOut,
  TeardownPerformanceReviewIn,
  TeardownPerformanceReviewListOut,
  TeardownPerformanceReviewOut,
  TeardownPerformanceScanOut,
  TeardownPerformanceVocabIn,
  TeardownPerformanceVocabOut,
  TeardownUploadCompleteIn,
  TeardownUploadPartOut,
  TeardownUploadPartUrlOut,
  TeardownUploadSessionOut,
  TeardownUploadStartIn,
  TeardownUploadStartOut,
  TeardownYouyouLinkIn,
} from '@/shared/api/schema';
import { USE_MOCK } from '@/shared/api/mock-adapter-loader';
import { teardownPaths as p } from './teardown.paths';
import type { YytMaterialRow } from '@app/entities/yyt/model/types';
import type {
  AgentInsight,
  AgentMessage,
  AgentThread,
  AgentThreadSummary,
  BatchReportResult,
  CaptureDeviceView,
  CaptureRequestView,
  Competitor,
  CreativeLinksResult,
  CreativeLibraryPage,
  CreativeLibraryParams,
  MixcutDraft,
  ComparisonHistoryItem,
  ComparisonView,
  CreativeItemView,
  InsightFilter,
  InsightOverview,
  InsightSummary,
  LanAddress,
  OwnershipKind,
  Product,
  RemakeItemView,
  ReportFeedbackAdminItem,
  ReportFeedbackAdminList,
  ReportFeedbackKind,
  ReportFeedbackList,
  ReportOriginals,
  ReportResplitInput,
  ReportRestoreInput,
  ReportRevisionInput,
  ReportTagUpdateInput,
  ScriptBody,
  ScriptPackageInput,
  ShareLinkView,
  ScriptBrief,
  ScriptDraft,
  ScriptTask,
  Tag,
  TeardownReportEvidence,
  TeardownReportRaw,
  TeardownTaskBatch,
  TeardownTaskBatchDetail,
  TagGroupWithTags,
  TagStage,
  TeardownItemMetricsView,
  TeardownJobList,
  TeardownReportView,
  TeardownRuleBindings,
  TeardownTemplate,
  TemplateSpec,
  YytBatchTeardownResult,
  YoumiImportResult,
  YoumiSearchMode,
  YoumiSearchResponse,
  YoumiStatus,
} from '../model/types';

/* 创意拆解工作台接口层：全部走 shared/api/http（mock 模式下由自动注册的 mock 路由拦截） */

export interface ProductWithCount extends Product {
  creativeCount: number;
}

export interface CompetitorWithCount extends Competitor {
  creativeCount: number;
  reportCount: number;
}

function libraryQuery(params?: CreativeLibraryParams): string {
  if (!params) return '';
  const query = new URLSearchParams();
  if (params.q) query.set('q', params.q);
  if (params.owner) query.set('owner', params.owner);
  if (params.productIds?.length) query.set('productIds', params.productIds.join(','));
  if (params.competitorIds?.length) query.set('competitorIds', params.competitorIds.join(','));
  if (params.ownership) query.set('ownership', params.ownership);
  if (params.origin) query.set('origin', params.origin);
  if (params.formTags?.length) query.set('formTags', params.formTags.join(','));
  if (params.techniqueTags?.length) query.set('techniqueTags', params.techniqueTags.join(','));
  if (params.customTags?.length) query.set('customTags', params.customTags.join(','));
  if (params.manualOnly) query.set('manualOnly', 'true');
  if (params.sort) query.set('sort', params.sort);
  if (params.limit != null) query.set('limit', String(params.limit));
  if (params.offset) query.set('offset', String(params.offset));
  const text = query.toString();
  return text ? '?' + text : '';
}

export const teardownApi = {
  creative: {
    list: (params?: { q?: string }) =>
      api.get<CreativeItemView[]>(p.creative.list, params?.q ? { q: params.q } : undefined),
    library: (params?: CreativeLibraryParams) =>
      api.get<CreativeLibraryPage>(p.creative.library + libraryQuery(params)),
    get: (id: string) => api.get<CreativeItemView>(p.creative.item(id)),
    remove: (id: string) => api.delete<{ ok: boolean }>(p.creative.item(id)),
    classify: (id: string, body: { productId: string | null; ownershipKind: OwnershipKind; competitorId: string | null }) =>
      api.put<CreativeItemView>(p.creative.classify(id), body),
    batchClassify: (body: {
      items: { itemId: string; revision: number }[];
      productId: string | null;
      ownershipKind: OwnershipKind;
      competitorId: string | null;
    }) => api.put<{ updated: number }>(p.creative.batchClassify, body),
    upload: async (body: {
      title: string;
      durationSec?: number;
      file?: File;
      productId?: string;
      period?: string;
    }) => {
      /* 真实后端：分块上传（可续传、>单请求上限时由配置决定；CORS 不可用回退中转），
         完成后用 uploadId 领取入创意库；纯 mock 模式保持 JSON 体。 */
      if (!USE_MOCK && body.file) {
        const up = await uploadBlobChunked(teardownApi.uploads, body.file, {
          filename: body.file.name || 'upload.mp4',
          purpose: 'creative',
        });
        const params: Record<string, string> = { title: body.title, uploadId: up.sessionId };
        if (body.productId) params.productId = body.productId;
        if (body.period) params.period = body.period;
        return api.post<CreativeItemView>(p.creative.upload, undefined, {
          params,
          timeout: 120_000,
        });
      }
      return api.post<CreativeItemView>(p.creative.upload, {
        title: body.title,
        durationSec: body.durationSec,
        productId: body.productId,
        period: body.period,
      });
    },
    metrics: (id: string) => api.get<TeardownItemMetricsView>(p.creative.itemMetrics(id)),
    linkMetric: (id: string, videoId: string) =>
      api.post<TeardownItemMetricsView>(p.creative.metricLink(id), { videoId }),
    unlinkMetric: (id: string) => api.delete<TeardownItemMetricsView>(p.creative.metricLink(id)),
    shotClip: (id: string, reportId: string, shots: number[]) =>
      api.get<Blob>(
        p.creative.shotClip(id),
        { reportId, shots: shots.join(',') },
        { responseType: 'blob', timeout: 300_000 },
      ),
    createLinks: (text: string) => api.post<CreativeLinksResult>(p.creative.links, { text }),
    /* 柚柚兔素材明细批量拆解：items 原样带上选中行（含当期投放指标），后端写投放快照、建条目、下载原片并自动拆解 */
    batchYytTeardown: (body: {
      items: YytMaterialRow[];
      startDate: string;
      endDate: string;
      authorType: number;
      authorId: string;
      authorName?: string;
      templateId?: string;
    }) => api.post<YytBatchTeardownResult>(p.creative.yytBatch, body),
    backfill: async (id: string, body: { title?: string; file: File }) => {
      if (!USE_MOCK && body.file) {
        const up = await uploadBlobChunked(teardownApi.uploads, body.file, {
          filename: body.file.name || 'upload.mp4',
          purpose: 'capture',
        });
        return api.post<CreativeItemView>(p.creative.source(id), undefined, {
          params: {
            ...(body.title ? { title: body.title } : {}),
            uploadId: up.sessionId,
          },
          timeout: 180_000,
        });
      }
      return api.post<CreativeItemView>(p.creative.source(id), { title: body.title });
    },
  },
  capture: {
    getRequest: (id: string) => api.get<CaptureRequestView>(p.capture.request(id)),
    approveRequest: (id: string) => api.post<CaptureDeviceView>(p.capture.approve(id), {}),
    rejectRequest: (id: string) => api.post<{ ok: boolean }>(p.capture.reject(id), {}),
    listDevices: () => api.get<CaptureDeviceView[]>(p.capture.devices),
    revokeDevice: (id: string) => api.delete<CaptureDeviceView>(p.capture.device(id)),
  },
  youmi: {
    // 状态检测可能触发自动拉起 Chrome 与自动登录，耗时会超过默认 20s
    status: () =>
      api.get<{ status: YoumiStatus }>(p.youmi.status, undefined, { timeout: 60_000 }),
    setStatus: (status: YoumiStatus) =>
      api.put<{ status: YoumiStatus }>(p.youmi.status, { status }, { timeout: 60_000 }),
    search: (body: {
      mode: YoumiSearchMode;
      query?: string;
      type?: string;
      page?: number;
      category?: string;
    }) => api.post<YoumiSearchResponse>(p.youmi.search, body, { timeout: 60_000 }),
    importItems: (body: {
      items: { externalId: string; title?: string }[];
      mode?: YoumiSearchMode;
      query?: string;
      type?: string;
      category?: string;
    }) => api.post<{ results: YoumiImportResult[] }>(p.youmi.importItems, body, { timeout: 180_000 }),
    previewVideo: (body: {
      externalId: string;
      mode?: YoumiSearchMode;
      query?: string;
      type?: string;
      category?: string;
    }) => api.post<{ url: string; title?: string }>(p.youmi.preview, body, { timeout: 300_000 }),
  },
  products: {
    list: () => api.get<ProductWithCount[]>(p.products.list),
    create: (body: { name: string; note?: string }) => api.post<Product>(p.products.list, body),
    update: (id: string, body: { name: string; note?: string }) => api.put<Product>(p.products.item(id), body),
    remove: (id: string) => api.delete<{ ok: boolean }>(p.products.item(id)),
    collect: (id: string, creativeIds: string[]) => api.post<{ updated: number }>(p.products.collect(id), { creativeIds }),
  },
  competitors: {
    list: () => api.get<CompetitorWithCount[]>(p.competitors.list),
    create: (body: { name: string; shopAccount?: string; douyinUrl?: string; note?: string }) =>
      api.post<Competitor>(p.competitors.list, body),
    update: (id: string, body: { name?: string; shopAccount?: string; douyinUrl?: string; note?: string }) =>
      api.put<Competitor>(p.competitors.item(id), body),
    toggleArchive: (id: string) => api.delete<Competitor>(p.competitors.item(id)),
    collect: (id: string, creativeIds: string[]) => api.post<{ updated: number }>(p.competitors.collect(id), { creativeIds }),
  },
  tags: {
    groups: () => api.get<TagGroupWithTags[]>(p.tags.groups),
    add: (groupId: string, body: { name: string; stage?: TagStage }) => api.post<Tag>(p.tags.add(groupId), body),
    update: (tagId: string, body: { name?: string; stage?: TagStage }) => api.put<Tag>(p.tags.item(tagId), body),
    remove: (tagId: string) => api.delete<{ ok: boolean }>(p.tags.item(tagId)),
  },
  templates: {
    list: () => api.get<TeardownTemplate[]>(p.templates.list),
    create: (body: { name: string; description?: string; spec: TemplateSpec }) =>
      api.post<TeardownTemplate>(p.templates.list, body),
    update: (id: string, body: { name?: string; description?: string; spec: TemplateSpec }) =>
      api.put<TeardownTemplate>(p.templates.item(id), body),
    remove: (id: string) => api.delete<{ ok: boolean }>(p.templates.item(id)),
    duplicate: (id: string) => api.post<TeardownTemplate>(p.templates.duplicate(id), {}),
  },
  rules: {
    bindings: () => api.get<TeardownRuleBindings>(p.rules.bindings),
    setBinding: (body: { productId: string; templateId: string }) =>
      api.put<TeardownRuleBindings>(p.rules.bindings, body),
    deleteBinding: (productId: string) =>
      api.delete<TeardownRuleBindings>(p.rules.bindings, undefined, {
        params: { productId },
      }),
  },
  reports: {
    listByItem: (itemId: string) => api.get<TeardownReportView[]>(p.reports.listByItem(itemId)),
    get: (id: string) => api.get<TeardownReportView>(p.reports.item(id)),
    /* 继续拆解：仅失败报告可续跑（复用已完成的转写与逐镜头结果），原地续跑 */
    resume: (id: string) => api.post<TeardownReportView>(p.reports.resume(id), {}),
    /* 补跑失败镜头：只重跑已完成报告里的 vision_failed 镜头并重算综合 */
    retryFailedShots: (id: string) =>
      api.post<TeardownReportView>(p.reports.retryFailedShots(id), {}),
    create: (itemId: string, body: { templateId: string }) =>
      api.post<TeardownReportView>(p.reports.create(itemId), body),
    updateTags: (id: string, body: ReportTagUpdateInput) => api.put<TeardownReportView>(p.reports.tags(id), body),
    revise: (id: string, body: ReportRevisionInput) => api.put<TeardownReportView>(p.reports.revise(id), body),
    originals: (id: string) => api.get<ReportOriginals>(p.reports.originals(id)),
    restore: (id: string, body: ReportRestoreInput) => api.post<TeardownReportView>(p.reports.restore(id), body),
    resplit: (id: string, body: ReportResplitInput) =>
      api.post<TeardownReportView>(p.reports.resplit(id), body),
    raw: (id: string) => api.get<TeardownReportRaw>(p.reports.raw(id)),
    evidence: (id: string) => api.get<TeardownReportEvidence>(p.reports.evidence(id)),
    /* 报告整体结果的反馈：点赞/点踩互斥二选一；点踩可选填评价；再次提交是修改/切换；取消删自己的那条 */
    feedback: (id: string) => api.get<ReportFeedbackList>(p.reports.feedback(id)),
    setFeedback: (id: string, body: { kind: ReportFeedbackKind; comment?: string }) =>
      api.put<ReportFeedbackList>(p.reports.feedback(id), body),
    clearFeedback: (id: string) => api.delete<ReportFeedbackList>(p.reports.feedback(id)),
    createBatch: (body: { itemIds: string[]; templateId: string }) =>
      api.post<BatchReportResult>(p.reports.batch, body),
    mixcutDraft: (reportId: string) =>
      api.get<MixcutDraft>(p.reports.mixcutDraft(reportId)),
  },
  compare: {
    list: (params?: { leftReportId?: string; rightReportId?: string }) => {
      const query: Record<string, unknown> = {};
      if (params?.leftReportId) query.leftReportId = params.leftReportId;
      if (params?.rightReportId) query.rightReportId = params.rightReportId;
      return api.get<ComparisonHistoryItem[]>(
        p.compare.list,
        Object.keys(query).length ? query : undefined,
      );
    },
    create: (body: { leftReportId: string; rightReportId: string }) => api.post<ComparisonView>(p.compare.create, body),
    get: (id: string) => api.get<ComparisonView>(p.compare.item(id)),
    latest: (leftReportId: string, rightReportId: string) =>
      api.get<ComparisonView | null>(p.compare.latest, { leftReportId, rightReportId }),
    refresh: (id: string) => api.post<ComparisonView>(p.compare.refresh(id), {}),
  },
  remake: {
    list: () => api.get<RemakeItemView[]>(p.remake.list),
    add: (creativeIds: string[]) => api.post<{ added: number; already: number }>(p.remake.list, { creativeIds }),
    remove: (creativeItemId: string) => api.delete<{ ok: boolean }>(p.remake.item(creativeItemId)),
  },
  scripts: {
    list: () => api.get<ScriptTask[]>(p.scripts.list),
    listByReport: (reportId: string) => api.get<ScriptDraft[]>(p.reports.scripts(reportId)),
    create: (reportId: string, brief: ScriptBrief) =>
      api.post<ScriptDraft>(p.reports.scripts(reportId), brief),
    get: (id: string) => api.get<ScriptDraft>(p.scripts.item(id)),
    update: (id: string, script: ScriptBody) => api.put<ScriptDraft>(p.scripts.item(id), { script }),
    retry: (id: string) => api.post<ScriptTask>(p.scripts.retry(id), {}),
    package: (id: string, body: ScriptPackageInput) =>
      api.post<ScriptDraft>(p.scripts.package(id), body),
  },
  mobile: {
    lanAddress: (path: string) => api.get<LanAddress>(p.mobile.lanAddress, { path }),
  },
  /* 运维面板闭环：点踩反馈队列与处理（page:ops 权限） */
  feedback: {
    list: (params?: { status?: 'open' | 'handled' | 'all' }) =>
      api.get<ReportFeedbackAdminList>(p.feedback.list, params),
    handle: (id: string, body: { handled: boolean; note?: string }) =>
      api.put<ReportFeedbackAdminItem>(p.feedback.handle(id), body),
  },
  insights: {
    overview: (filter?: InsightFilter) =>
      api.get<InsightOverview>(p.insight.overview, insightParams(filter)),
    summarize: (filter?: InsightFilter) =>
      api.post<InsightSummary>(p.insight.summarize, {}, {
        params: insightParams(filter),
        timeout: 180_000,
      }),
  },
  uploads: {
    start: (body: TeardownUploadStartIn) =>
      api.post<TeardownUploadStartOut>(p.uploads.start, body),
    partUrls: (sessionId: string, partNumbers: number[]) =>
      api.post<TeardownUploadPartUrlOut>(p.uploads.partUrls(sessionId), { partNumbers }),
    relayPart: (sessionId: string, partNumber: number, chunk: Blob) =>
      api.put<TeardownUploadPartOut>(p.uploads.relayPart(sessionId, partNumber), chunk, {
        headers: { 'Content-Type': 'application/octet-stream' },
        timeout: 120_000,
      }),
    fallback: (sessionId: string) =>
      api.post<TeardownUploadStartOut>(p.uploads.fallback(sessionId), {}),
    complete: (sessionId: string, body: TeardownUploadCompleteIn) =>
      api.post<TeardownUploadSessionOut>(p.uploads.complete(sessionId), body),
    abort: (sessionId: string) =>
      api.post<TeardownUploadSessionOut>(p.uploads.abort(sessionId), {}),
  },
  youyou: {
    linkBatch: (body: TeardownYouyouLinkIn) =>
      api.post<TeardownBatchDetailOut>(p.youyou.links, body),
  },
  performance: {
    data: (params: Record<string, unknown>) =>
      api.get<TeardownPerformanceDataOut>(p.performance.data, params),
    pivot: (params: Record<string, unknown>) =>
      api.get<TeardownPerformancePivotOut>(p.performance.pivot, params),
    pivotCell: (params: Record<string, unknown>) =>
      api.get<TeardownPerformancePivotDetailOut>(p.performance.pivotCell, params),
    item: (params: Record<string, unknown>) =>
      api.get<TeardownPerformanceItemOut>(p.performance.item, params),
    group: (params: Record<string, unknown>) =>
      api.get<TeardownPerformanceGroupDetailOut>(p.performance.group, params),
    reuse: (params?: Record<string, unknown>) =>
      api.get<TeardownPerformanceReuseListOut>(p.performance.reuse, params),
    methodology: () =>
      api.get<TeardownPerformanceMethodologyOut>(p.performance.methodology),
    vocab: () => api.get<TeardownPerformanceVocabOut>(p.performance.vocab),
    saveVocab: (body: TeardownPerformanceVocabIn) =>
      api.put<TeardownPerformanceVocabOut>(p.performance.vocab, body),
    review: (body: TeardownPerformanceReviewIn) =>
      api.post<TeardownPerformanceReviewOut>(p.performance.review, body),
    reviews: (params: { reportId: string; shotIndex: number; version?: string }) =>
      api.get<TeardownPerformanceReviewListOut>(p.performance.reviews, params),
    scan: () => api.post<TeardownPerformanceScanOut>(p.performance.scan, {}),
    metricsTemplate: () =>
      api.get<Blob>(p.performance.metricsTemplate, undefined, { responseType: 'blob' }),
    importMetricsExcel: (
      file: File,
      meta: { periodStart: string; periodEnd: string; period?: string; includeUnspent?: boolean },
    ) =>
      api.post<TeardownBatchDetailOut>(p.performance.metricsImport, file, {
        headers: {
          'Content-Type':
            file.type || 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          'X-File-Name': encodeURIComponent(file.name),
          'X-Period-Start': meta.periodStart,
          'X-Period-End': meta.periodEnd,
          ...(meta.period ? { 'X-Period': encodeURIComponent(meta.period) } : {}),
          ...(meta.includeUnspent ? { 'X-Include-Unspent': '1' } : {}),
        },
        timeout: 120_000,
      }),
    pullMetrics: (body: TeardownMetricPullYytIn) =>
      api.post<TeardownMetricPullYytOut>(p.performance.metricsPull, body),
    matchMetrics: () => api.post<TeardownMetricMatchOut>(p.performance.metricsMatch, {}),
  },
  insightAgent: {
    threads: () => api.get<AgentThreadSummary[]>(p.insightAgent.threads),
    createThread: (body: {
      productId?: string;
      competitorId?: string;
      ownershipKind?: string;
      itemIds?: string[];
      question?: string;
    }) => api.post<AgentThread>(p.insightAgent.threads, body),
    getThread: (id: string) => api.get<AgentThread>(p.insightAgent.thread(id)),
    ask: (id: string, question: string) =>
      api.post<AgentMessage>(p.insightAgent.messages(id), { question }),
    saved: () => api.get<AgentInsight[]>(p.insightAgent.saved),
    deleteThread: (id: string) => api.delete<{ ok: boolean }>(p.insightAgent.thread(id)),
  },
  shareLinks: {
    list: () => api.get<ShareLinkView[]>(p.shareLinks),
    create: (body: {
      scopeType: 'all' | 'items';
      itemIds?: string[];
      writable?: boolean;
      expiresInHours?: number | null;
      label?: string;
    }) => api.post<ShareLinkView>(p.shareLinks, body),
    revoke: (id: string) => api.post<ShareLinkView>(p.shareLinkRevoke(id), {}),
  },
  jobs: {
    list: (status?: string) =>
      api.get<TeardownJobList>(p.jobs.list, status ? { status } : undefined),
  },
  batches: {
    list: (params?: { q?: string; limit?: number }) => {
      const query: Record<string, unknown> = {};
      if (params?.q) query.q = params.q;
      if (params?.limit) query.limit = params.limit;
      return api.get<TeardownTaskBatch[]>(
        p.batches.list,
        Object.keys(query).length ? query : undefined,
      );
    },
    get: (id: string, params?: { state?: string; q?: string }) => {
      const query: Record<string, unknown> = {};
      if (params?.state) query.state = params.state;
      if (params?.q) query.q = params.q;
      return api.get<TeardownTaskBatchDetail>(
        p.batches.item(id),
        Object.keys(query).length ? query : undefined,
      );
    },
  },
  review: {
    overview: (params: Record<string, unknown>) =>
      api.get<ReviewOverviewOut>(p.review.overview, params),
    dimension: (params: Record<string, unknown>) =>
      api.get<ReviewDimensionOut>(p.review.dimension, params),
    item: (itemId: string, params: Record<string, unknown>) =>
      api.get<ReviewItemOut>(p.review.item(itemId), params),
    experiments: (params?: Record<string, unknown>) =>
      api.get<ReviewExperimentOut[]>(p.review.experiments, params),
    createExperiment: (body: ReviewExperimentCreateIn) =>
      api.post<ReviewExperimentOut>(p.review.experiments, body),
    updateExperiment: (experimentId: string, body: ReviewExperimentUpdateIn) =>
      api.patch<ReviewExperimentOut>(p.review.experiment(experimentId), body),
    deleteExperiment: (experimentId: string) =>
      api.delete<{ ok: boolean }>(p.review.experiment(experimentId)),
  },
  contentScripts: {
    list: (params?: Record<string, unknown>) =>
      api.get<ContentScriptListOut>(p.contentScripts.list, params),
    create: (body: ContentScriptCreateIn) =>
      api.post<ContentScriptDetailOut>(p.contentScripts.create, body),
    get: (id: string) => api.get<ContentScriptDetailOut>(p.contentScripts.item(id)),
    createVersion: (id: string, body: ContentScriptVersionCreateIn) =>
      api.post<ContentScriptDetailOut>(p.contentScripts.versions(id), body),
    version: (id: string, versionId: string) =>
      api.get<ContentScriptVersionOut>(p.contentScripts.version(id, versionId)),
  },
  compliance: {
    listRules: (params?: Record<string, unknown>) =>
      api.get<ComplianceRuleListOut>(p.compliance.rules, params),
    createRule: (body: ComplianceRuleIn) =>
      api.post<ComplianceRuleOut>(p.compliance.rules, body),
    updateRule: (id: string, body: ComplianceRuleUpdateIn) =>
      api.patch<ComplianceRuleOut>(p.compliance.rule(id), body),
    importRules: (file: File) =>
      api.post<ComplianceRuleImportOut>(p.compliance.rulesImport, file, {
        headers: {
          'Content-Type':
            file.name.toLowerCase().endsWith('.csv')
              ? file.type || 'text/csv'
              : file.type || 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          'X-File-Name': encodeURIComponent(file.name),
        },
        timeout: 60_000,
      }),
    runCheck: (body: ComplianceCheckIn) =>
      api.post<ComplianceCheckOut>(p.compliance.checks, body),
    listChecks: (params?: Record<string, unknown>) =>
      api.get<ComplianceCheckListOut>(p.compliance.checks, params),
    getCheck: (id: string) => api.get<ComplianceCheckOut>(p.compliance.check(id)),
    listSubmissions: (params?: Record<string, unknown>) =>
      api.get<CardSubmissionListOut>(p.compliance.submissions, params),
    createSubmission: (body: CardSubmissionCreateIn) =>
      api.post<CardSubmissionOut>(p.compliance.submissions, body),
    getSubmission: (id: string) =>
      api.get<CardSubmissionOut>(p.compliance.submission(id)),
    submitResult: (id: string, body: CardSubmissionResultIn) =>
      api.post<CardSubmissionOut>(p.compliance.submissionResult(id), body),
  },

  reviewOrders: {
    list: (params?: Record<string, unknown>) =>
      api.get<ReviewOrderListOut>(p.reviewOrders.list, params),
    get: (id: string) => api.get<ReviewOrderDetailOut>(p.reviewOrders.item(id)),
    claim: (id: string) =>
      api.post<ReviewOrderDetailOut>(p.reviewOrders.claim(id)),
    updateGates: (id: string, body: ReviewOrderGatesUpdateIn) =>
      api.patch<ReviewOrderDetailOut>(p.reviewOrders.gates(id), body),
    addComment: (id: string, body: ReviewCommentIn) =>
      api.post<ReviewOrderDetailOut>(p.reviewOrders.comments(id), body),
    deleteComment: (id: string, commentId: string) =>
      api.delete<ReviewOrderDetailOut>(p.reviewOrders.comment(id, commentId)),
    decide: (id: string, body: ReviewDecisionIn) =>
      api.post<ReviewOrderDetailOut>(p.reviewOrders.decision(id), body),
  },

  workOrders: {
    list: (params?: Record<string, unknown>) =>
      api.get<WorkOrderListOut>(p.workOrders.list, params),
    eligible: () => api.get<WorkOrderEligibleVersionOut[]>(p.workOrders.eligible),
    create: (body: WorkOrderCreateIn) =>
      api.post<WorkOrderOut>(p.workOrders.create, body),
    get: (id: string) => api.get<WorkOrderOut>(p.workOrders.item(id)),
    update: (id: string, body: WorkOrderUpdateIn) =>
      api.patch<WorkOrderOut>(p.workOrders.item(id), body),
    updateSegments: (id: string, body: WorkOrderSegmentsUpdateIn) =>
      api.patch<WorkOrderOut>(p.workOrders.segments(id), body),
  },

  deliverables: {
    list: (params?: Record<string, unknown>) =>
      api.get<DeliverableListOut>(p.deliverables.list, params),
    uploadFile: (file: File) =>
      api.post<DeliverableUploadOut>(p.deliverables.upload, file, {
        headers: {
          'Content-Type': file.type || 'application/octet-stream',
          'X-File-Name': encodeURIComponent(file.name),
        },
        timeout: 600_000,
      }),
    create: (body: DeliverableCreateIn) =>
      api.post<DeliverableDetailOut>(p.deliverables.create, body),
    get: (id: string) => api.get<DeliverableDetailOut>(p.deliverables.item(id)),
    update: (id: string, body: DeliverableUpdateIn) =>
      api.patch<DeliverableDetailOut>(p.deliverables.item(id), body),
    file: (id: string) =>
      api.get<Blob>(p.deliverables.file(id), undefined, {
        responseType: 'blob',
        timeout: 300_000,
      }),
  },

  exports: {
    reportXlsx: (reportId: string) =>
      api.get<Blob>(p.exports.reportXlsx(reportId), undefined, { responseType: 'blob', timeout: 120_000 }),
    batchXlsx: (batchId: string) =>
      api.get<Blob>(p.exports.batchXlsx(batchId), undefined, { responseType: 'blob', timeout: 120_000 }),
    batchJsonl: (batchId: string) =>
      api.get<Blob>(p.exports.batchJsonl(batchId), undefined, { responseType: 'blob', timeout: 120_000 }),
  },
};

function insightParams(filter?: InsightFilter): Record<string, unknown> | undefined {
  if (!filter) return undefined;
  const params: Record<string, unknown> = {};
  if (filter.productId) params.productId = filter.productId;
  if (filter.competitorId) params.competitorId = filter.competitorId;
  if (filter.ownershipKind) params.ownershipKind = filter.ownershipKind;
  return Object.keys(params).length > 0 ? params : undefined;
}
