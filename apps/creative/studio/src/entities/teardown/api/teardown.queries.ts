import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  CardSubmissionCreateIn,
  CardSubmissionResultIn,
  ComplianceCheckIn,
  ComplianceRuleIn,
  ComplianceRuleUpdateIn,
  ReviewCommentIn,
  ReviewDecisionIn,
  ReviewOrderGatesUpdateIn,
  WorkOrderCreateIn,
  WorkOrderSegmentsUpdateIn,
  WorkOrderUpdateIn,
  DeliverableCreateIn,
  DeliverableUpdateIn,
  ContentScriptCreateIn,
  ContentScriptVersionCreateIn,
  ReviewExperimentCreateIn,
  ReviewExperimentUpdateIn,
  TeardownMetricPullYytIn,
  TeardownPerformanceReviewIn,
  TeardownPerformanceVocabIn,
} from '@/shared/api/schema';
import { teardownApi } from './teardown.api';
import type {
  AgentMessage,
  AgentThread,
  CaptureDeviceView,
  ComparisonView,
  CreativeLinksResult,
  CreativeItemView,
  CreativeLibraryParams,
  InsightFilter,
  InsightOverview,
  InsightSummary,
  OwnershipKind,
  ReportRestoreInput,
  ReportRevisionInput,
  ReportTagUpdateInput,
  ScriptBody,
  ScriptDraft,
  ScriptBrief,
  ScriptPackageInput,
  ShareLinkView,
  TagStage,
  TeardownItemMetricsView,
  TeardownJobList,
  TeardownReportView,
  TeardownReportEvidence,
  TeardownReportRaw,
  TeardownRuleBindings,
  TeardownTaskBatch,
  TeardownTaskBatchDetail,
  TemplateSpec,
  YoumiSearchMode,
  YoumiStatus,
} from '../model/types';

export const teardownKeys = {
  items: ['teardown', 'items'] as const,
  captureRequest: (id: string) => ['teardown', 'capture-request', id] as const,
  captureDevices: ['teardown', 'capture-devices'] as const,
  item: (id: string) => ['teardown', 'item', id] as const,
  youmiStatus: ['teardown', 'youmi-status'] as const,
  products: ['teardown', 'products'] as const,
  competitors: ['teardown', 'competitors'] as const,
  tagGroups: ['teardown', 'tag-groups'] as const,
  templates: ['teardown', 'templates'] as const,
  ruleBindings: ['teardown', 'rule-bindings'] as const,
  itemMetrics: (id: string) => ['teardown', 'item-metrics', id] as const,
  reports: (itemId: string) => ['teardown', 'reports', itemId] as const,
  report: (id: string) => ['teardown', 'report', id] as const,
  reportOriginals: (id: string) => ['teardown', 'report-originals', id] as const,
  mixcutDraft: (id: string) => ['teardown', 'mixcut-draft', id] as const,
  reportFeedback: (id: string) => ['teardown', 'report-feedback', id] as const,
  feedbackAdminRoot: ['teardown', 'feedback-admin'] as const,
  feedbackAdmin: (status: string) => ['teardown', 'feedback-admin', status] as const,
  compareRoot: ['teardown', 'compare'] as const,
  compare: (id: string) => ['teardown', 'compare', id] as const,
  compareLatestRoot: ['teardown', 'compare-latest'] as const,
  compareHistoryRoot: ['teardown', 'compare-history'] as const,
  compareHistory: ['teardown', 'compare-history'] as const,
  compareLatest: (left: string, right: string) => ['teardown', 'compare-latest', left, right] as const,
  remake: ['teardown', 'remake'] as const,
  script: (id: string) => ['teardown', 'script', id] as const,
  scriptTasks: ['teardown', 'scripts'] as const,
  scriptsByReport: (reportId: string) => ['teardown', 'scripts', reportId] as const,
  lan: (path: string) => ['teardown', 'lan', path] as const,
  insightRoot: ['teardown', 'insight'] as const,
  insightAgentThreads: ['teardown', 'insight-agent', 'threads'] as const,
  insightAgentThread: (id: string) => ['teardown', 'insight-agent', 'thread', id] as const,
  insightAgentSaved: ['teardown', 'insight-agent', 'saved'] as const,
  shareLinks: ['teardown', 'share-links'] as const,
  jobsRoot: ['teardown', 'jobs'] as const,
  jobs: (status: string) => ['teardown', 'jobs', status] as const,
  taskBatches: (q: string) => ['teardown', 'task-batches', q] as const,
  taskBatch: (id: string, state: string, q: string) =>
    ['teardown', 'task-batch', id, state, q] as const,
  reportRaw: (id: string) => ['teardown', 'report-raw', id] as const,
  reportEvidence: (id: string) => ['teardown', 'report-evidence', id] as const,
  insight: (filter?: InsightFilter) =>
    [
      'teardown',
      'insight',
      filter?.productId ?? '',
      filter?.competitorId ?? '',
      filter?.ownershipKind ?? '',
    ] as const,
};

/* ---------------- 创意库 ---------------- */

function hasActiveCreativeItem(items: CreativeItemView[]): boolean {
  return items.some(
    (i) =>
      i.status === 'analyzing' ||
      i.status === 'importing' ||
      i.playbackStatus === 'pending' ||
      i.playbackStatus === 'processing' ||
      i.sourceMeta?.download === 'queued' ||
      i.sourceMeta?.download === 'downloading',
  );
}

export function useCreativeItems(params?: { q?: string }) {
  const q = params?.q?.trim() ?? '';
  return useQuery({
    queryKey: [...teardownKeys.items, q] as const,
    queryFn: () => teardownApi.creative.list(q ? { q } : undefined),
    refetchInterval: (query) =>
      hasActiveCreativeItem(query.state.data ?? []) ? 3000 : false,
  });
}

