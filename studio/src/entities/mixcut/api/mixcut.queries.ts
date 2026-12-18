import { useEffect, useRef, useState } from 'react';
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';

import type {
  MixcutAssetCopyIn,
  MixcutAssetMoveIn,
  MixcutAssetPatchIn,
  MixcutAssetsIn,
  MixcutBulkIn,
  MixcutClassifyApplyIn,
  MixcutClassifyApplyOut,
  MixcutClassifyTaskIn,
  MixcutClassifyTaskOut,
  MixcutCutSubtitleOut,
  MixcutCutSubtitleUpdateIn,
  MixcutFolderCopyIn,
  MixcutFolderIn,
  MixcutFolderPatchIn,
  MixcutFrameworkIn,
  MixcutFrameworkPatchIn,
  MixcutEstimateIn,
  MixcutOrderIn,
  MixcutOrderOut,
  MixcutOrderPatchIn,
  MixcutOrderReviewOut,
  MixcutOrderSegment,
  MixcutProductIn,
  MixcutProductPatchIn,
  MixcutReviewIn,
  MixcutTagCreateIn,
  MixcutTaxonomyNameIn,
  MixcutTaxonomyPatchIn,
  MixcutVoiceoverPrepareIn,
} from '@/shared/api/schema';
import {
  mixcutApi,
  type MixcutAssetListParams,
  type MixcutClassifyTaskListParams,
  type MixcutLibraryCutsParams,
  type MixcutOrderListParams,
  type MixcutProductListParams,
  type MixcutTaxonomyParams,
} from './mixcut.api';

export const mixcutKeys = {
  all: ['mixcut'] as const,
  taxonomy: (params: MixcutTaxonomyParams = {}) =>
    [...mixcutKeys.all, 'taxonomy', params] as const,
  assetSummary: () => [...mixcutKeys.all, 'asset-summary'] as const,
  /** 某位置的已引用原片 id：入库/删除/搬移后必须重算，选择器的排除集合依赖它 */
  referencedIds: (productId: string, folderId: string) =>
    [...mixcutKeys.all, 'referenced-ids', productId, folderId] as const,
  products: (includeArchived?: boolean) =>
    [...mixcutKeys.all, 'products', includeArchived ?? 'default'] as const,
  folders: (productId?: string) => [...mixcutKeys.all, 'folders', productId ?? ''] as const,
  assets: (params: MixcutAssetListParams) => [...mixcutKeys.all, 'assets', params] as const,
  asset: (id: string) => [...mixcutKeys.all, 'asset', id] as const,
  frameworks: (mine = false) => [...mixcutKeys.all, 'frameworks', mine] as const,
  limits: () => [...mixcutKeys.all, 'limits'] as const,
  voiceoverTerms: () => [...mixcutKeys.all, 'voiceover-terms'] as const,
  orders: (params: MixcutOrderListParams) => [...mixcutKeys.all, 'orders', params] as const,
  libraryCuts: (params: MixcutLibraryCutsParams) =>
    [...mixcutKeys.all, 'library-cuts', params] as const,
  order: (id: string) => [...mixcutKeys.all, 'order', id] as const,
  reviewDetail: (id: string) => [...mixcutKeys.all, 'review-detail', id] as const,
  cutSubtitle: (cutId: string) =>
    [...mixcutKeys.all, 'cut-subtitle', cutId] as const,
  reuse: (id: string) => [...mixcutKeys.all, 'reuse', id] as const,
  poolPreview: (productId: string, segment: MixcutOrderSegment) =>
    [...mixcutKeys.all, 'pool-preview', productId, segment] as const,
  classifyTask: (taskId: string) => [...mixcutKeys.all, 'classify-task', taskId] as const,
  classifyHistory: (params: MixcutClassifyTaskListParams = {}) =>
    [...mixcutKeys.all, 'classify-history', params] as const,
};

/* ------------------------------------------------------------------ 自适应轮询 */

const POLL_BASE_MS = 2_500;
const POLL_CAP_MS = 30_000;

