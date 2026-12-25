import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  usageApi,
  type UsageCostParams,
  type UsageOverviewParams,
  type UsageRecordsParams,
  type UsageTemplatesParams,
} from './usage.api';

export const usageKeys = {
  all: ['usage'] as const,
  overview: (params: UsageOverviewParams) => [...usageKeys.all, 'overview', params] as const,
  cost: (params: UsageCostParams) => [...usageKeys.all, 'cost', params] as const,
  records: (params: UsageRecordsParams) => [...usageKeys.all, 'records', params] as const,
  templates: (params: UsageTemplatesParams) => [...usageKeys.all, 'templates', params] as const,
};

/**
 * 用量总览。
 *
 * `params` 必须是稳定引用（useMemo 出来的），否则每次渲染都是新 key，
 * react-query 会当成「换了参数」重新拉一次。
 *
 * `enabled`：页面把它放在页签里，没点到的页签不请求 —— 两个接口都发一遍
 * 是白花的带宽（明细一次 20 条）。
 */
export function useUsageOverview(params: UsageOverviewParams, enabled = true) {
  return useQuery({
    queryKey: usageKeys.overview(params),
    queryFn: () => usageApi.overview(params),
    staleTime: 60_000,
    enabled,
    /* 换区间时沿用上一次的 data：区间一变 queryKey 就变，新 query 没有缓存，
       isLoading 会变 true —— 整页塌成骨架再撑回来，就是「改一下日期抖一下」。
       任务中心用的是同一套做法（`task.queries.ts` 的 keepPreviousData）。 */
    placeholderData: keepPreviousData,
  });
}

/**
 * 封装页签：区间内首次公开发布的封装，按作者汇总 + 每张模板的区间使用数据。
 *
 * 和花费一样按页签懒加载；换区间时旧数据留在屏上（`keepPreviousData`）。
 * 使用数据的口径是「模板被所有人使用的总量」，与 scope（作者范围）无关。
 */
export function useUsageTemplates(params: UsageTemplatesParams, enabled = true) {
  return useQuery({
    queryKey: usageKeys.templates(params),
    queryFn: () => usageApi.templates(params),
    staleTime: 60_000,
    enabled,
    placeholderData: keepPreviousData,
  });
}

/** 用量明细。 */
export function useUsageRecords(params: UsageRecordsParams, enabled = true) {
  return useQuery({
    queryKey: usageKeys.records(params),
    queryFn: () => usageApi.records(params),
    staleTime: 60_000,
    enabled,
    /* 同 overview：换区间时旧表格留在屏上，别塌成骨架。 */
    placeholderData: keepPreviousData,
  });
}

/**
 * 用量花费：汇总 + 趋势 + 按人 + 按模板。
 *
 * 和明细一样放在页签里按需请求 —— 计费聚合比业务表贵，只看用量的人不该白等。
 */
export function useUsageCost(params: UsageCostParams, enabled = true) {
  return useQuery({
    queryKey: usageKeys.cost(params),
    queryFn: () => usageApi.cost(params),
    staleTime: 60_000,
    enabled,
    /* 同 overview：换区间时旧花费留在屏上。 */
    placeholderData: keepPreviousData,
  });
}