/** 创意库分页列表（服务端筛选/分页/分面计数）；只对当前页里有进行中条目时 3 秒轮询。 */
export function useCreativeLibrary(params: CreativeLibraryParams) {
  return useQuery({
    queryKey: [...teardownKeys.items, 'library', params] as const,
    queryFn: () => teardownApi.creative.library(params),
    placeholderData: (prev) => prev,
    refetchInterval: (query) =>
      hasActiveCreativeItem(query.state.data?.items ?? []) ? 3000 : false,
  });
}

export function useImportLinks() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (text: string) => teardownApi.creative.createLinks(text),
    onSuccess: (_data: CreativeLinksResult) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useYytBatchTeardown() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Parameters<typeof teardownApi.creative.batchYytTeardown>[0]) =>
      teardownApi.creative.batchYytTeardown(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useBackfillCreative() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { itemId: string; file: File; title?: string }) =>
      teardownApi.creative.backfill(vars.itemId, { file: vars.file, title: vars.title }),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.item(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}


export function useCaptureRequest(requestId: string | null) {
  return useQuery({
    queryKey: teardownKeys.captureRequest(requestId ?? ''),
    queryFn: () => teardownApi.capture.getRequest(requestId as string),
    enabled: Boolean(requestId),
    retry: false,
  });
}

export function useApproveCaptureRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (requestId: string) => teardownApi.capture.approveRequest(requestId),
    onSuccess: (_data: CaptureDeviceView, requestId: string) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.captureRequest(requestId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.captureDevices });
    },
  });
}

export function useRejectCaptureRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (requestId: string) => teardownApi.capture.rejectRequest(requestId),
    onSuccess: (_data: { ok: boolean }, requestId: string) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.captureRequest(requestId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.captureDevices });
    },
  });
}

export function useCaptureDevices(enabled = true) {
  return useQuery({
    queryKey: teardownKeys.captureDevices,
    queryFn: teardownApi.capture.listDevices,
    enabled,
  });
}

export function useRevokeCaptureDevice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (deviceId: string) => teardownApi.capture.revokeDevice(deviceId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.captureDevices });
    },
  });
}

export function useCreativeItem(id: string | undefined) {
  return useQuery({
    queryKey: teardownKeys.item(id ?? ''),
    queryFn: () => teardownApi.creative.get(id as string),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const status = query.state.data?.playbackStatus;
      const download = query.state.data?.sourceMeta?.download;
      return status === 'pending' ||
        status === 'processing' ||
        download === 'queued' ||
        download === 'downloading'
        ? 3000
        : false;
    },
  });
}

export function useDeleteCreative() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.creative.remove(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.products });
      void qc.invalidateQueries({ queryKey: teardownKeys.competitors });
      void qc.invalidateQueries({ queryKey: teardownKeys.remake });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightRoot });
    },
  });
}

export function useClassifyCreative() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; productId: string | null; ownershipKind: OwnershipKind; competitorId: string | null }) =>
      teardownApi.creative.classify(vars.id, { productId: vars.productId, ownershipKind: vars.ownershipKind, competitorId: vars.competitorId }),
    onSuccess: (data: CreativeItemView) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.id) });
      void qc.invalidateQueries({ queryKey: teardownKeys.products });
      void qc.invalidateQueries({ queryKey: teardownKeys.competitors });
    },
  });
}

export function useBatchClassifyCreative() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      items: { itemId: string; revision: number }[];
      productId: string | null;
      ownershipKind: OwnershipKind;
      competitorId: string | null;
    }) => teardownApi.creative.batchClassify(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.products });
      void qc.invalidateQueries({ queryKey: teardownKeys.competitors });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.remake });
    },
    onError: () => {
      // 冲突 / 校验失败时把列表刷新到最新版本，便于用户按新 revision 重新提交
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useUploadCreative() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      title: string;
      durationSec?: number;
      file?: File;
      productId?: string;
      period?: string;
    }) => teardownApi.creative.upload(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

/* ---------------- 有米云 ---------------- */

export function useYoumiStatus(enabled = true) {
  return useQuery({
    queryKey: teardownKeys.youmiStatus,
    queryFn: teardownApi.youmi.status,
    enabled,
    // 状态接口只回快照；后端返回 starting 表示浏览器拉起 / 自动登录正在后台跑，
    // 只在 starting 时短轮询等结果，变成 connected / expired / disabled 就停下
    refetchInterval: (query) =>
      enabled && query.state.data?.status === 'starting' ? 2000 : false,
  });
}

export function useSetYoumiStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (status: YoumiStatus) => teardownApi.youmi.setStatus(status),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.youmiStatus, data);
    },
  });
}

export function useYoumiSearch() {
  return useMutation({
    mutationFn: (body: {
      mode: YoumiSearchMode;
      query?: string;
      type?: string;
      page?: number;
      category?: string;
    }) => teardownApi.youmi.search(body),
  });
}

export function useYoumiPreview() {
  return useMutation({
    mutationFn: (body: {
      externalId: string;
      mode?: YoumiSearchMode;
      query?: string;
      type?: string;
      category?: string;
    }) => teardownApi.youmi.previewVideo(body),
  });
}

export function useYoumiImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      items: { externalId: string; title?: string }[];
      mode?: YoumiSearchMode;
      query?: string;
      type?: string;
      category?: string;
    }) => teardownApi.youmi.importItems(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

/* ---------------- 产品 / 竞品 ---------------- */

export function useProducts() {
  return useQuery({ queryKey: teardownKeys.products, queryFn: teardownApi.products.list });
}
export function useCreateProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; note?: string }) => teardownApi.products.create(body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.products }),
  });
}
export function useUpdateProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; name: string; note?: string }) => teardownApi.products.update(vars.id, { name: vars.name, note: vars.note }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.products });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}
export function useDeleteProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.products.remove(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.products }),
  });
}
export function useCollectProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; creativeIds: string[] }) => teardownApi.products.collect(vars.id, vars.creativeIds),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.products });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useCompetitors() {
  return useQuery({ queryKey: teardownKeys.competitors, queryFn: teardownApi.competitors.list });
}
export function useCreateCompetitor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; shopAccount?: string; douyinUrl?: string; note?: string }) => teardownApi.competitors.create(body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.competitors }),
  });
}
export function useUpdateCompetitor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; name?: string; shopAccount?: string; douyinUrl?: string; note?: string }) =>
      teardownApi.competitors.update(vars.id, { name: vars.name, shopAccount: vars.shopAccount, douyinUrl: vars.douyinUrl, note: vars.note }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.competitors });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}
