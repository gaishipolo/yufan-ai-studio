import { api } from '@/shared/api/http';
import type {
  YytAccountPage,
  YytInvestmentOverview,
  YytMaterialsPage,
  YytOrgOptions,
  YytPlatform,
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
};
