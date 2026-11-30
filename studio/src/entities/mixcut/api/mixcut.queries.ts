import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { http } from '@/shared/api/http';
import type {
  MixcutAssetPatchIn,
  MixcutAssetsIn,
  MixcutBulkIn,
  MixcutFrameworkIn,
  MixcutFrameworkPatchIn,
  MixcutEstimateIn,
  MixcutOrderIn,
  MixcutOrderPatchIn,
  MixcutReviewIn,
  MixcutTaxonomyNameIn,
  MixcutTaxonomyPatchIn,
} from '@/shared/api/schema';
import { mixcutApi, type MixcutAssetListParams } from './mixcut.api';

export const mixcutKeys = {
  all: ['mixcut'] as const,
  taxonomy: () => [...mixcutKeys.all, 'taxonomy'] as const,
  assets: (params: MixcutAssetListParams) => [...mixcutKeys.all, 'assets', params] as const,
  frameworks: () => [...mixcutKeys.all, 'frameworks'] as const,
  orders: () => [...mixcutKeys.all, 'orders'] as const,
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
export function useMixcutFrameworks() {
  return useQuery({
    queryKey: mixcutKeys.frameworks(),
    queryFn: mixcutApi.listFrameworks,
    staleTime: 15_000,
  });
}

export function useSaveMixcutFramework() {
  const client = useQueryClient();
  const invalidate = () => void client.invalidateQueries({ queryKey: mixcutKeys.frameworks() });
  return {
    create: useMutation({
      mutationFn: (body: MixcutFrameworkIn) => mixcutApi.createFramework(body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, body }: { id: string; body: MixcutFrameworkPatchIn }) =>
        mixcutApi.updateFramework(id, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({
      mutationFn: (id: string) => mixcutApi.deleteFramework(id),
      onSuccess: invalidate,
    }),
  };
}


export function useMixcutOrders() {
  return useQuery({
    queryKey: mixcutKeys.orders(),
    queryFn: mixcutApi.listOrders,
    refetchInterval: (query) => {
      const orders = query.state.data ?? [];
      return orders.some((order) => order.status === 'rendering') ? 2500 : false;
    },
  });
}

export function useEstimateMixcutOrder() {
  return useMutation({
    mutationFn: (body: MixcutEstimateIn) => mixcutApi.estimateOrder(body),
  });
}

export function useCreateMixcutOrder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutOrderIn) => mixcutApi.createOrder(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.orders() });
    },
  });
}


export function useSubmitMixcutOrder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.submitOrder(id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.orders() });
    },
  });
}

export function useRetryMixcutCut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.retryCut(id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.orders() });
    },
  });
}


export function useMixcutRenderVideo(renderId: string | null) {
  const query = useQuery({
    queryKey: [...mixcutKeys.all, 'render-video', renderId],
    enabled: !!renderId,
    staleTime: 5 * 60_000,
    queryFn: async () => {
      const response = await http.get<Blob>(`/mixcut/renders/${renderId}/video`, {
        responseType: 'blob',
      });
      return response.data;
    },
  });
  const [url, setUrl] = useState<string | undefined>();
  useEffect(() => {
    if (!(query.data instanceof Blob)) {
      setUrl(undefined);
      return undefined;
    }
    const objectUrl = URL.createObjectURL(query.data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [query.data]);
  return { url, ...query };
}


export function useMixcutReviewOrders() {
  return useQuery({
    queryKey: [...mixcutKeys.all, 'review-orders'],
    queryFn: mixcutApi.listReviewOrders,
  });
}

export function useReviewMixcutCut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutReviewIn }) =>
      mixcutApi.reviewCut(id, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.all });
    },
  });
}

export function useApproveAllMixcutCuts() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (orderId: string) => mixcutApi.approveAll(orderId),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.all });
    },
  });
}


export function useCancelMixcutOrder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.cancelOrder(id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.orders() });
    },
  });
}


export function useMixcutReviewers() {
  return useQuery({
    queryKey: [...mixcutKeys.all, 'reviewers'],
    queryFn: mixcutApi.listReviewers,
    staleTime: 60_000,
  });
}


export function useUpdateMixcutDraft() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutOrderPatchIn }) =>
      mixcutApi.updateOrder(id, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: mixcutKeys.orders() });
    },
  });
}