/**
 * 轮询间隔：基础 2.5s，失败次数每加一次翻倍，封顶 30s；成功会重置
 * （`fetchFailureCount` 归零，下一次又回到 2.5s）。
 *
 * 失败时退避而不是继续每 2.5s 打一次：接口挂了的时候，固定间隔只会把浏览器
 * 和后端一起拖慢，日志也会被同一类错误刷满。
 */
export function adaptivePollDelay(failureCount: number): number {
  const growth = 2 ** Math.max(0, Math.floor(failureCount));
  return Math.min(POLL_CAP_MS, POLL_BASE_MS * growth);
}

/**
 * 每次「开始新一轮 fetch」React Query 都会把 `fetchFailureCount` 归零
 * （`fetchState()` 里重置），所以它只能表示**一次请求内部**的重试次数，
 * 无法跨轮询累计。这里按 `queryHash` 记录「连续失败轮数」：
 *
 * - 状态 success → 清零（成功重置）；
 * - 状态 error 且 `errorUpdatedAt` 变了 → 失败轮数 +1（同一次错误只记一次）；
 * - 请求在途（pending/fetching）→ 沿用当前轮数，间隔保持退避值。
 */
type PollBackoff = { failures: number; lastErrorAt: number };
const pollBackoffs = new Map<string, PollBackoff>();

/** 仅测试使用：清空跨 queryKey 的失败轮数，避免用例互相污染。 */
export function resetPollBackoff(): void {
  pollBackoffs.clear();
}

function notePollOutcome(query: {
  queryHash: string;
  state: { status: string; errorUpdatedAt: number };
}): number {
  const current = pollBackoffs.get(query.queryHash);
  if (query.state.status === 'success') {
    if (current) pollBackoffs.delete(query.queryHash);
    return 0;
  }
  if (query.state.status === 'error') {
    if (!current) {
      pollBackoffs.set(query.queryHash, {
        failures: 1,
        lastErrorAt: query.state.errorUpdatedAt,
      });
      return 1;
    }
    if (current.lastErrorAt !== query.state.errorUpdatedAt) {
      current.failures += 1;
      current.lastErrorAt = query.state.errorUpdatedAt;
    }
    return current.failures;
  }
  return current?.failures ?? 0;
}

/**
 * 给 React Query 的 `refetchInterval` 用的判定：`shouldPoll(data)` 为 true 时
 * 返回按**连续失败轮数**退避的间隔，否则返回 false（终态/离开页面即停止，
 * 同时清掉该 query 的失败计数）。
 */
export function adaptiveInterval(shouldPoll: (data: unknown) => boolean) {
  return (query: {
    queryHash: string;
    state: { data?: unknown; status: string; errorUpdatedAt: number };
  }): number | false => {
    const failures = notePollOutcome(query);
    if (!shouldPoll(query.state.data)) {
      pollBackoffs.delete(query.queryHash);
      return false;
    }
    return adaptivePollDelay(failures);
  };
}

/** 任务摘要/审片队列共用：任一工单还在排队/渲染就需要继续轮询。 */
export function isTaskPageActive(items: unknown): boolean {
  if (!Array.isArray(items)) return false;
  return items.some(
    (item) =>
      typeof item === 'object' &&
      item !== null &&
      ((item as { phase?: string }).phase === 'queued' ||
        (item as { phase?: string }).phase === 'rendering'),
  );
}

/**
 * 素材写操作后只刷新素材相关视图。
 *
 * 不再整体失效 `mixcutKeys.all`：整体失效会把分类任务/建议和订单一起打回重拉，
 * 正在轮询的分类任务会被打断（重新排队、看起来像卡住）。这里按前缀精确失效。
 *
 * `folders` 默认刷新（移动/入库会改目录计数）；`products` 只在会改产品卡引用数
 * 的写操作上显式打开（搬移/复制可能跨产品，入参与源产品无关，无法就地判断）。
 */
