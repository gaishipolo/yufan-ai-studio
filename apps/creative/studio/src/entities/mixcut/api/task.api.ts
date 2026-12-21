import { api } from '@/shared/api/http';
import type {
  MixcutOrderSummaryOut,
  MixcutRenderErrorOut,
  MixcutTaskCenterPageOut,
} from '@/shared/api/schema';
import { mixcutApi } from './mixcut.api';

/**
 * 任务中心/审片队列的取数入口（HTTP 层）。
 *
 * 新端点（summary）在这里直接声明；详情/审片/重试/成片仍复用 `mixcutApi` 的
 * 既有实现（不复制 URL 与解析）。页面只从 `task.ts` 引入，不直接碰
 * `mixcut.api`。
 */
export type MixcutOrderSummarySort = 'createdAt_desc' | 'createdAt_asc';

export interface MixcutOrderSummaryParams {
  /** 旧列表筛选（与 phase 互斥；页面不会同时下发） */
  status?: string;
  /** 派生阶段（后端 allowlist） */
  phase?: string;
  mine?: boolean;
  page?: number;
  pageSize?: number;
  sort?: MixcutOrderSummarySort;
}

export const taskApi = {
  orderSummaries: (params: MixcutOrderSummaryParams = {}) =>
    api.get<MixcutTaskCenterPageOut>('/mixcut/orders/summary', {
      ...params,
      // 空串不是合法筛选值：不传比传空更清楚（后端两者等价）。
      status: params.status || undefined,
      phase: params.phase || undefined,
    }),
  reviewSummaries: () =>
    api.get<MixcutOrderSummaryOut[]>('/mixcut/review/orders/summary'),
  /** 渲染失败的受控错误详情（stderr 已脱敏、≤4KB）。 */
  getRenderError: (renderId: string) =>
    api.get<MixcutRenderErrorOut>(`/mixcut/renders/${renderId}/error`),

  /* 兼容复用：这些接口的 URL/类型已在 mixcut.api 维护，不在这里重写一遍。 */
  getOrder: mixcutApi.getOrder,
  receiveOrderReview: mixcutApi.receiveOrderReview,
  reviewCut: mixcutApi.reviewCut,
  approveAll: mixcutApi.approveAll,
  retryCut: mixcutApi.retryCut,
  renderVideo: mixcutApi.video,
};
