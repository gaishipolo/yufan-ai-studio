import { useQuery } from '@tanstack/react-query';
import type {
  MixcutOrderSummaryOut,
  MixcutTaskCenterPageOut,
} from '@/shared/api/schema';
import { adaptiveInterval, isTaskPageActive, mixcutKeys } from './mixcut.queries';
import { taskApi, type MixcutOrderSummaryParams } from './task.api';

/**
 * 任务中心/审片队列的 React Query 层。
 *
 * 只新增 summary 查询；详情/审片/写操作复用 `mixcut.queries` 的既有实现
 * （这里 re-export，不复制逻辑）。
 */
export {
  useApproveAllMixcutCuts,
  useMixcutCutSubtitle,
  useMixcutOrder,
  useMixcutReviewDetail,
  useRetryMixcutCut,
  useReviewMixcutCut,
  useUpdateMixcutCutSubtitle,
} from './mixcut.queries';

export const taskKeys = {
  // 前缀与 mixcut 共用：提交/审片/取消时按 `order-summaries` 前缀统一失效。
  orderSummaries: (params: MixcutOrderSummaryParams) =>
    [...mixcutKeys.all, 'order-summaries', params] as const,
  reviewSummaries: () => [...mixcutKeys.all, 'review-summaries'] as const,
  renderError: (renderId: string) =>
    [...mixcutKeys.all, 'render-error', renderId] as const,
};

/**
 * 任务中心列表（轻量 summary）。
 *
 * 轮询：任一条 phase 是 queued/rendering 时按 2.5s 起、失败指数退避到 30s；
 * 终态停止；后台标签默认暂停；切回标签立即刷新（全局默认关闭）。
 */
export function useMixcutOrderSummaries(params: MixcutOrderSummaryParams) {
  return useQuery({
    queryKey: taskKeys.orderSummaries(params),
    queryFn: () => taskApi.orderSummaries(params),
    refetchInterval: adaptiveInterval((data) => {
      const page = data as MixcutTaskCenterPageOut | undefined;
      // 还没拿到成功数据（首屏失败）也继续按退避重试：列表的失败态由页面
      // 同时提供手动重试，轮询只是别让后端恢复后还得靠用户刷新。
      return page ? isTaskPageActive(page.items) : true;
    }),
    refetchOnWindowFocus: true,
  });
}

/** 审片队列（轻量 summary）：同样的退避轮询与焦点刷新。 */
export function useMixcutReviewSummaries() {
  return useQuery({
    queryKey: taskKeys.reviewSummaries(),
    queryFn: taskApi.reviewSummaries,
    refetchInterval: adaptiveInterval((data) => {
      const items = data as MixcutOrderSummaryOut[] | undefined;
      return items ? isTaskPageActive(items) : true;
    }),
    refetchOnWindowFocus: true,
  });
}


/** 渲染错误详情：只有打开弹窗时才请求（renderId 为空不请求）。 */
export function useRenderError(renderId: string | null, enabled = true) {
  return useQuery({
    queryKey: taskKeys.renderError(renderId ?? ''),
    queryFn: () => taskApi.getRenderError(renderId!),
    enabled: !!renderId && enabled,
    retry: false,
  });
}