function invalidateAssetViews(
  client: QueryClient,
  options: { products?: boolean; folders?: boolean } = {},
) {
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'assets'] });
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'asset'] });
  void client.invalidateQueries({ queryKey: mixcutKeys.assetSummary() });
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'taxonomy'] });
  // 片段候选池按产品/目录/标签取素材：素材或分类一变，预览不能再挂旧候选。
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'pool-preview'] });
  /* 「该位置已添加」的排除集合：入库/删除/搬移都会改它。不失效的话，
     下次打开选择器会拿旧集合，把已经加进去的原片再列一遍。 */
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'referenced-ids'] });
  if (options.folders ?? true) {
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'folders'] });
  }
  if (options.products) {
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'products'] });
  }
}

export function useMixcutTaxonomy(
  params: MixcutTaxonomyParams = {},
  options: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: mixcutKeys.taxonomy(params),
    queryFn: () => mixcutApi.taxonomy(params),
    staleTime: 30_000,
    enabled: options.enabled ?? true,
  });
}

/** 产品墙特殊卡：全部引用 / 未归属 / 未归档 / 失效。 */
export function useMixcutAssetSummary() {
  return useQuery({
    queryKey: mixcutKeys.assetSummary(),
    queryFn: mixcutApi.assetSummary,
    staleTime: 15_000,
  });
}

/** 素材库产品卡片墙的数据源：只读列表 + 引用数。 */
export function useMixcutProducts(params: MixcutProductListParams = {}) {
  return useQuery({
    queryKey: mixcutKeys.products(params.includeArchived),
    queryFn: () => mixcutApi.products(params),
    staleTime: 15_000,
  });
}

/** 产品下的文件夹（只读列表，前端自己按 parentId 拼树）。 */
export function useMixcutFolders(productId?: string, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: mixcutKeys.folders(productId),
    queryFn: () => mixcutApi.folders(productId),
    staleTime: 15_000,
    enabled: options.enabled ?? true,
  });
}

export function useMixcutAssets(
  params: MixcutAssetListParams,
  options: { enabled?: boolean; keepPreviousData?: boolean } = {},
) {
  return useQuery({
    queryKey: mixcutKeys.assets(params),
    queryFn: () => mixcutApi.list(params),
    // 翻页时保留上一页避免闪空；切换产品/视图/筛选时不要拿旧范围的数据顶替。
    placeholderData: options.keepPreviousData === false ? undefined : (previous) => previous,
    enabled: options.enabled ?? true,
  });
}

/**
 * 某个目标位置已经引用的原片 id。
 *
 * `destination` 为 null（还没选落点 / 弹窗已关）时不发请求。返回集合用于
 * 选择器按位置排除已添加项；不按创建人过滤 —— 混剪素材库本身是共享空间。
 */
export function useMixcutReferencedLibraryIds(
  destination: { productId: string; folderId: string } | null,
) {
  return useQuery({
    queryKey: mixcutKeys.referencedIds(
      destination?.productId ?? '',
      destination?.folderId ?? '',
    ),
    queryFn: () => mixcutApi.referencedLibraryIds(destination!),
    enabled: destination !== null,
    staleTime: 15_000,
  });
}

export function useMixcutAssetDetail(referenceId: string | null) {
  return useQuery({
    queryKey: mixcutKeys.asset(referenceId ?? ''),
    enabled: !!referenceId,
    queryFn: () => mixcutApi.detail(referenceId!),
  });
}

export function useAddMixcutAssets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutAssetsIn) => mixcutApi.add(body),
    // 入库可能带产品，产品卡引用数要一起刷新。
    onSuccess: () => invalidateAssetViews(client, { products: true }),
  });
}

export function usePatchMixcutAsset() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutAssetPatchIn }) =>
      mixcutApi.patch(id, body),
    onSuccess: () => invalidateAssetViews(client),
  });
}

export function useRemoveMixcutAsset() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.remove(id),
    // 移出会改所属产品的引用数。
    onSuccess: () => invalidateAssetViews(client, { products: true }),
  });
}

