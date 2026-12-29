import { api } from '@/shared/api/http';
import type {
  YytAccountPage,
  YytAnalyticsDetail,
  YytAnalyticsFacets,
  YytAnalyticsPivot,
  YytAnalyticsVideoTrend,
  YytInvestmentOverview,
  YytMaterialsPage,
  YytOrgOptions,
  YytPlatform,
  YytSyncStatus,
  YytSyncTriggerResult,
  YytTagGroup,
  YytTaskReport,
  YytTaskStates,
} from '../model/types';

/* 柚柚兔只读数据接口：全部是 GET，经后端模块调用本机 yyt-cli。 */

export interface YytAccountsParams {
  platform: string;
  keyword?: string;
  page?: number;
  pageSize?: number;
}

export interface YytInvestmentParams {
  startDate: string;
  endDate: string;
  platform: string;
  advertiserId?: string;
  advertiserName?: string;
  refresh?: boolean;
}

export interface YytTaskReportParams {
  reqType: number;
  type: number;
  dateType: number;
  startDate: string;
  endDate: string;
}

export interface YytTaskStatesParams extends YytTaskReportParams {
  dimensionId: string;
}

export interface YytMaterialsParams {
  authorType: number;
  authorId: string;
  startDate: string;
  endDate: string;
  sort?: string;
  /** 公共标签 ID，多个用英文逗号分隔，任一命中 */
  publicTag?: string;
  page?: number;
  pageSize?: number;
  refresh?: boolean;
}

export interface YytAnalyticsFilterParams {
  teamId?: string;
  groupId?: string;
  authorId?: string;
  cate1?: string;
  cate2?: string;
  cate3?: string;
  status?: string;
  tagId?: string;
  q?: string;
}

export interface YytAnalyticsPivotParams extends YytAnalyticsFilterParams {
  startDate: string;
  endDate: string;
  rowDim: string;
  colDim?: string;
  metrics?: string;
  sortMetric?: string;
  sortOrder?: 'asc' | 'desc';
}

export interface YytAnalyticsDetailParams extends YytAnalyticsFilterParams {
  startDate: string;
  endDate: string;
  rowDim?: string;
  rowValue?: string;
  colDim?: string;
  colValue?: string;
  page?: number;
  pageSize?: number;
  sortMetric?: string;
  sortOrder?: 'asc' | 'desc';
}

/** 去掉空字符串，避免把未选筛选条件当空参数发给后端。 */
function compactParams(params: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    out[key] = value;
  }
  return out;
}

export const yytApi = {
  platforms: () => api.get<YytPlatform[]>('/yyt/platforms'),
  accounts: (params: YytAccountsParams) =>
    api.get<YytAccountPage>('/yyt/accounts', {
      platform: params.platform,
      keyword: params.keyword ?? '',
      page: params.page ?? 1,
      pageSize: params.pageSize ?? 20,
    }),
  investment: (params: YytInvestmentParams) =>
    api.get<YytInvestmentOverview>('/yyt/reports/investment', {
      startDate: params.startDate,
      endDate: params.endDate,
      platform: params.platform,
      advertiserId: params.advertiserId,
      advertiserName: params.advertiserName,
      refresh: params.refresh ?? false,
    }),
  taskReport: (params: YytTaskReportParams) =>
    api.get<YytTaskReport>('/yyt/tasks/report', {
      reqType: params.reqType,
      type: params.type,
      dateType: params.dateType,
      startDate: params.startDate,
      endDate: params.endDate,
    }),
  taskStates: (params: YytTaskStatesParams) =>
    api.get<YytTaskStates>('/yyt/tasks/states', {
      reqType: params.reqType,
      type: params.type,
      dateType: params.dateType,
      startDate: params.startDate,
      endDate: params.endDate,
      dimensionId: params.dimensionId,
    }),
  orgOptions: () => api.get<YytOrgOptions>('/yyt/org/options'),
  tags: () => api.get<YytTagGroup[]>('/yyt/tags'),
  /** 素材视频字节（带登录态；<video src> 发不出 Authorization 头，所以取回 blob 再播）。 */
  materialVideo: (path: string) =>
    api.get<Blob>('/yyt/materials/video', { path }, { responseType: 'blob', timeout: 120_000 }),
  /** 成片视频：首次拉取后后端缓存到对象存储，后续直接读缓存。 */
  analyticsVideo: (videoId: string) =>
    api.get<Blob>(
      `/yyt/analytics/videos/${encodeURIComponent(videoId)}/video`,
      undefined,
      { responseType: 'blob', timeout: 300_000 },
    ),
  analyticsCover: (videoId: string) =>
    api.get<Blob>(
      `/yyt/analytics/videos/${encodeURIComponent(videoId)}/cover`,
      undefined,
      { responseType: 'blob', timeout: 60_000 },
    ),
  /** 单个成片逐日趋势（时间序列指标），供素材详情抽屉趋势图。 */
  analyticsVideoTrend: (videoId: string, params: { startDate: string; endDate: string }) =>
    api.get<YytAnalyticsVideoTrend>(
      `/yyt/analytics/videos/${encodeURIComponent(videoId)}/trend`,
      params,
    ),
  materials: (params: YytMaterialsParams) =>
    api.get<YytMaterialsPage>('/yyt/materials', {
      authorType: params.authorType,
      authorId: params.authorId,
      startDate: params.startDate,
      endDate: params.endDate,
      sort: params.sort ?? 'stat_cost',
      publicTag: params.publicTag,
      page: params.page ?? 1,
      pageSize: params.pageSize ?? 20,
      refresh: params.refresh ?? false,
    }),
  analyticsFacets: () => api.get<YytAnalyticsFacets>('/yyt/analytics/facets'),
  analyticsPivot: (params: YytAnalyticsPivotParams) =>
    api.get<YytAnalyticsPivot>(
      '/yyt/analytics/pivot',
      compactParams({ ...params, sortOrder: params.sortOrder ?? 'desc' }),
    ),
  analyticsDetail: (params: YytAnalyticsDetailParams) =>
    api.get<YytAnalyticsDetail>(
      '/yyt/analytics/detail',
      compactParams({ ...params, sortOrder: params.sortOrder ?? 'desc' }),
    ),
  analyticsSyncStatus: () => api.get<YytSyncStatus>('/yyt/analytics/sync-status'),
  analyticsSync: (body: { startDate: string; endDate: string }) =>
    api.post<YytSyncTriggerResult>('/yyt/analytics/sync', body),
};
