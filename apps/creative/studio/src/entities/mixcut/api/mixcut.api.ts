import { api } from '@/shared/api/http';
import type {
  MixcutAssetCopyIn,
  MixcutAssetMoveIn,
  MixcutAssetOut,
  MixcutAssetPatchIn,
  MixcutAssetRemovedOut,
  MixcutAssetSummaryOut,
  MixcutAssetsAddedOut,
  MixcutAssetsCopiedOut,
  MixcutAssetsIn,
  MixcutAssetsMovedOut,
  MixcutBulkIn,
  MixcutBulkOut,
  MixcutCategoryOut,
  MixcutClassifyApplyIn,
  MixcutClassifyApplyOut,
  MixcutClassifyTaskIn,
  MixcutClassifyTaskOut,
  MixcutClassifyTaskSummaryOut,
  MixcutCutSubtitleOut,
  MixcutCutSubtitleUpdateIn,
  MixcutEstimateIn,
  MixcutEstimateOut,
  MixcutFolderCopyIn,
  MixcutFolderCopyOut,
  MixcutFolderIn,
  MixcutFolderOut,
  MixcutFolderPatchIn,
  MixcutFrameworkIn,
  MixcutFrameworkOut,
  MixcutFrameworkPatchIn,
  MixcutLibraryPageOut,
  MixcutLimitsOut,
  MixcutOrderIn,
  MixcutOrderOut,
  MixcutOrderPatchIn,
  MixcutOrderReuseOut,
  MixcutOrderReviewOut,
  MixcutPoolPreviewIn,
  MixcutPoolPreviewOut,
  MixcutProductIn,
  MixcutProductOut,
  MixcutProductPatchIn,
  MixcutReferencedIdsOut,
  MixcutRemovedOut,
  MixcutReviewBatchOut,
  MixcutReviewerOut,
  MixcutReviewIn,
  MixcutTagCreateIn,
  MixcutTagOut,
  MixcutTaxonomyNameIn,
  MixcutTaxonomyOut,
  MixcutTaxonomyPatchIn,
  MixcutVoiceoverPrepareIn,
  MixcutVoiceoverStatusOut,
  MixcutVoiceoverTermOut,
  Page,
} from '@/shared/api/schema';
import { REPEATED_ARRAY } from '@/shared/api/query-params';

export type MixcutAssetSort = '-createdAt' | 'createdAt' | 'name' | 'duration';

export interface MixcutAssetListParams {
  categoryId?: string;
  /** 只看未分类素材：与 `categoryId` 互斥，传了就以未分类为准 */
  unclassified?: boolean;
  tagIds?: string[];
  q?: string;
  invalid?: boolean;
  /** 引用位置筛选：空串哨兵的语义用 unassignedProduct / unfiled 表达 */
  productId?: string;
  folderId?: string;
  unassignedProduct?: boolean;
  unfiled?: boolean;
  /** 素材库原片 id：找某个原片的全部引用、或做深链回查 */
  libraryAssetId?: string;
  sort?: MixcutAssetSort;
  page?: number;
  pageSize?: number;
}

export interface MixcutTaxonomyParams {
  productId?: string;
  folderId?: string;
  unassignedProduct?: boolean;
  unfiled?: boolean;
  invalid?: boolean;
}

export interface MixcutClassifyTaskListParams {
  page?: number;
  pageSize?: number;
}

export interface MixcutProductListParams {
  /**
   * 是否包含归档产品。不传 = 后端默认（包含），产品墙据此把归档产品也排进卡片墙；
   * 产品选择器这类「只给可选项」的场景应显式传 `false`。
   */
  includeArchived?: boolean;
}

export interface MixcutOrderListParams {
  status?: string;
  mine?: boolean;
  page?: number;
  pageSize?: number;
}

export type MixcutLibrarySort =
  | 'generatedAt_desc'
  | 'generatedAt_asc'
  | 'duration_desc'
  | 'duration_asc'
  | 'size_desc';

export interface MixcutLibraryCutsParams {
  keyword?: string;
  /** 工单产品 id（素材所属产品） */
  productId?: string;
  /** 生成时间起（含），ISO 8601 UTC */
  dateFrom?: string;
  /** 生成时间止（不含），ISO 8601 UTC */
  dateTo?: string;
  sort?: MixcutLibrarySort;
  page?: number;
  pageSize?: number;
}