export function useBulkMixcutAssets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutBulkIn) => mixcutApi.bulk(body),
    // 批量设为产品/移出都会改产品卡计数，动作在入参里，无法只按类型决定。
    onSuccess: () => invalidateAssetViews(client, { products: true }),
  });
}

/** 剪贴板粘贴素材：复制 = 新引用；移动 = 改位置（跨产品也允许）。 */
export function useCopyMixcutAssets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutAssetCopyIn) => mixcutApi.copyAssets(body),
    // 可能复制到别的产品，产品卡引用数一起刷新。
    onSuccess: () => invalidateAssetViews(client, { products: true }),
  });
}

export function useMoveMixcutAssets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutAssetMoveIn) => mixcutApi.moveAssets(body),
    // 可能搬去别的产品，源/目标产品卡引用数都要重算。
    onSuccess: () => invalidateAssetViews(client, { products: true }),
  });
}

/** 复制目录（含其中的引用）：跨产品粘贴也走这里。 */
export function useCopyMixcutFolder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutFolderCopyIn }) =>
      mixcutApi.copyFolder(id, body),
    onSuccess: () => invalidateAssetViews(client, { products: true }),
  });
}

/** 产品/文件夹的增删改：由 `mixcut:taxonomy:manage` 守护，改完刷新整棵组织视图。 */
export function useProductMutations() {
  const client = useQueryClient();
  const invalidate = () => void client.invalidateQueries({ queryKey: mixcutKeys.all });
  return {
    create: useMutation({
      mutationFn: (body: MixcutProductIn) => mixcutApi.createProduct(body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, body }: { id: string; body: MixcutProductPatchIn }) =>
        mixcutApi.updateProduct(id, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({
      mutationFn: (id: string) => mixcutApi.deleteProduct(id),
      onSuccess: invalidate,
    }),
  };
}

export function useFolderMutations() {
  const client = useQueryClient();
  const invalidate = () => void client.invalidateQueries({ queryKey: mixcutKeys.all });
  return {
    create: useMutation({
      mutationFn: (body: MixcutFolderIn) => mixcutApi.createFolder(body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, body }: { id: string; body: MixcutFolderPatchIn }) =>
        mixcutApi.updateFolder(id, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({
      mutationFn: (id: string) => mixcutApi.deleteFolder(id),
      onSuccess: invalidate,
    }),
  };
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
      mutationFn: (body: MixcutTagCreateIn) => mixcutApi.createTag(body),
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
export function useMixcutFrameworks(mine = false) {
  return useQuery({
    queryKey: mixcutKeys.frameworks(mine),
    queryFn: () => mixcutApi.listFrameworks(mine),
    staleTime: 15_000,
  });
}

/**
 * 当前运维全局成片上限。配方编辑器用它做输入上界：
 * 运维改值要尽快可见（staleTime 0），且只在需要时取（如抽屉打开）。
 */
export function useMixcutLimits(options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: mixcutKeys.limits(),
    queryFn: mixcutApi.getLimits,
    staleTime: 0,
    enabled: options.enabled ?? true,
  });
}

export function useSaveMixcutFramework() {
  const client = useQueryClient();
  const invalidate = () => void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'frameworks'] });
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


export function useMixcutOrders(params: MixcutOrderListParams) {
  return useQuery({
    queryKey: mixcutKeys.orders(params),
    queryFn: () => mixcutApi.listOrders(params),
    refetchInterval: (query) => {
      const orders = query.state.data?.items ?? [];
      return orders.some((order) => order.status === 'rendering') ? 2500 : false;
    },
  });
}

export function useMixcutOrderReuse(orderId: string | null) {
  return useQuery({
    queryKey: mixcutKeys.reuse(orderId ?? ''),
    enabled: !!orderId,
    queryFn: () => mixcutApi.reuseOrder(orderId!),
    retry: false,
  });
}

export function useMixcutLibraryCuts(params: MixcutLibraryCutsParams = {}) {
  return useQuery({
    queryKey: mixcutKeys.libraryCuts(params),
    queryFn: () => mixcutApi.libraryCuts(params),
    // 改筛选/排序/翻页时保留上一份结果直到新数据到达：否则每次都会闪成
    // 两行骨架屏再换回列表，页面高度和滚动条来回跳（筛选抖动）。
    placeholderData: (previous) => previous,
    refetchOnWindowFocus: true,
  });
}

export function useMixcutOrder(orderId: string | null) {
  return useQuery({
    queryKey: mixcutKeys.order(orderId ?? ''),
    enabled: !!orderId,
    queryFn: () => mixcutApi.getOrder(orderId!),
    // 渲染中才轮询；失败按次数退避，终态立即停止。
    refetchInterval: adaptiveInterval(
      (data) =>
        (data as MixcutOrderOut | undefined)?.status === 'rendering',
    ),
    // 全局默认关闭焦点刷新；任务详情切回标签页要立刻对齐后台状态。
    refetchOnWindowFocus: true,
  });
}

export function useMixcutReviewDetail(orderId: string | null) {
  return useQuery({
    queryKey: mixcutKeys.reviewDetail(orderId ?? ''),
    enabled: !!orderId,
    queryFn: () => mixcutApi.receiveOrderReview(orderId!),
    // 重做后 cut 进入 queued/rendering：审片详情要自动跟到新状态。
    refetchInterval: adaptiveInterval((data) =>
      ((data as MixcutOrderReviewOut | undefined)?.order.cuts ?? []).some(
        (cut) => cut.status === 'queued' || cut.status === 'rendering',
      ),
    ),
    refetchOnWindowFocus: true,
  });
}

export function useEstimateMixcutOrder() {
  return useMutation({
    mutationFn: (body: MixcutEstimateIn) => mixcutApi.estimateOrder(body),
  });
}

/** 口播预转写：同 body 重复调用即幂等轮询；不额外做缓存/失效。 */
export function usePrepareMixcutVoiceover() {
  return useMutation({
    mutationFn: (body: MixcutVoiceoverPrepareIn) =>
      mixcutApi.prepareVoiceover(body),
  });
}

/** 审片字幕文本：仅自动字幕单请求；cutId 为空不请求。 */
export function useMixcutCutSubtitle(cutId: string | null, enabled = true) {
  return useQuery({
    queryKey: mixcutKeys.cutSubtitle(cutId ?? ''),
    enabled: !!cutId && enabled,
    queryFn: () => mixcutApi.cutSubtitle(cutId!),
  });
}

/** 保存审片字幕文本：成功写回字幕缓存并刷新审片详情。 */
export function useUpdateMixcutCutSubtitle() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      cutId,
      body,
    }: {
      cutId: string;
      body: MixcutCutSubtitleUpdateIn;
    }) => mixcutApi.updateCutSubtitle(cutId, body),
    onSuccess: (data: MixcutCutSubtitleOut) => {
      client.setQueryData(mixcutKeys.cutSubtitle(data.cutId), data);
      void client.invalidateQueries({
        queryKey: mixcutKeys.reviewDetail(data.orderId),
      });
    },
  });
}