export function useToggleCompetitor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.competitors.toggleArchive(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.competitors });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}
export function useCollectCompetitor() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; creativeIds: string[] }) => teardownApi.competitors.collect(vars.id, vars.creativeIds),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.competitors });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

/* ---------------- 标签 ---------------- */

export function useTagGroups() {
  return useQuery({ queryKey: teardownKeys.tagGroups, queryFn: teardownApi.tags.groups });
}
export function useAddTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { groupId: string; name: string; stage?: TagStage }) => teardownApi.tags.add(vars.groupId, { name: vars.name, stage: vars.stage }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.tagGroups }),
  });
}
export function useUpdateTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { tagId: string; name?: string; stage?: TagStage }) => teardownApi.tags.update(vars.tagId, { name: vars.name, stage: vars.stage }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.tagGroups }),
  });
}
export function useDeleteTag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tagId: string) => teardownApi.tags.remove(tagId),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.tagGroups }),
  });
}

/* ---------------- 模板 ---------------- */

export function useTemplates() {
  return useQuery({ queryKey: teardownKeys.templates, queryFn: teardownApi.templates.list });
}
export function useCreateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; description?: string; spec: TemplateSpec }) => teardownApi.templates.create(body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.templates }),
  });
}
export function useUpdateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; name?: string; description?: string; spec: TemplateSpec }) =>
      teardownApi.templates.update(vars.id, { name: vars.name, description: vars.description, spec: vars.spec }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.templates }),
  });
}
export function useDeleteTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.templates.remove(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.templates }),
  });
}
export function useDuplicateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.templates.duplicate(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.templates }),
  });
}

/* ---------------- 规则绑定（公司默认 / 按商品默认） ---------------- */

export function useRuleBindings() {
  return useQuery({ queryKey: teardownKeys.ruleBindings, queryFn: teardownApi.rules.bindings });
}
export function useSetRuleBinding() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { productId: string; templateId: string }) =>
      teardownApi.rules.setBinding(body),
    onSuccess: (data: TeardownRuleBindings) => {
      qc.setQueryData(teardownKeys.ruleBindings, data);
    },
  });
}
export function useDeleteRuleBinding() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (productId: string) => teardownApi.rules.deleteBinding(productId),
    onSuccess: (data: TeardownRuleBindings) => {
      qc.setQueryData(teardownKeys.ruleBindings, data);
    },
  });
}

/* ---------------- 投放数据（单条条目） ---------------- */

export function useItemMetrics(itemId: string | undefined) {
  return useQuery({
    queryKey: teardownKeys.itemMetrics(itemId ?? ''),
    queryFn: () => teardownApi.creative.metrics(itemId as string),
    enabled: Boolean(itemId),
  });
}

export function useLinkItemMetric() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { itemId: string; videoId: string }) =>
      teardownApi.creative.linkMetric(vars.itemId, vars.videoId),
    onSuccess: (data: TeardownItemMetricsView, vars) => {
      qc.setQueryData(teardownKeys.itemMetrics(vars.itemId), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.item(vars.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useUnlinkItemMetric() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (itemId: string) => teardownApi.creative.unlinkMetric(itemId),
    onSuccess: (data: TeardownItemMetricsView, itemId) => {
      qc.setQueryData(teardownKeys.itemMetrics(itemId), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.item(itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

/* ---------------- 拆解报告 ---------------- */

function hasRunningReport(list: TeardownReportView[] | undefined): boolean {
  return Boolean(list?.some((r) => r.status === 'queued' || r.status === 'running' || r.status === 'succeeded' && !r.result));
}

export function useItemReports(itemId: string | undefined) {
  return useQuery({
    queryKey: teardownKeys.reports(itemId ?? ''),
    queryFn: () => teardownApi.reports.listByItem(itemId as string),
    enabled: Boolean(itemId),
    refetchInterval: (query) => (hasRunningReport(query.state.data) ? 1000 : false),
  });
}

export function useReport(id: string | undefined) {
  return useQuery({
    queryKey: teardownKeys.report(id ?? ''),
    queryFn: () => teardownApi.reports.get(id as string),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === 'queued' || s === 'running' ? 1000 : false;
    },
  });
}

export function useCreateReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { itemId: string; templateId: string }) => teardownApi.reports.create(vars.itemId, { templateId: vars.templateId }),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightRoot });
    },
  });
}

/* 继续拆解（仅失败报告可用）：与新建报告同一套缓存更新 */
export function useResumeReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => teardownApi.reports.resume(reportId),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

/* 补跑失败镜头（仅已完成且有失败镜头的报告可用）：与续跑同一套缓存更新 */
export function useRetryFailedShots() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => teardownApi.reports.retryFailedShots(reportId),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useUpdateReportTags() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { reportId: string; update: ReportTagUpdateInput }) => teardownApi.reports.updateTags(vars.reportId, vars.update),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reportOriginals(data.id) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.compareRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.compareLatestRoot });
    },
  });
}

export function useReportFeedback(reportId: string | undefined) {
  return useQuery({
    queryKey: teardownKeys.reportFeedback(reportId ?? ''),
    queryFn: () => teardownApi.reports.feedback(reportId as string),
    enabled: Boolean(reportId),
  });
}

export function useSetReportFeedback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { reportId: string; kind: 'like' | 'dislike'; comment?: string }) =>
      teardownApi.reports.setFeedback(vars.reportId, { kind: vars.kind, comment: vars.comment }),
    onSuccess: (data, vars) => {
      qc.setQueryData(teardownKeys.reportFeedback(vars.reportId), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.feedbackAdminRoot });
    },
  });
}

