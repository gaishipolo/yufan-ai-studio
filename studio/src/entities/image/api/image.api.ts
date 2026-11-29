import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/api/http';
import { CACHE_PREFIX } from '@/shared/api/query-keys';
import type { ImageRetryOut } from '@/shared/api/schema';
import type { PageParams, Paginated } from '@/shared/api/types';
import type { GenerateImagePayload, ImageJob } from '../model/types';
import { imagePollInterval } from '../model/status';

export const imageKeys = {
  all: CACHE_PREFIX.images,
  list: (page: number, job?: string) =>
    [...imageKeys.all, 'list', page, job ?? ''] as const,
};

export const imageApi = {
  /** `GET /images` 已分页（后端默认 24 条/页）：不传 page 只有第一页，total 却是全量 */
  list: (params: PageParams & { job?: string } = {}) =>
    api.get<Paginated<ImageJob>>('/images', { ...params }),
  generate: (payload: GenerateImagePayload) => api.post<ImageJob>('/generations/image', payload),
  /** 重试失败的生图。带 externalId 的记录可能已扣费，后端会要求先确认 */
  retry: (id: string, confirmCharged = false) =>
    api.post<ImageRetryOut>(`/images/${id}/retry`, undefined, {
      params: confirmCharged ? { confirmCharged: true } : undefined,
    }),
};

export function useImages(page = 1, pageSize?: number, job?: string) {
  return useQuery({
    // 页码进 key：翻页是不同的一屏数据，共用缓存会先闪上一页
    queryKey: imageKeys.list(page, job),
    queryFn: () => imageApi.list({ page, pageSize, ...(job ? { job } : {}) }),
    // POST 只返回 201 queued，成图 3–12 秒后才回填 outputUrl；
    // invalidateQueries 的「立刻重拉一次」看不到结果，必须条件轮询
    refetchInterval: (query) => imagePollInterval(query.state.data),
  });
}

export function useGenerateImage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: GenerateImagePayload) => imageApi.generate(payload),
    onSuccess: () => {
      // 两边都失效：同一条记录会同时出现在生图历史与任务中心（2026-11-15 审查 3.2）
      void qc.invalidateQueries({ queryKey: imageKeys.all });
      void qc.invalidateQueries({ queryKey: CACHE_PREFIX.tasks });
    },
  });
}