/** 口播词表：只读静态内容，不参与判重。 */
export function useMixcutVoiceoverTerms() {
  return useQuery({
    queryKey: mixcutKeys.voiceoverTerms(),
    queryFn: mixcutApi.voiceoverTerms,
    staleTime: Infinity,
  });
}

/**
 * 某一段的候选池明细（补充/取消选择器的数据源）。
 *
 * 只在选择器打开时才查：后端把「范围内 / 范围外」分成两组各自截断返回，
 * 范围标记（是否已在目录/标签内）和最终池成员都由后端解析，前端不自己重算一遍
 * 软边界，避免「界面说能补、接口报越界」。
 */
export function useMixcutPoolPreview(
  productId: string,
  segment: MixcutOrderSegment,
  options: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: mixcutKeys.poolPreview(productId, segment),
    queryFn: () => mixcutApi.previewPool({ productId, segment }),
    enabled: (options.enabled ?? true) && !!productId,
    staleTime: 10_000,
  });
}

export function useCreateMixcutOrder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: MixcutOrderIn) => mixcutApi.createOrder(body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'orders'] });
    },
  });
}


export function useSubmitMixcutOrder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.submitOrder(id),
    onSuccess: (order: MixcutOrderOut) => {
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'orders'] });
      invalidateTaskSummaries(client);
      // 详情页有自己的单数键：只失效列表时，详情会一直停在旧状态。
      void client.invalidateQueries({ queryKey: mixcutKeys.order(order.id) });
    },
  });
}

