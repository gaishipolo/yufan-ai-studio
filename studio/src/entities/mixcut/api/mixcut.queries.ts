import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  MixcutAssetPatchIn,
  MixcutAssetsIn,
  MixcutBulkIn,
  MixcutTaxonomyNameIn,
  MixcutTaxonomyPatchIn,
} from '@/shared/api/schema';
import { mixcutApi, type MixcutAssetListParams } from './mixcut.api';

export const mixcutKeys = {
  all: ['mixcut'] as const,
  taxonomy: () => [...mixcutKeys.all, 'taxonomy'] as const,
  assets: (params: MixcutAssetListParams) => [...mixcutKeys.all, 'assets', params] as const,
};

export function useMixcutTaxonomy() {
  return useQuery({
    queryKey: mixcutKeys.taxonomy(),
    queryFn: mixcutApi.taxonomy,
    staleTime: 30_000,
  });
}

export function useMixcutAssets(params: MixcutAssetListParams) {
  return useQuery({
    queryKey: mixcutKeys.assets(params),
    queryFn: () => mixcutApi.list(params),
    placeholderData: (previous) => previous,
  });
}

export function useAddMixcutAssets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutAssetsIn) => mixcutApi.add(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.all });
    },
  });
}

export function usePatchMixcutAsset() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutAssetPatchIn }) =>
      mixcutApi.patch(id, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.all });
    },
  });
}

export function useRemoveMixcutAsset() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.remove(id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.all });
    },
  });
}

export function useBulkMixcutAssets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutBulkIn) => mixcutApi.bulk(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.all });
    },
  });
}

export function useCategoryMutations() {
  const client = useQueryClient();
  const invalidate = () => void client.invalidateQueries({ queryKey: mixcutKeys.all });
  return {
    create: useMutation({
      mutationFn: (body: MixcutTaxonomyNameIn) => mixcutApi.createCategory(body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, body }: { id: string; body: MixcutTaxonomyPatchIn }) =>
        mixcutApi.updateCategory(id, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({
      mutationFn: (id: string) => mixcutApi.deleteCategory(id),
      onSuccess: invalidate,
    }),
  };
}

export function useTagMutations() {
  const client = useQueryClient();
  const invalidate = () => void client.invalidateQueries({ queryKey: mixcutKeys.all });
  return {
    create: useMutation({
      mutationFn: (body: MixcutTaxonomyNameIn) => mixcutApi.createTag(body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, body }: { id: string; body: MixcutTaxonomyPatchIn }) =>
        mixcutApi.updateTag(id, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({
      mutationFn: (id: string) => mixcutApi.deleteTag(id),
      onSuccess: invalidate,
    }),
  };
}