export function useClearReportFeedback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => teardownApi.reports.clearFeedback(reportId),
    onSuccess: (data, reportId) => {
      qc.setQueryData(teardownKeys.reportFeedback(reportId), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.feedbackAdminRoot });
    },
  });
}

/* ---------------- 运维面板：拆解结果反馈队列 ---------------- */

export function useFeedbackAdminList(status: 'open' | 'handled' | 'all') {
  return useQuery({
    queryKey: teardownKeys.feedbackAdmin(status),
    queryFn: () => teardownApi.feedback.list({ status }),
  });
}

export function useHandleFeedback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; handled: boolean; note?: string }) =>
      teardownApi.feedback.handle(vars.id, { handled: vars.handled, note: vars.note }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.feedbackAdminRoot }),
  });
}

export function useBatchCreateReports() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { itemIds: string[]; templateId: string }) =>
      teardownApi.reports.createBatch(body),
    onSuccess: (data) => {
      for (const report of data.created) {
        qc.setQueryData(teardownKeys.report(report.id), report);
        void qc.invalidateQueries({ queryKey: teardownKeys.reports(report.itemId) });
        void qc.invalidateQueries({ queryKey: teardownKeys.item(report.itemId) });
      }
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useReviseReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { reportId: string; revision: ReportRevisionInput }) =>
      teardownApi.reports.revise(vars.reportId, vars.revision),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reportOriginals(data.id) });
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.compareRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.compareLatestRoot });
    },
  });
}

/** 被人工修订过的条目对应的 AI 原值；仅打开编辑面板/可管理时拉取。 */
export function useMixcutDraft(reportId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: teardownKeys.mixcutDraft(reportId ?? ''),
    queryFn: () => teardownApi.reports.mixcutDraft(reportId as string),
    enabled: Boolean(reportId) && enabled,
  });
}

export function useReportOriginals(reportId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: teardownKeys.reportOriginals(reportId ?? ''),
    queryFn: () => teardownApi.reports.originals(reportId as string),
    enabled: Boolean(reportId) && enabled,
  });
}

export function useResplitReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { reportId: string; shotId: string; breakpoints: number[] }) =>
      teardownApi.reports.resplit(vars.reportId, {
        shotId: vars.shotId,
        breakpoints: vars.breakpoints,
      }),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptTasks });
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptsByReport(data.id) });
    },
  });
}

export function useRestoreReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { reportId: string; restore: ReportRestoreInput }) =>
      teardownApi.reports.restore(vars.reportId, vars.restore),
    onSuccess: (data) => {
      qc.setQueryData(teardownKeys.report(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.reportOriginals(data.id) });
      void qc.invalidateQueries({ queryKey: teardownKeys.reports(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.item(data.itemId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.compareRoot });
      void qc.invalidateQueries({ queryKey: teardownKeys.compareLatestRoot });
    },
  });
}

/* ---------------- 拆片对比 ---------------- */

export function useLatestCompare(left: string, right: string) {
  return useQuery({
    queryKey: teardownKeys.compareLatest(left, right),
    queryFn: () => teardownApi.compare.latest(left, right),
    enabled: Boolean(left && right && left !== right),
  });
}

export function useCompare(id: string | undefined) {
  return useQuery({
    queryKey: teardownKeys.compare(id ?? ''),
    queryFn: () => teardownApi.compare.get(id as string),
    enabled: Boolean(id),
    refetchInterval: (query) => (query.state.data?.status === 'running' ? 800 : false),
  });
}

export function useCompareHistory() {
  return useQuery({
    queryKey: teardownKeys.compareHistory,
    queryFn: () => teardownApi.compare.list(),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((c) => c.status === 'running') ? 1500 : false,
  });
}

export function useCreateCompare() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { leftReportId: string; rightReportId: string }) =>
      teardownApi.compare.create(body),
    onSuccess: (data: ComparisonView) => {
      qc.setQueryData(teardownKeys.compare(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.compareHistoryRoot });
    },
  });
}

export function useRefreshCompare() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.compare.refresh(id),
    onSuccess: (data: ComparisonView) => {
      qc.setQueryData(teardownKeys.compare(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.compareHistoryRoot });
    },
  });
}

/* ---------------- 翻拍片单 ---------------- */

export function useRemakeItems() {
  return useQuery({ queryKey: teardownKeys.remake, queryFn: teardownApi.remake.list });
}
export function useAddRemake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (creativeIds: string[]) => teardownApi.remake.add(creativeIds),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.remake }),
  });
}
export function useRemoveRemake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (creativeItemId: string) => teardownApi.remake.remove(creativeItemId),
    onSuccess: () => void qc.invalidateQueries({ queryKey: teardownKeys.remake }),
  });
}

/* ---------------- 同款脚本 ---------------- */

function hasGeneratingScript(list: ScriptDraft[] | undefined): boolean {
  return Boolean(list?.some((d) => d.status === 'queued' || d.status === 'running'));
}

export function useReportScripts(reportId: string, enabled = true) {
  return useQuery({
    queryKey: teardownKeys.scriptsByReport(reportId),
    queryFn: () => teardownApi.scripts.listByReport(reportId),
    enabled: enabled && Boolean(reportId),
    refetchInterval: (query) => (hasGeneratingScript(query.state.data) ? 1500 : false),
  });
}

export function useScriptTasks() {
  return useQuery({
    queryKey: teardownKeys.scriptTasks,
    queryFn: () => teardownApi.scripts.list(),
    refetchInterval: (query) => (hasGeneratingScript(query.state.data) ? 1500 : false),
  });
}

