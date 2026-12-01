import { api } from '@/shared/api/http';
import type {
  MixcutAssetOut,
  MixcutAssetPatchIn,
  MixcutAssetRemovedOut,
  MixcutAssetsAddedOut,
  MixcutAssetsIn,
  MixcutBulkIn,
  MixcutBulkOut,
  MixcutCategoryOut,
  MixcutEstimateIn,
  MixcutEstimateOut,
  MixcutFrameworkIn,
  MixcutFrameworkOut,
  MixcutFrameworkPatchIn,
  MixcutOrderIn,
  MixcutOrderOut,
  MixcutOrderPatchIn,
  MixcutOrderReuseOut,
  MixcutOrderReviewOut,
  MixcutRemovedOut,
  MixcutReviewBatchOut,
  MixcutReviewerOut,
  MixcutReviewIn,
  MixcutTagOut,
  MixcutTaxonomyNameIn,
  MixcutTaxonomyOut,
  MixcutTaxonomyPatchIn,
  Page,
} from '@/shared/api/schema';

export interface MixcutAssetListParams {
  categoryId?: string;
  tagIds?: string[];
  q?: string;
  invalid?: boolean;
  page?: number;
  pageSize?: number;
}

export interface MixcutOrderListParams {
  status?: string;
  mine?: boolean;
  page?: number;
  pageSize?: number;
}

export const mixcutApi = {
  taxonomy: () => api.get<MixcutTaxonomyOut>('/mixcut/taxonomy'),
  list: (params: MixcutAssetListParams) =>
    api.get<Page<MixcutAssetOut>>('/mixcut/assets', { ...params }),
  add: (body: MixcutAssetsIn) => api.post<MixcutAssetsAddedOut>('/mixcut/assets', body),
  detail: (libraryAssetId: string) =>
    api.get<MixcutAssetOut>(`/mixcut/assets/${libraryAssetId}`),
  patch: (libraryAssetId: string, body: MixcutAssetPatchIn) =>
    api.patch<MixcutAssetOut>(`/mixcut/assets/${libraryAssetId}`, body),
  remove: (libraryAssetId: string) =>
    api.delete<MixcutAssetRemovedOut>(`/mixcut/assets/${libraryAssetId}`),
  bulk: (body: MixcutBulkIn) => api.post<MixcutBulkOut>('/mixcut/assets/bulk', body),
  createCategory: (body: MixcutTaxonomyNameIn) =>
    api.post<MixcutCategoryOut>('/mixcut/categories', body),
  updateCategory: (id: string, body: MixcutTaxonomyPatchIn) =>
    api.patch<MixcutCategoryOut>(`/mixcut/categories/${id}`, body),
  deleteCategory: (id: string) => api.delete<MixcutRemovedOut>(`/mixcut/categories/${id}`),
  createTag: (body: MixcutTaxonomyNameIn) => api.post<MixcutTagOut>('/mixcut/tags', body),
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
  estimateOrder: (body: MixcutEstimateIn) =>
    api.post<MixcutEstimateOut>('/mixcut/orders/estimate', body),
  createOrder: (body: MixcutOrderIn) => api.post<MixcutOrderOut>('/mixcut/orders', body),
  getOrder: (id: string) => api.get<MixcutOrderOut>(`/mixcut/orders/${id}`),
  reuseOrder: (id: string) =>
    api.get<MixcutOrderReuseOut>(`/mixcut/orders/${id}/reuse`),
  receiveOrderReview: (id: string) =>
    api.get<MixcutOrderReviewOut>(`/mixcut/orders/${id}/review`),
  listOrders: (params: MixcutOrderListParams) =>
    api.get<Page<MixcutOrderOut>>('/mixcut/orders', { ...params }),
  updateOrder: (id: string, body: MixcutOrderPatchIn) =>
    api.patch<MixcutOrderOut>(`/mixcut/orders/${id}`, body),
  submitOrder: (id: string) => api.post<MixcutOrderOut>(`/mixcut/orders/${id}/submit`),
  retryCut: (id: string) => api.post<MixcutOrderOut>(`/mixcut/cuts/${id}/retry`),
  cancelOrder: (id: string) => api.post<MixcutOrderOut>(`/mixcut/orders/${id}/cancel`),
  listReviewers: () => api.get<MixcutReviewerOut[]>('/mixcut/reviewers'),
  listReviewOrders: () => api.get<MixcutOrderOut[]>('/mixcut/review/orders'),
  reviewCut: (id: string, body: MixcutReviewIn) =>
    api.post<MixcutOrderOut>(`/mixcut/cuts/${id}/review`, body),
  approveAll: (orderId: string) =>
    api.post<MixcutReviewBatchOut>(`/mixcut/orders/${orderId}/review/approve-all`),
  video: (renderId: string) =>
    api.get<Blob>(
      `/mixcut/renders/${renderId}/video`,
      undefined,
      { responseType: 'blob' },
    ),
  assetVideo: (url: string) =>
    api.get<Blob>(url, undefined, { responseType: 'blob', baseURL: '' }),
};