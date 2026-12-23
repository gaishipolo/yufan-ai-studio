import { keepPreviousData, useQuery } from '@tanstack/react-query';
import {
  yytApi,
  type YytAccountsParams,
  type YytInvestmentParams,
  type YytMaterialsParams,
  type YytTaskReportParams,
  type YytTaskStatesParams,
} from './yyt.api';

export const yytKeys = {
  platforms: ['yyt', 'platforms'] as const,
  accounts: (platform: string, keyword: string) => ['yyt', 'accounts', platform, keyword] as const,
  investment: (params: YytInvestmentParams) => ['yyt', 'investment', params] as const,
  taskReport: (params: YytTaskReportParams) => ['yyt', 'task-report', params] as const,
  taskStates: (params: YytTaskStatesParams) => ['yyt', 'task-states', params] as const,
  orgOptions: ['yyt', 'org-options'] as const,
  tags: ['yyt', 'tags'] as const,
  materials: (params: YytMaterialsParams) => ['yyt', 'materials', params] as const,
};

export function useYytPlatforms() {
  return useQuery({
    queryKey: yytKeys.platforms,
    queryFn: () => yytApi.platforms(),
    staleTime: 60_000,
  });
}

export function useYytAccounts(params: YytAccountsParams, enabled = true) {
  const keyword = params.keyword ?? '';
  const query: YytAccountsParams = { ...params, keyword };
  return useQuery({
    queryKey: yytKeys.accounts(params.platform, keyword),
    queryFn: () => yytApi.accounts(query),
    enabled: enabled && !!params.platform,
    staleTime: 60_000,
  });
}

export function useYytInvestment(params: YytInvestmentParams, enabled = true) {
  return useQuery({
    queryKey: yytKeys.investment(params),
    queryFn: () => yytApi.investment(params),
    enabled: enabled && !!params.startDate && !!params.endDate,
    staleTime: 60_000,
    /* 切日期 / 账户时保留上一份数据并标「更新中」，不要整块变回骨架屏。 */
    placeholderData: keepPreviousData,
  });
}

export function useYytTaskReport(params: YytTaskReportParams, enabled = true) {
  return useQuery({
    queryKey: yytKeys.taskReport(params),
    queryFn: () => yytApi.taskReport(params),
    enabled: enabled && !!params.startDate && !!params.endDate,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });
}

export function useYytTaskStates(params: YytTaskStatesParams, enabled = true) {
  return useQuery({
    queryKey: yytKeys.taskStates(params),
    queryFn: () => yytApi.taskStates(params),
    enabled: enabled && !!params.dimensionId && !!params.startDate && !!params.endDate,
    staleTime: 60_000,
  });
}

export function useYytOrgOptions(enabled = true) {
  return useQuery({
    queryKey: yytKeys.orgOptions,
    queryFn: () => yytApi.orgOptions(),
    enabled,
    staleTime: 300_000,
  });
}

export function useYytTags(enabled = true) {
  return useQuery({
    queryKey: yytKeys.tags,
    queryFn: () => yytApi.tags(),
    enabled,
    staleTime: 300_000,
  });
}

export function useYytMaterials(params: YytMaterialsParams, enabled = true) {
  return useQuery({
    queryKey: yytKeys.materials(params),
    queryFn: () => yytApi.materials(params),
    enabled: enabled && !!params.authorId && !!params.startDate && !!params.endDate,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });
}
