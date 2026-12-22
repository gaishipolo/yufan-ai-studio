import { api } from '@/shared/api/http';
import type {
  YytAccountPage,
  YytInvestmentOverview,
  YytPlatform,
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
};
