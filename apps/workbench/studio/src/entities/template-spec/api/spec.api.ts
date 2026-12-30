import { api } from '@/shared/api/http';
import type {
  FrameBatchIn,
  FrameBatchOut,
  FrameBatchRetryIn,
  FrameBatchSelectIn,
  SpecCompileIn,
  SpecCompileOut,
  SpecLimitsOut,
  SpecPublishOut,
  SpecTagsIn,
  SpecValidateOut,
  modules__template_pack__spec_schema__TagIn,
  TagOut,
  modules__template_pack__spec_schema__TagParentIn,
  TemplateSpecIn,
  TemplateSpecListOut,
  TemplateSpecOut,
  TemplateCostEstimateOut,
  TemplateCostModelsOut,
} from '@/shared/api/schema';
import { REPEATED_ARRAY } from '@/shared/api/query-params';
import type { SpecDateField, SpecSortKey } from '@app/entities/template-spec/model/specFilters';

/**
 * 模板规格（`docs/TEMPLATE_SPEC.md`）的接口。
 *
 * 路径写字面量，契约守卫才能逐条比对。这里**没有任何本地规则**：槽位合法性、
 * 编号展开、数量上下限全在服务端（`compile` / `validate`），前端只负责把
 * 用户的填写原样发出去 —— 规则只有一份，才不会出现"页面能过、后端 400"。
 */
/**
 * 编译请求的单独超时：随机档会在后端调一次大模型（总预算 45s），
 * 全局 axios 的 20s 会让浏览器先断、后端继续跑完并计费。
 */
// 随机档后端总预算 180s（含一次可能 120s 的推理模型调用）；前端必须留出余量，
// 否则浏览器先断、后端继续跑完并计费，用户再点一次就是第二次调用。
export const COMPILE_TIMEOUT_MS = 210_000;

/** 帧候选批次在排队/生成中时的轮询间隔。 */
export const FRAME_BATCH_POLL_MS = 3000;

/** 批次是否还需要轮询：queued/running 且未过期/未丢弃。 */
export function shouldPollFrameBatch(
  batch: FrameBatchOut | null | undefined,
  now = Date.now(),
): boolean {
  if (!batch) return false;
  if (batch.status !== 'queued' && batch.status !== 'running') return false;
  if (!batch.expiresAt) return true;
  const expires = new Date(batch.expiresAt).getTime();
  return Number.isNaN(expires) || expires > now;
}

/** react-query `refetchInterval` 用：非终态 3s，终态/过期停止。 */
export function frameBatchPollInterval(
  batch: FrameBatchOut | null | undefined,
  now = Date.now(),
): number | false {
  return shouldPollFrameBatch(batch, now) ? FRAME_BATCH_POLL_MS : false;
}