export function useCreateScript() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { reportId: string; brief: ScriptBrief }) =>
      teardownApi.scripts.create(vars.reportId, vars.brief),
    onSuccess: (data: ScriptDraft) => {
      /* 先把任务行写进列表缓存：即使紧接着的重拉迟到或失败，界面也能立刻进入
         「生成中」并触发轮询，而不是回到可点状态。 */
      qc.setQueryData<ScriptDraft[]>(teardownKeys.scriptsByReport(data.reportId), (prev) => {
        const rest = (prev ?? []).filter((d) => d.id !== data.id);
        return [data, ...rest];
      });
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptsByReport(data.reportId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptTasks });
    },
  });
}
export function useUpdateScript() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; script: ScriptBody }) =>
      teardownApi.scripts.update(vars.id, vars.script),
    onSuccess: (data: ScriptDraft) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptTasks });
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptsByReport(data.reportId) });
    },
  });
}
export function usePackageScript() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { id: string; payload: ScriptPackageInput }) =>
      teardownApi.scripts.package(vars.id, vars.payload),
    onSuccess: (data: ScriptDraft) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptTasks });
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptsByReport(data.reportId) });
    },
  });
}

export function useRetryScript() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.scripts.retry(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.scriptTasks });
    },
  });
}

/* ---------------- 手机地址 ---------------- */

export function useLanAddress(path: string, enabled = true) {
  return useQuery({
    queryKey: teardownKeys.lan(path),
    queryFn: () => teardownApi.mobile.lanAddress(path),
    enabled,
  });
}

/* ---------------- AI 洞察 ---------------- */

export function useInsightOverview(filter?: InsightFilter) {
  return useQuery({
    queryKey: teardownKeys.insight(filter),
    queryFn: () => teardownApi.insights.overview(filter),
  });
}

export function useGenerateInsight(filter?: InsightFilter) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => teardownApi.insights.summarize(filter),
    onSuccess: (summary: InsightSummary) => {
      qc.setQueryData<InsightOverview>(teardownKeys.insight(filter), (old) =>
        old ? { ...old, summary } : old,
      );
      void qc.invalidateQueries({ queryKey: teardownKeys.insight(filter) });
    },
  });
}

export function useAgentThreads() {
  return useQuery({
    queryKey: teardownKeys.insightAgentThreads,
    queryFn: () => teardownApi.insightAgent.threads(),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((t) => t.running) ? 1500 : false,
  });
}

export function useAgentThread(id: string | undefined, poll = true) {
  return useQuery({
    queryKey: teardownKeys.insightAgentThread(id ?? ''),
    queryFn: () => teardownApi.insightAgent.getThread(id as string),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      if (!poll) return false;
      const data = query.state.data;
      return data && data.messages.some((m) => m.status === 'running') ? 1200 : false;
    },
  });
}

export function useDeleteAgentThread() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.insightAgent.deleteThread(id),
    onSuccess: (_data, id) => {
      qc.removeQueries({ queryKey: teardownKeys.insightAgentThread(id) });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentThreads });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentSaved });
    },
  });
}

export function useAgentSavedInsights() {
  return useQuery({
    queryKey: teardownKeys.insightAgentSaved,
    queryFn: () => teardownApi.insightAgent.saved(),
  });
}

export function useCreateAgentThread() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      productId?: string;
      competitorId?: string;
      ownershipKind?: string;
      itemIds?: string[];
      question?: string;
    }) => teardownApi.insightAgent.createThread(body),
    onSuccess: (data: AgentThread) => {
      qc.setQueryData(teardownKeys.insightAgentThread(data.id), data);
      void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentThreads });
    },
  });
}

export function useAskAgentThread() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { threadId: string; question: string }) =>
      teardownApi.insightAgent.ask(vars.threadId, vars.question),
    onSuccess: (data: AgentMessage) => {
      void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentThread(data.threadId) });
      void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentThreads });
    },
  });
}

/* ---------------- 表现分析看板（Phase 3） ---------------- */

export const performanceKeys = {
  root: ['teardown', 'performance'] as const,
  data: (params: Record<string, unknown>) =>
    ['teardown', 'performance', 'data', params] as const,
  pivot: (params: Record<string, unknown>) =>
    ['teardown', 'performance', 'pivot', params] as const,
  pivotCell: (params: Record<string, unknown>) =>
    ['teardown', 'performance', 'pivot-cell', params] as const,
  item: (params: Record<string, unknown>) =>
    ['teardown', 'performance', 'item', params] as const,
  group: (params: Record<string, unknown>) =>
    ['teardown', 'performance', 'group', params] as const,
  reuse: (params: Record<string, unknown>) =>
    ['teardown', 'performance', 'reuse', params] as const,
  methodology: ['teardown', 'performance', 'methodology'] as const,
  vocab: ['teardown', 'performance', 'vocab'] as const,
  reviews: (reportId: string, shotIndex: number, version: string) =>
    ['teardown', 'performance', 'reviews', reportId, shotIndex, version] as const,
};

export function usePerformanceData(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: performanceKeys.data(params),
    queryFn: () => teardownApi.performance.data(params),
    enabled,
  });
}

export function usePerformancePivot(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: performanceKeys.pivot(params),
    queryFn: () => teardownApi.performance.pivot(params),
    enabled,
  });
}

export function usePerformancePivotCell(
  params: Record<string, unknown>,
  enabled = true,
) {
  return useQuery({
    queryKey: performanceKeys.pivotCell(params),
    queryFn: () => teardownApi.performance.pivotCell(params),
    enabled,
  });
}

export function usePerformanceItem(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: performanceKeys.item(params),
    queryFn: () => teardownApi.performance.item(params),
    enabled,
  });
}

export function usePerformanceGroupDetail(
  params: Record<string, unknown>,
  enabled = true,
) {
  return useQuery({
    queryKey: performanceKeys.group(params),
    queryFn: () => teardownApi.performance.group(params),
    enabled,
  });
}

export function usePerformanceReuse(
  params: Record<string, unknown> = {},
  enabled = true,
) {
  return useQuery({
    queryKey: performanceKeys.reuse(params),
    queryFn: () => teardownApi.performance.reuse(params),
    enabled,
  });
}

export function usePerformanceMethodology(enabled = true) {
  return useQuery({
    queryKey: performanceKeys.methodology,
    queryFn: () => teardownApi.performance.methodology(),
    enabled,
  });
}