export function useRetryMixcutCut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.retryCut(id),
    onSuccess: (order: MixcutOrderOut) => {
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'orders'] });
      invalidateTaskSummaries(client);
      // 审片页/详情可能同时开着：重试后 cut 状态与审核数据都要重拉。
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'review-detail'] });
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'review-orders'] });
      void client.invalidateQueries({ queryKey: mixcutKeys.order(order.id) });
    },
  });
}


function useBlobUrl(data: Blob | undefined) {
  const [url, setUrl] = useState<string | undefined>();
  useEffect(() => {
    if (!(data instanceof Blob)) {
      setUrl(undefined);
      return undefined;
    }
    const objectUrl = URL.createObjectURL(data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [data]);
  return url;
}

/* 成片 Blob 单条几十 MB：gcTime 设 0，播放器一卸载（切换/收起/关弹窗）就从
   缓存里清掉，不在后台继续占内存；重新打开再拉一次即可。 */
export function useMixcutRenderVideo(renderId: string | null) {
  const query = useQuery({
    queryKey: [...mixcutKeys.all, 'render-video', renderId],
    enabled: !!renderId,
    retry: false,
    staleTime: 5 * 60_000,
    gcTime: 0,
    queryFn: () => mixcutApi.video(renderId!),
  });
  return { ...query, url: useBlobUrl(query.data) };
}

/** 按 cut 取成片：待审走临时文件，通过后走资产库存档（混剪域权限，不查资产库 ACL）。 */
export function useMixcutCutVideo(cutId: string | null) {
  const query = useQuery({
    queryKey: [...mixcutKeys.all, 'cut-video', cutId],
    enabled: !!cutId,
    retry: false,
    staleTime: 5 * 60_000,
    gcTime: 0,
    queryFn: () => mixcutApi.cutVideo(cutId!),
  });
  return { ...query, url: useBlobUrl(query.data) };
}

export function useMixcutAssetVideo(streamUrl: string | null) {
  const query = useQuery({
    queryKey: [...mixcutKeys.all, 'asset-video', streamUrl],
    enabled: !!streamUrl,
    retry: false,
    staleTime: 5 * 60_000,
    /* 素材视频是大 Blob：streamUrl 变空（关预览/切下一条）即释放，不在缓存留 5 分钟 */
    gcTime: 0,
    queryFn: () => mixcutApi.assetVideo(streamUrl!),
  });
  return { ...query, url: useBlobUrl(query.data) };
}


export function useMixcutReviewOrders() {
  return useQuery({
    queryKey: [...mixcutKeys.all, 'review-orders'],
    queryFn: mixcutApi.listReviewOrders,
  });
}

/** 任务中心/审片队列的 summary 缓存：订单状态一变就要按新 phase/计数重排。 */
function invalidateTaskSummaries(client: ReturnType<typeof useQueryClient>) {
  void client.invalidateQueries({
    queryKey: [...mixcutKeys.all, 'order-summaries'],
  });
  void client.invalidateQueries({
    queryKey: [...mixcutKeys.all, 'review-summaries'],
  });
}

function invalidateReviewData(client: ReturnType<typeof useQueryClient>) {
  invalidateTaskSummaries(client);
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'library-cuts'] });
  // 只刷新工单/审片数据。不要失效 render-video：通过后临时视频已删除，
  // 重拉旧查询只会制造一次注定 404。
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'orders'] });
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'review-orders'] });
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'review-detail'] });
}