export const specApi = {
  list: (params: {
    status?: string;
    keyword?: string;
    tagIds?: string[];
    sort?: SpecSortKey;
    dateField?: SpecDateField;
    dateFrom?: string;
    dateTo?: string;
    page?: number;
    pageSize?: number;
  }) =>
    api.get<TemplateSpecListOut>('/template-specs', params, { paramsSerializer: REPEATED_ARRAY }),
  published: (params: {
    status?: 'published' | 'testing';
    keyword?: string;
    tagIds?: string[];
    sort?: SpecSortKey;
    dateField?: SpecDateField;
    dateFrom?: string;
    dateTo?: string;
    mine?: boolean;
    ownerKeyword?: string;
    page?: number;
    pageSize?: number;
  }) =>
    api.get<TemplateSpecListOut>('/template-specs/published', params, {
      paramsSerializer: REPEATED_ARRAY,
    }),
  detail: (key: string) => api.get<TemplateSpecOut>(`/template-specs/${key}`),
  /** 近 30 天成功任务的结算净额均值。口径（模型/版本/回退/样本不足）由后端给。 */
  estimatedCost: (key: string, version?: number, model?: string) => {
    const params: {version?: number; model?: string} = {};
    if (version !== undefined) params.version = version;
    if (model) params.model = model;
    return api.get<TemplateCostEstimateOut>(
      `/template-specs/${encodeURIComponent(key)}/estimated-cost`,
      Object.keys(params).length > 0 ? params : undefined,
    );
  },
  /** 多模型模板：各模型各一份预估，前端据此算区间；不做跨模型回退。 */
  estimatedCostModels: (key: string, version: number | undefined, models: string[]) => {
    const params: {version?: number; models?: string} = {};
    if (version !== undefined) params.version = version;
    if (models.length > 0) params.models = models.join(',');
    return api.get<TemplateCostModelsOut>(
      `/template-specs/${encodeURIComponent(key)}/estimated-cost/models`,
      Object.keys(params).length > 0 ? params : undefined,
    );
  },
  /** 编辑页要显示的上限（存草稿 / 可发布）。真值在后端常量，前端不抄数字。 */
  limits: () => api.get<SpecLimitsOut>('/template-specs/limits'),
  validate: (payload: TemplateSpecIn) =>
    api.post<SpecValidateOut>('/template-specs/validate', payload),
  save: (payload: TemplateSpecIn) => api.post<TemplateSpecOut>('/template-specs', payload),
  publish: (key: string, expectedRevision?: number) =>
    api.post<SpecPublishOut>(
      `/template-specs/${key}/publish`,
      undefined,
      expectedRevision ? {params: {expectedRevision}} : undefined,
    ),
  publishTest: (key: string, expectedRevision?: number) =>
    api.post<SpecPublishOut>(
      `/template-specs/${key}/publish-test`,
      undefined,
      expectedRevision ? {params: {expectedRevision}} : undefined,
    ),
  disable: (key: string) => api.post<TemplateSpecOut>(`/template-specs/${key}/disable`),
  /** 已发布 → 测试中：立即取消其他人的使用资格（只留作者可见可用）。 */
  withdraw: (key: string) => api.post<TemplateSpecOut>(`/template-specs/${key}/withdraw`),
  /** 回收站。删除是软删（`deletedAt`），可恢复。 */
  trash: (params: {keyword?: string; page?: number; pageSize?: number} = {}) =>
    api.get<TemplateSpecListOut>('/template-specs/trash', params),
  remove: (key: string) => api.delete<TemplateSpecOut>(`/template-specs/${key}`),
  restore: (key: string) => api.post<TemplateSpecOut>(`/template-specs/${key}/restore`),
  compile: (key: string, payload: SpecCompileIn) =>
    api.post<SpecCompileOut>(`/template-specs/${key}/compile`, payload, {
      timeout: COMPILE_TIMEOUT_MS,
    }),

  /* ------------------------------------------------------------ 帧候选批次 */
  createFrameBatch: (key: string, payload: FrameBatchIn) =>
    api.post<FrameBatchOut>(`/template-specs/${key}/frame-batches`, payload),
  listFrameBatches: (key: string, version?: number) =>
    api.get<FrameBatchOut[]>(
      `/template-specs/${key}/frame-batches`,
      version !== undefined ? {version} : undefined,
    ),
  getFrameBatch: (key: string, batchId: string) =>
    api.get<FrameBatchOut>(`/template-specs/${key}/frame-batches/${batchId}`),
  selectFrameBatch: (key: string, batchId: string, payload: FrameBatchSelectIn) =>
    api.post<FrameBatchOut>(
      `/template-specs/${key}/frame-batches/${batchId}/select`,
      payload,
    ),
  retryFrameBatch: (key: string, batchId: string, payload: FrameBatchRetryIn) =>
    api.post<FrameBatchOut>(
      `/template-specs/${key}/frame-batches/${batchId}/retry`,
      payload,
    ),
  discardFrameBatch: (key: string, batchId: string) =>
    api.delete<null>(`/template-specs/${key}/frame-batches/${batchId}`),
  /** 候选帧图片（仅批次 owner、未过期/未丢弃）：JPEG/PNG Blob。 */
  frameCandidateImage: (key: string, batchId: string, candidateId: string) =>
    api.get<Blob>(
      `/template-specs/${key}/frame-batches/${batchId}/candidates/${candidateId}/image`,
      undefined,
      {responseType: 'blob', timeout: 600_000},
    ),

  /** 模板独立标签词表（与素材库词表互不影响）；计数口径随入口收窄。 */
  tags: (
    scope: 'all' | 'mine' | 'published' = 'all',
    status: 'published' | 'testing' = 'published',
  ) =>
    api.get<TagOut[]>('/template-specs/tags',
      scope === 'published' ? {scope, status} : {scope}),
  createTag: (payload: modules__template_pack__spec_schema__TagIn) => api.post<TagOut>('/template-specs/tags', payload),
  renameTag: (id: string, payload: modules__template_pack__spec_schema__TagIn) =>
    api.patch<TagOut>(`/template-specs/tags/${id}`, payload),
  moveTag: (id: string, payload: modules__template_pack__spec_schema__TagParentIn) =>
    api.patch<TagOut>(`/template-specs/tags/${id}/parent`, payload),
  deleteTag: (id: string) => api.delete<null>(`/template-specs/tags/${id}`),
  /** 给模板打标签（完整替换，不改草稿、不发版）。 */
  setTags: (key: string, payload: SpecTagsIn) =>
    api.patch<TemplateSpecOut>(`/template-specs/${key}/tags`, payload),
};