export function usePerformanceVocab(enabled = true) {
  return useQuery({
    queryKey: performanceKeys.vocab,
    queryFn: () => teardownApi.performance.vocab(),
    enabled,
  });
}

export function useSavePerformanceVocab() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TeardownPerformanceVocabIn) =>
      teardownApi.performance.saveVocab(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
    },
  });
}

export function usePerformanceReviews(
  params: { reportId: string; shotIndex: number; version: string } | null,
) {
  return useQuery({
    queryKey: performanceKeys.reviews(
      params?.reportId ?? '',
      params?.shotIndex ?? 0,
      params?.version ?? '',
    ),
    queryFn: () =>
      teardownApi.performance.reviews({
        reportId: params?.reportId ?? '',
        shotIndex: params?.shotIndex ?? 0,
        version: params?.version ?? '',
      }),
    enabled: Boolean(params?.reportId && params?.shotIndex && params?.version),
  });
}

export function useCreatePerformanceReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TeardownPerformanceReviewIn) =>
      teardownApi.performance.review(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
    },
  });
}

export function useScanSimilarity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => teardownApi.performance.scan(),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
    },
  });
}

export function useImportMetricsExcel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: {
      file: File;
      periodStart: string;
      periodEnd: string;
      period?: string;
      includeUnspent?: boolean;
    }) => teardownApi.performance.importMetricsExcel(vars.file, vars),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function usePullMetrics() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TeardownMetricPullYytIn) =>
      teardownApi.performance.pullMetrics(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useMatchMetrics() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => teardownApi.performance.matchMetrics(),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
      void qc.invalidateQueries({ queryKey: teardownKeys.items });
    },
  });
}

export function useCreateYouyouLink() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (detailUrl: string) => teardownApi.youyou.linkBatch({ detailUrl }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: performanceKeys.root });
    },
  });
}

/* ---------------- 任务进度（Phase 5.6） ---------------- */

export function useJobs(status = '') {
  const wanted = status.trim();
  return useQuery<TeardownJobList>({
    queryKey: teardownKeys.jobs(wanted),
    queryFn: () => teardownApi.jobs.list(wanted || undefined),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data && data.items.some((j) => j.status === 'queued' || j.status === 'running')
        ? 3000
        : false;
    },
  });
}

/* ---------------- 批次任务视角与原始档案（Phase 11） ---------------- */

function batchSummaryActive(summary: Record<string, number> | undefined, status?: string): boolean {
  if (!summary) return false;
  if (['completed', 'partial_failed', 'paused'].includes(status ?? '')) {
    return (summary.running ?? 0) > 0 || (summary.downloading ?? 0) > 0;
  }
  return ['pending', 'queued', 'running', 'downloading'].some((key) => (summary[key] ?? 0) > 0);
}

export function useTaskBatches(q = '') {
  const keyword = q.trim();
  return useQuery<TeardownTaskBatch[]>({
    queryKey: teardownKeys.taskBatches(keyword),
    queryFn: () => teardownApi.batches.list({ q: keyword || undefined, limit: 100 }),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data && data.some((b) => batchSummaryActive(b.summary, b.status)) ? 5000 : false;
    },
  });
}

export function useTaskBatch(id: string | undefined, state = '', q = '') {
  const filterState = state.trim();
  const keyword = q.trim();
  return useQuery<TeardownTaskBatchDetail>({
    queryKey: teardownKeys.taskBatch(id ?? '', filterState, keyword),
    queryFn: () =>
      teardownApi.batches.get(id as string, {
        state: filterState || undefined,
        q: keyword || undefined,
      }),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data && batchSummaryActive(data.summary, data.status) ? 5000 : false;
    },
  });
}

export function useReportRaw(reportId: string | undefined, enabled = true) {
  return useQuery<TeardownReportRaw>({
    queryKey: teardownKeys.reportRaw(reportId ?? ''),
    queryFn: () => teardownApi.reports.raw(reportId as string),
    enabled: Boolean(reportId) && enabled,
    staleTime: 30_000,
  });
}

export function useReportEvidence(reportId: string | undefined, enabled = true) {
  return useQuery<TeardownReportEvidence>({
    queryKey: teardownKeys.reportEvidence(reportId ?? ''),
    queryFn: () => teardownApi.reports.evidence(reportId as string),
    enabled: Boolean(reportId) && enabled,
    staleTime: 30_000,
  });
}

/* ---------------- 分享链接（Phase 6.3） ---------------- */

export function useShareLinks(enabled = true) {
  return useQuery<ShareLinkView[]>({
    queryKey: teardownKeys.shareLinks,
    queryFn: () => teardownApi.shareLinks.list(),
    enabled,
  });
}

export function useCreateShareLink() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      scopeType: 'all' | 'items';
      itemIds?: string[];
      writable?: boolean;
      expiresInHours?: number | null;
      label?: string;
    }) => teardownApi.shareLinks.create(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.shareLinks });
    },
  });
}

export function useRevokeShareLink() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.shareLinks.revoke(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: teardownKeys.shareLinks });
    },
  });
}

/* ---------------- 内容复盘（决策工作台） ---------------- */

export const reviewKeys = {
  root: ['teardown', 'review'] as const,
  overview: (params: Record<string, unknown>) =>
    ['teardown', 'review', 'overview', params] as const,
  dimension: (params: Record<string, unknown>) =>
    ['teardown', 'review', 'dimension', params] as const,
  item: (itemId: string, params: Record<string, unknown>) =>
    ['teardown', 'review', 'item', itemId, params] as const,
  experiments: (params: Record<string, unknown>) =>
    ['teardown', 'review', 'experiments', params] as const,
};

export function useReviewOverview(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: reviewKeys.overview(params),
    queryFn: () => teardownApi.review.overview(params),
    enabled,
  });
}

export function useReviewDimension(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: reviewKeys.dimension(params),
    queryFn: () => teardownApi.review.dimension(params),
    enabled,
  });
}