export const mixcutApi = {
  taxonomy: (params: MixcutTaxonomyParams = {}) =>
    api.get<MixcutTaxonomyOut>('/mixcut/taxonomy', { ...params }),
  assetSummary: () => api.get<MixcutAssetSummaryOut>('/mixcut/assets/summary'),
  /* 某目标位置（精确产品+目录）已引用的原片 id：选择器据此排除「已添加」。
     空串分别是「未归属产品 / 未归档」，所以两个参数总是下发、不省略。 */
  referencedLibraryIds: (params: { productId: string; folderId: string }) =>
    api.get<MixcutReferencedIdsOut>('/mixcut/referenced-library-ids', params),
  products: (params: MixcutProductListParams = {}) =>
    api.get<MixcutProductOut[]>('/mixcut/products', {
      includeArchived: params.includeArchived,
    }),
  createProduct: (body: MixcutProductIn) =>
    api.post<MixcutProductOut>('/mixcut/products', body),
  updateProduct: (id: string, body: MixcutProductPatchIn) =>
    api.patch<MixcutProductOut>(`/mixcut/products/${id}`, body),
  deleteProduct: (id: string) => api.delete<MixcutRemovedOut>(`/mixcut/products/${id}`),
  folders: (productId?: string) =>
    api.get<MixcutFolderOut[]>('/mixcut/folders', { productId: productId || undefined }),
  createFolder: (body: MixcutFolderIn) =>
    api.post<MixcutFolderOut>('/mixcut/folders', body),
  updateFolder: (id: string, body: MixcutFolderPatchIn) =>
    api.patch<MixcutFolderOut>(`/mixcut/folders/${id}`, body),
  deleteFolder: (id: string) => api.delete<MixcutRemovedOut>(`/mixcut/folders/${id}`),
  // 复制目录：新目录树 + 其中的引用副本（跨产品粘贴也走它）。
  copyFolder: (id: string, body: MixcutFolderCopyIn) =>
    api.post<MixcutFolderCopyOut>(`/mixcut/folders/${id}/copy`, body),
  list: (params: MixcutAssetListParams) =>
    api.get<Page<MixcutAssetOut>>('/mixcut/assets', { ...params }, {
      paramsSerializer: REPEATED_ARRAY,
    }),
  add: (body: MixcutAssetsIn) => api.post<MixcutAssetsAddedOut>('/mixcut/assets', body),
  // 剪贴板：复制 = 新引用；移动跨产品也允许（拖拽只在产品内由界面限制）。
  copyAssets: (body: MixcutAssetCopyIn) =>
    api.post<MixcutAssetsCopiedOut>('/mixcut/assets/copy', body),
  moveAssets: (body: MixcutAssetMoveIn) =>
    api.post<MixcutAssetsMovedOut>('/mixcut/assets/move', body),
  // 详情 / 改 / 删都按**引用 id** 定位；素材库原片 id 只用于深链。
  detail: (referenceId: string) =>
    api.get<MixcutAssetOut>(`/mixcut/assets/${referenceId}`),
  patch: (referenceId: string, body: MixcutAssetPatchIn) =>
    api.patch<MixcutAssetOut>(`/mixcut/assets/${referenceId}`, body),
  remove: (referenceId: string) =>
    api.delete<MixcutAssetRemovedOut>(`/mixcut/assets/${referenceId}`),
  bulk: (body: MixcutBulkIn) => api.post<MixcutBulkOut>('/mixcut/assets/bulk', body),
  /* AI 分类：发起与取消会花钱（`mixcut:asset:classify`），读取只要素材读权限。
     生产配置（模型 / 提示词）仍由 LLM 配置页实体管理，这里只消费任务。 */
  createClassificationTask: (body: MixcutClassifyTaskIn) =>
    api.post<MixcutClassifyTaskOut>('/mixcut/classification/tasks', body),
  // 历史列表：全部任务、按发起时间倒序分页；只回汇总（逐条建议在详情里）。
  classificationTasks: (params: MixcutClassifyTaskListParams = {}) =>
    api.get<Page<MixcutClassifyTaskSummaryOut>>('/mixcut/classification/tasks', {
      ...params,
    }),
  classificationTask: (taskId: string) =>
    api.get<MixcutClassifyTaskOut>(`/mixcut/classification/tasks/${taskId}`),
  cancelClassificationTask: (taskId: string) =>
    api.post<MixcutClassifyTaskOut>(`/mixcut/classification/tasks/${taskId}/cancel`),
  // 应用是逐条确认的写入：类别/标签由审核视图人工改过后再提交。
  applyClassificationTask: (taskId: string, body: MixcutClassifyApplyIn) =>
    api.post<MixcutClassifyApplyOut>(
      `/mixcut/classification/tasks/${taskId}/apply`,
      body,
    ),
  retryClassificationSuggestion: (taskId: string, suggestionId: string) =>
    api.post<MixcutClassifyTaskOut>(
      `/mixcut/classification/tasks/${taskId}/suggestions/${suggestionId}/retry`,
    ),
  createCategory: (body: MixcutTaxonomyNameIn) =>
    api.post<MixcutCategoryOut>('/mixcut/categories', body),
  updateCategory: (id: string, body: MixcutTaxonomyPatchIn) =>
    api.patch<MixcutCategoryOut>(`/mixcut/categories/${id}`, body),
  deleteCategory: (id: string) => api.delete<MixcutRemovedOut>(`/mixcut/categories/${id}`),
  createTag: (body: MixcutTagCreateIn) => api.post<MixcutTagOut>('/mixcut/tags', body),
  updateTag: (id: string, body: MixcutTaxonomyPatchIn) =>
    api.patch<MixcutTagOut>(`/mixcut/tags/${id}`, body),
  deleteTag: (id: string) => api.delete<MixcutRemovedOut>(`/mixcut/tags/${id}`),
  listFrameworks: (mine = false) =>
    api.get<MixcutFrameworkOut[]>('/mixcut/frameworks', {
      mine: mine || undefined,
    }),
  createFramework: (body: MixcutFrameworkIn) =>
    api.post<MixcutFrameworkOut>('/mixcut/frameworks', body),
  updateFramework: (id: string, body: MixcutFrameworkPatchIn) =>
    api.patch<MixcutFrameworkOut>(`/mixcut/frameworks/${id}`, body),
  deleteFramework: (id: string) =>
    api.delete<MixcutRemovedOut>(`/mixcut/frameworks/${id}`),
  // 只读的运维范围限制：框架编辑器拿它当「成片上限」输入的唯一上界
  getLimits: () => api.get<MixcutLimitsOut>('/mixcut/limits'),
  estimateOrder: (body: MixcutEstimateIn) =>
    api.post<MixcutEstimateOut>('/mixcut/orders/estimate', body),
  // 口播预转写：只入队、不等待；重复调用同一 body 就是轮询（幂等）。
  prepareVoiceover: (body: MixcutVoiceoverPrepareIn) =>
    api.post<MixcutVoiceoverStatusOut>('/mixcut/orders/voiceover-prepare', body),
  // 口播词表：只读展示（错误形式→正确形式→备注），不参与判重。
  voiceoverTerms: () =>
    api.get<MixcutVoiceoverTermOut[]>('/mixcut/voiceover-terms'),
  // 补充/取消选择器：一次解析一段，返回硬边界内的原片与范围/池子标记
  previewPool: (body: MixcutPoolPreviewIn) =>
    api.post<MixcutPoolPreviewOut>('/mixcut/orders/pool-preview', body),
  createOrder: (body: MixcutOrderIn) => api.post<MixcutOrderOut>('/mixcut/orders', body),
  getOrder: (id: string) => api.get<MixcutOrderOut>(`/mixcut/orders/${id}`),
  reuseOrder: (id: string) =>
    api.get<MixcutOrderReuseOut>(`/mixcut/orders/${id}/reuse`),
  receiveOrderReview: (id: string) =>
    api.get<MixcutOrderReviewOut>(`/mixcut/orders/${id}/review`),
  listOrders: (params: MixcutOrderListParams) =>
    api.get<Page<MixcutOrderOut>>('/mixcut/orders', { ...params }),
  libraryCuts: (params: MixcutLibraryCutsParams = {}) =>
    api.get<MixcutLibraryPageOut>('/mixcut/library/cuts', { ...params }),
  updateOrder: (id: string, body: MixcutOrderPatchIn) =>
    api.patch<MixcutOrderOut>(`/mixcut/orders/${id}`, body),
  submitOrder: (id: string) => api.post<MixcutOrderOut>(`/mixcut/orders/${id}/submit`),
  retryCut: (id: string) => api.post<MixcutOrderOut>(`/mixcut/cuts/${id}/retry`),
  cancelOrder: (id: string) => api.post<MixcutOrderOut>(`/mixcut/orders/${id}/cancel`),
  listReviewers: () => api.get<MixcutReviewerOut[]>('/mixcut/reviewers'),
  listReviewOrders: () => api.get<MixcutOrderOut[]>('/mixcut/review/orders'),
  reviewCut: (id: string, body: MixcutReviewIn) =>
    api.post<MixcutOrderOut>(`/mixcut/cuts/${id}/review`, body),
  cutSubtitle: (cutId: string) =>
    api.get<MixcutCutSubtitleOut>(`/mixcut/cuts/${cutId}/subtitle`),
  updateCutSubtitle: (cutId: string, body: MixcutCutSubtitleUpdateIn) =>
    api.patch<MixcutCutSubtitleOut>(`/mixcut/cuts/${cutId}/subtitle`, body),
  approveAll: (orderId: string) =>
    api.post<MixcutReviewBatchOut>(`/mixcut/orders/${orderId}/review/approve-all`),
  /* 成片是几十 MB 的大文件，不能沿用实例默认的 20s 超时（慢机器/慢网络会直接
     中断）；与资产库 file/stream 一样给 10 分钟。 */
  video: (renderId: string) =>
    api.get<Blob>(
      `/mixcut/renders/${renderId}/video`,
      undefined,
      { responseType: 'blob', timeout: 600_000 },
    ),
  cutVideo: (cutId: string) =>
    api.get<Blob>(
      `/mixcut/cuts/${cutId}/video`,
      undefined,
      { responseType: 'blob', timeout: 600_000 },
    ),
  assetVideo: (url: string) =>
    api.get<Blob>(url, undefined, {
      responseType: 'blob',
      baseURL: '',
      timeout: 600_000,
    }),
};