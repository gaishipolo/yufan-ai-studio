import { api } from '@/shared/api/http';
import type {
  MixcutAssetOut,
  MixcutAssetPatchIn,
  MixcutAssetRemovedOut,
  MixcutAssetsAddedOut,
  MixcutAssetsIn,
  MixcutTaxonomyOut,
  Page,
} from '@/shared/api/schema';

const REPEATED_ARRAY = { indexes: null } as const;

export interface MixcutAssetListParams {
  categoryId?: string;
  tagIds?: string[];
  q?: string;
  page?: number;
  pageSize?: number;
}

export const mixcutApi = {
  taxonomy: () => api.get<MixcutTaxonomyOut>('/mixcut/taxonomy'),
  list: (params: MixcutAssetListParams) =>
    api.get<Page<MixcutAssetOut>>('/mixcut/assets', { ...params }, {
      paramsSerializer: REPEATED_ARRAY,
    }),
  add: (body: MixcutAssetsIn) => api.post<MixcutAssetsAddedOut>('/mixcut/assets', body),
  patch: (libraryAssetId: string, body: MixcutAssetPatchIn) =>
    api.patch<MixcutAssetOut>(`/mixcut/assets/${libraryAssetId}`, body),
  remove: (libraryAssetId: string) =>
    api.delete<MixcutAssetRemovedOut>(`/mixcut/assets/${libraryAssetId}`),
};