export function useReviewMixcutCut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutReviewIn }) =>
      mixcutApi.reviewCut(id, body),
    onSuccess: (order: MixcutOrderOut) => {
      // 乐观写回审片详情：重做后 cut 进入 queued，列表/统计要立刻反映，
      // 不能等 refetch。reviews 保留旧值（本次审核记录由服务端随后对账）。
      client.setQueryData<MixcutOrderReviewOut>(
        mixcutKeys.reviewDetail(order.id),
        (current) => {
          const cuts = order.cuts ?? [];
          return {
            order,
            reviews: current?.reviews ?? [],
            approvedCount: cuts.filter((cut) => cut.status === 'approved').length,
            rejectedCount: cuts.filter((cut) => cut.status === 'discarded').length,
            pendingCount: cuts.filter((cut) => cut.status === 'pending_review').length,
          };
        },
      );
      invalidateReviewData(client);
    },
  });
}

export function useApproveAllMixcutCuts() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (orderId: string) => mixcutApi.approveAll(orderId),
    onSuccess: () => invalidateReviewData(client),
  });
}


export function useCancelMixcutOrder() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => mixcutApi.cancelOrder(id),
    onSuccess: (order: MixcutOrderOut) => {
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'orders'] });
      invalidateTaskSummaries(client);
      void client.invalidateQueries({ queryKey: mixcutKeys.order(order.id) });
    },
  });
}


export function useMixcutReviewers(enabled = true) {
  return useQuery({
    queryKey: [...mixcutKeys.all, 'reviewers'],
    queryFn: mixcutApi.listReviewers,
    staleTime: 60_000,
    enabled,
  });
}


export function useUpdateMixcutDraft() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: MixcutOrderPatchIn }) =>
      mixcutApi.updateOrder(id, body),
    onSuccess: (order: MixcutOrderOut) => {
      void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'orders'] });
      invalidateTaskSummaries(client);
      void client.invalidateQueries({ queryKey: mixcutKeys.order(order.id) });
    },
  });
}

/** 任务还在产出建议：只有排队/运行时才值得轮询。 */
export function isClassifyTaskActive(status: string | undefined): boolean {
  return status === 'queued' || status === 'running';
}

/**
 * 是否继续轮询分类任务。
 *
 * 取消只会把任务置为 `cancelled`，正在请求的那一条要等模型返回才收口；
 * 如果只看任务状态就停轮询，弹窗会把「处理中」冻住成僵尸。所以任务终态后
 * 仍要看有没有 `running` 建议，等它落定再停。
 */
export function classifyTaskNeedsPolling(task: MixcutClassifyTaskOut | undefined): boolean {
  if (!task) return false;
  if (isClassifyTaskActive(task.status)) return true;
  return (task.suggestions ?? []).some((suggestion) => suggestion.status === 'running');
}

/**
 * 发起一次 AI 分类任务。
 *
 * 建任务不改素材（只有建议），所以这里不刷新列表；等任务走到终态时
 * 由 `useMixcutClassifyTask` 统一刷新一次，避免「刚发起就闪一下」。
 */
export function useCreateMixcutClassifyTask() {
  return useMutation({
    mutationFn: (body: MixcutClassifyTaskIn) => mixcutApi.createClassificationTask(body),
  });
}

/**
 * 分类任务历史：全部任务、按发起时间倒序分页。
 *
 * 不做缓存（`staleTime: 0` + 每次打开重取）：这一屏就是用来找「刚刚跑完的那条」，
 * 拿着几分钟前的列表点进去会看到旧状态。列表只回汇总，重量在详情里。
 *
 * `keepPreviousData` 只在翻页时为真：切页时保留上一页，避免列表闪成骨架/空态；
 * 首次打开仍然是「没有旧数据」→ 老老实实显示骨架，不拿缓存冒充最新。
 */