export function useReviewItem(
  itemId: string,
  params: Record<string, unknown>,
  enabled = true,
) {
  return useQuery({
    queryKey: reviewKeys.item(itemId, params),
    queryFn: () => teardownApi.review.item(itemId, params),
    enabled,
  });
}

export function useReviewExperiments(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: reviewKeys.experiments(params),
    queryFn: () => teardownApi.review.experiments(params),
    enabled,
  });
}

export function useCreateReviewExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ReviewExperimentCreateIn) =>
      teardownApi.review.createExperiment(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: reviewKeys.root });
    },
  });
}

export function useUpdateReviewExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ReviewExperimentUpdateIn }) =>
      teardownApi.review.updateExperiment(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: reviewKeys.root });
    },
  });
}

export function useDeleteReviewExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.review.deleteExperiment(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: reviewKeys.root });
    },
  });
}

/* ---------------- 创意脚本（V9.2 04：按段脚本 + 版本快照） ---------------- */

export const contentScriptKeys = {
  root: ['teardown', 'content-scripts'] as const,
  list: (params: Record<string, unknown>) =>
    ['teardown', 'content-scripts', 'list', params] as const,
  item: (id: string) => ['teardown', 'content-scripts', 'item', id] as const,
  version: (id: string, versionId: string) =>
    ['teardown', 'content-scripts', 'item', id, 'version', versionId] as const,
};

export function useContentScripts(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: contentScriptKeys.list(params),
    queryFn: () => teardownApi.contentScripts.list(params),
    enabled,
  });
}

export function useContentScript(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: contentScriptKeys.item(id ?? ''),
    queryFn: () => teardownApi.contentScripts.get(id as string),
    enabled: Boolean(id) && enabled,
  });
}

export function useContentScriptVersion(
  scriptId: string | undefined,
  versionId: string | undefined,
  enabled = true,
) {
  return useQuery({
    queryKey: contentScriptKeys.version(scriptId ?? '', versionId ?? ''),
    queryFn: () =>
      teardownApi.contentScripts.version(scriptId as string, versionId as string),
    enabled: Boolean(scriptId && versionId) && enabled,
  });
}

export function useCreateContentScript() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ContentScriptCreateIn) => teardownApi.contentScripts.create(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: contentScriptKeys.root });
    },
  });
}

export function useSaveContentScriptVersion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ContentScriptVersionCreateIn }) =>
      teardownApi.contentScripts.createVersion(id, body),
    onSuccess: (data) => {
      qc.setQueryData(contentScriptKeys.item(data.id), data);
      void qc.invalidateQueries({ queryKey: ['teardown', 'content-scripts', 'list'] });
    },
  });
}

/* ---------------- 卡审台（V9.2 10：规则库 K / 预检 / 送审单 Q） ---------------- */

export const complianceKeys = {
  root: ['teardown', 'compliance'] as const,
  rulesRoot: ['teardown', 'compliance', 'rules'] as const,
  rules: (params: Record<string, unknown>) =>
    ['teardown', 'compliance', 'rules', 'list', params] as const,
  checksRoot: ['teardown', 'compliance', 'checks'] as const,
  checks: (params: Record<string, unknown>) =>
    ['teardown', 'compliance', 'checks', 'list', params] as const,
  check: (id: string) => ['teardown', 'compliance', 'checks', 'item', id] as const,
  submissionsRoot: ['teardown', 'compliance', 'submissions'] as const,
  submissions: (params: Record<string, unknown>) =>
    ['teardown', 'compliance', 'submissions', 'list', params] as const,
};

export function useComplianceRules(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: complianceKeys.rules(params),
    queryFn: () => teardownApi.compliance.listRules(params),
    enabled,
    placeholderData: (prev) => prev,
  });
}

export function useComplianceChecks(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: complianceKeys.checks(params),
    queryFn: () => teardownApi.compliance.listChecks(params),
    enabled,
  });
}

export function useCardSubmissions(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: complianceKeys.submissions(params),
    queryFn: () => teardownApi.compliance.listSubmissions(params),
    enabled,
  });
}

export function useCreateComplianceRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ComplianceRuleIn) => teardownApi.compliance.createRule(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: complianceKeys.rulesRoot });
    },
  });
}

export function useUpdateComplianceRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ComplianceRuleUpdateIn }) =>
      teardownApi.compliance.updateRule(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: complianceKeys.rulesRoot });
    },
  });
}

export function useImportComplianceRules() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => teardownApi.compliance.importRules(file),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: complianceKeys.rulesRoot });
    },
  });
}

export function useRunComplianceCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ComplianceCheckIn) => teardownApi.compliance.runCheck(body),
    onSuccess: (data) => {
      if (data.id) {
        void qc.invalidateQueries({ queryKey: complianceKeys.checksRoot });
      }
    },
  });
}

export function useCreateCardSubmission() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CardSubmissionCreateIn) =>
      teardownApi.compliance.createSubmission(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: complianceKeys.submissionsRoot });
      void qc.invalidateQueries({ queryKey: complianceKeys.checksRoot });
    },
  });
}

export function useSubmitCardSubmissionResult() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: CardSubmissionResultIn }) =>
      teardownApi.compliance.submitResult(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: complianceKeys.submissionsRoot });
      // Q 通过会自动生成审稿单 P（以及 P 列表计数变化）
      void qc.invalidateQueries({ queryKey: ['teardown', 'review-orders'] });
    },
  });
}

/* ---------------- 审稿台（V9.2 11：审稿单 P / 三关检查单 / 批注 / 结论） ---------------- */

export const reviewOrderKeys = {
  root: ['teardown', 'review-orders'] as const,
  list: (params: Record<string, unknown>) =>
    ['teardown', 'review-orders', 'list', params] as const,
  item: (id: string) => ['teardown', 'review-orders', 'item', id] as const,
};

function syncReviewOrderDetail(
  qc: ReturnType<typeof useQueryClient>,
  data: { id: string },
): void {
  qc.setQueryData(reviewOrderKeys.item(data.id), data);
  void qc.invalidateQueries({ queryKey: ['teardown', 'review-orders', 'list'] });
}

