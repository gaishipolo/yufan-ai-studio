import { api } from '@/shared/api/http';
import type {
  Page,
  UsageCostOut,
  UsageGranularity,
  UsageOverviewOut,
  UsageRecordOut,
  UsageScope,
} from '../model/types';

export interface UsageOverviewParams {
  /** `YYYY-MM-DD`，含首尾 */
  start?: string;
  /** `YYYY-MM-DD`，含首尾 */
  end?: string;
  /** 时间桶粒度 */
  granularity?: UsageGranularity;
  /** 数据范围：mine / all */
  scope?: UsageScope;
}

export interface UsageRecordsParams extends UsageOverviewParams {
  page?: number;
  pageSize?: number;
}

/** 花费与总览同一个区间口径（起止 + 粒度 + 范围），只是不分页。 */
export type UsageCostParams = UsageOverviewParams;

/**
 * 用量看板 API。
 *
 * 三个接口：总览（汇总 + 趋势 + 构成）、花费（汇总 + 趋势 + 按人 + 按模板）和明细。
 * 后端把总览的几个数合成一个 `/usage/overview` 就是为了少跑一遍聚合、少发一次
 * 请求；花费单独一个是因为数据源不同（计费事件表），只有「花费」页签需要。
 */
export const usageApi = {
  overview: (params: UsageOverviewParams) =>
    api.get<UsageOverviewOut>('/usage/overview', { ...params }),
  cost: (params: UsageCostParams) => api.get<UsageCostOut>('/usage/cost', { ...params }),
  records: (params: UsageRecordsParams) =>
    api.get<Page<UsageRecordOut>>('/usage/records', { ...params }),
};