export function useMixcutClassifyHistory(
  params: MixcutClassifyTaskListParams = {},
  options: { keepPreviousData?: boolean } = {},
) {
  return useQuery({
    queryKey: mixcutKeys.classifyHistory(params),
    queryFn: () => mixcutApi.classificationTasks(params),
    staleTime: 0,
    refetchOnMount: 'always',
    placeholderData: options.keepPreviousData ? (previous) => previous : undefined,
  });
}

/**
 * 读取分类任务并**只在进行中轮询**（2.5s）。任务与在途建议都落定后停。
 *
 * 任务在后台跑，弹窗只是观察者：关闭弹窗停止轮询，任务继续；重新打开时
 * 立刻拉一次最新状态。取消后任务虽是终态，但在途那条仍会跑完——轮询继续
 * 到它落定，否则弹窗会停在「处理中」。终态时刷新素材列表/计数，因为建议
 * 虽然不自动写素材，用户仍需要看到最新的未分类计数（以及后续审核页的结果）。
 */
export function useMixcutClassifyTask(taskId: string | null) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: mixcutKeys.classifyTask(taskId ?? ''),
    enabled: !!taskId,
    queryFn: () => mixcutApi.classificationTask(taskId!),
    // 排队也能被 worker 很快领走，用短间隔；取消后仍有在途建议时继续跟到落定。
    refetchInterval: (current) =>
      classifyTaskNeedsPolling(current.state.data) ? 2500 : false,
  });

  // 同一个任务只刷新一次列表：轮询可能多次返回同一终态。
  const refreshedTask = useRef<string | null>(null);
  const status = query.data?.status;
  useEffect(() => {
    if (!taskId || !status || isClassifyTaskActive(status)) return;
    if (refreshedTask.current === taskId) return;
    refreshedTask.current = taskId;
    // 只刷素材集合/计数：任务与建议自己就是这次查询的数据。
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'assets'] });
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'asset'] });
    void client.invalidateQueries({ queryKey: mixcutKeys.assetSummary() });
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'taxonomy'] });
  }, [client, status, taskId]);

  return query;
}

/** 取消任务：未开始的建议会被后端置为「已跳过」，把返回值写回缓存省一次读取。 */
export function useCancelMixcutClassifyTask() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (taskId: string) => mixcutApi.cancelClassificationTask(taskId),
    onSuccess: (task: MixcutClassifyTaskOut) => {
      client.setQueryData(mixcutKeys.classifyTask(task.id), task);
    },
  });
}

/**
 * 应用建议后素材真的被改了：列表、详情、未分类计数和类别/标签统计一起失效。
 *
 * 任务与建议用响应里的 `task` 直接写回缓存（应用接口已返回重算后的汇总），
 * 少一次读取，也避免「审核页显示已应用、进度条还是旧的」。
 */
function invalidateClassifiedAssets(client: QueryClient) {
  // 分类只改类别/标签：素材集合、详情、未分类计数、词表统计；目录计数不变。
  invalidateAssetViews(client, { folders: false });
}

/**
 * 应用一批（部分/全部）已完成的建议。
 *
 * 单条冲突不会让整批失败：调用方根据 `results` 逐条展示 applied/skipped 与原因；
 * 任务缓存用响应里的 `task` 写回，其它建议的结果保持不变。
 */
export function useApplyMixcutClassifyTask() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ taskId, body }: { taskId: string; body: MixcutClassifyApplyIn }) =>
      mixcutApi.applyClassificationTask(taskId, body),
    onSuccess: (result: MixcutClassifyApplyOut) => {
      client.setQueryData(mixcutKeys.classifyTask(result.task.id), result.task);
      invalidateClassifiedAssets(client);
    },
  });
}

/** 重试一条失败建议：任务会退回 running，后台只重跑这一条。 */
export function useRetryMixcutClassifySuggestion() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      taskId,
      suggestionId,
    }: {
      taskId: string;
      suggestionId: string;
    }) => mixcutApi.retryClassificationSuggestion(taskId, suggestionId),
    onSuccess: (task: MixcutClassifyTaskOut) => {
      client.setQueryData(mixcutKeys.classifyTask(task.id), task);
    },
  });
}