export function useReviewOrders(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: reviewOrderKeys.list(params),
    queryFn: () => teardownApi.reviewOrders.list(params),
    enabled,
  });
}

export function useReviewOrder(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: reviewOrderKeys.item(id ?? ''),
    queryFn: () => teardownApi.reviewOrders.get(id as string),
    enabled: Boolean(id) && enabled,
  });
}

export function useClaimReviewOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => teardownApi.reviewOrders.claim(id),
    onSuccess: (data) => syncReviewOrderDetail(qc, data),
  });
}

export function useUpdateReviewGates() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ReviewOrderGatesUpdateIn }) =>
      teardownApi.reviewOrders.updateGates(id, body),
    onSuccess: (data) => syncReviewOrderDetail(qc, data),
  });
}

export function useAddReviewComment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ReviewCommentIn }) =>
      teardownApi.reviewOrders.addComment(id, body),
    onSuccess: (data) => syncReviewOrderDetail(qc, data),
  });
}

export function useDeleteReviewComment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, commentId }: { id: string; commentId: string }) =>
      teardownApi.reviewOrders.deleteComment(id, commentId),
    onSuccess: (data) => syncReviewOrderDetail(qc, data),
  });
}

export function useDecideReviewOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: ReviewDecisionIn }) =>
      teardownApi.reviewOrders.decide(id, body),
    onSuccess: (data) => {
      syncReviewOrderDetail(qc, data);
      // P 通过 / 退回会改变可下单版本列表
      void qc.invalidateQueries({ queryKey: ['teardown', 'work-orders'] });
    },
  });
}

/* ---------------- 制作单（V9.2 05：制作单 W / 段位派发） ---------------- */

export const workOrderKeys = {
  root: ['teardown', 'work-orders'] as const,
  list: (params: Record<string, unknown>) =>
    ['teardown', 'work-orders', 'list', params] as const,
  eligible: () => ['teardown', 'work-orders', 'eligible'] as const,
  item: (id: string) => ['teardown', 'work-orders', 'item', id] as const,
};

function syncWorkOrderDetail(
  qc: ReturnType<typeof useQueryClient>,
  data: { id: string },
): void {
  qc.setQueryData(workOrderKeys.item(data.id), data);
  void qc.invalidateQueries({ queryKey: ['teardown', 'work-orders', 'list'] });
  // 取消制作单会让版本重新进入可下单列表
  void qc.invalidateQueries({ queryKey: workOrderKeys.eligible() });
}

export function useWorkOrders(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: workOrderKeys.list(params),
    queryFn: () => teardownApi.workOrders.list(params),
    enabled,
  });
}

export function useEligibleVersions(enabled = true) {
  return useQuery({
    queryKey: workOrderKeys.eligible(),
    queryFn: () => teardownApi.workOrders.eligible(),
    enabled,
  });
}

export function useWorkOrder(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: workOrderKeys.item(id ?? ''),
    queryFn: () => teardownApi.workOrders.get(id as string),
    enabled: Boolean(id) && enabled,
  });
}

export function useCreateWorkOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: WorkOrderCreateIn) => teardownApi.workOrders.create(body),
    onSuccess: (data) => {
      qc.setQueryData(workOrderKeys.item(data.id), data);
      void qc.invalidateQueries({ queryKey: ['teardown', 'work-orders', 'list'] });
      void qc.invalidateQueries({ queryKey: workOrderKeys.eligible() });
    },
  });
}

export function useUpdateWorkOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: WorkOrderUpdateIn }) =>
      teardownApi.workOrders.update(id, body),
    onSuccess: (data) => syncWorkOrderDetail(qc, data),
  });
}

export function useUpdateWorkOrderSegments() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: WorkOrderSegmentsUpdateIn }) =>
      teardownApi.workOrders.updateSegments(id, body),
    onSuccess: (data) => syncWorkOrderDetail(qc, data),
  });
}

/* ---------------- 成片（V9.2 06：成片 F / 文件上传 / 谱系） ---------------- */

export const deliverableKeys = {
  root: ['teardown', 'deliverables'] as const,
  list: (params: Record<string, unknown>) =>
    ['teardown', 'deliverables', 'list', params] as const,
  item: (id: string) => ['teardown', 'deliverables', 'item', id] as const,
};

function syncDeliverableDetail(
  qc: ReturnType<typeof useQueryClient>,
  data: { id: string },
): void {
  qc.setQueryData(deliverableKeys.item(data.id), data);
  void qc.invalidateQueries({ queryKey: ['teardown', 'deliverables', 'list'] });
}

export function useDeliverables(params: Record<string, unknown>, enabled = true) {
  return useQuery({
    queryKey: deliverableKeys.list(params),
    queryFn: () => teardownApi.deliverables.list(params),
    enabled,
  });
}

export function useDeliverable(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: deliverableKeys.item(id ?? ''),
    queryFn: () => teardownApi.deliverables.get(id as string),
    enabled: Boolean(id) && enabled,
  });
}

export function useUploadDeliverableFile() {
  return useMutation({
    mutationFn: (file: File) => teardownApi.deliverables.uploadFile(file),
  });
}

export function useCreateDeliverable() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: DeliverableCreateIn) => teardownApi.deliverables.create(body),
    onSuccess: (data) => {
      qc.setQueryData(deliverableKeys.item(data.id), data);
      void qc.invalidateQueries({ queryKey: ['teardown', 'deliverables', 'list'] });
      void qc.invalidateQueries({ queryKey: ['teardown', 'work-orders'] });
    },
  });
}

export function useUpdateDeliverable() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: DeliverableUpdateIn }) =>
      teardownApi.deliverables.update(id, body),
    onSuccess: (data) => syncDeliverableDetail(qc, data),
  });
}

export function useDownloadDeliverableFile() {
  return useMutation({
    mutationFn: (id: string) => teardownApi.deliverables.file(id),
  });
}
