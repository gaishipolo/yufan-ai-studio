import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { taskApi } from './task.api';
import { CACHE_PREFIX } from '@/shared/api/query-keys';
import { useSessionStore } from '@/shared/access/session';
import type { TaskFeedParams, TaskFeedResult } from '../model/feed.types';
import {
  isTaskInFlight,
  type CreateTaskPayload,
  type TaskListParams,
  type VideoTask,
} from '../model/types';

/** 查询键工厂：所有任务相关缓存都从这里派生，避免失效范围写错 */
export const taskKeys = {
  all: CACHE_PREFIX.tasks,
  feeds: () => [...taskKeys.all, 'feed'] as const,
  feed: (owner: string, params: TaskFeedParams) => [...taskKeys.feeds(), owner, params] as const,
  lists: () => [...taskKeys.all, 'list'] as const,
  list: (params: TaskListParams) => [...taskKeys.lists(), params] as const,
  detail: (id: string) => [...taskKeys.all, 'detail', id] as const,
  outputUrl: (id: string) => [...taskKeys.all, 'output-url', id] as const,
  tagOptions: (owner: string, scope: string) =>
    [...taskKeys.all, 'tag-options', owner, scope] as const,
};

const POLL_INTERVAL = 2_500;
const FEED_POLL_INTERVAL = 5_000;

const needsPolling = (task: VideoTask) => isTaskInFlight(task) ||
  task.subtitleErase?.status === 'queued' || task.subtitleErase?.status === 'running';

/** 后台标签页不轮询：React Query 只按窗口焦点暂停，隐藏标签页还要自己挡一层。 */
function pageHidden() {
  return typeof document !== 'undefined' && document.visibilityState === 'hidden';
}

/**
 * 统一任务聚合。默认只读一页，不轮询：
 * 角标这类常驻组件用 `statsOnly`，且没有进行中任务时停止轮询，
 * 避免「每个页面每 5 秒扫一遍归档」（REVIEW_CHECKLIST 反模式 #7 / FE-08）。
 */
export function useTaskFeed(params: TaskFeedParams) {
  const owner = useSessionStore(state => state.subject.id);
  return useQuery({
    queryKey: taskKeys.feed(owner, params),
    queryFn: () => taskApi.feed(params),
    /* 切筛选条件时**沿用上一次的 data**，别让整页塌成骨架再撑回来：
       1. 页签上的计数（全部 / 进行中 / 已完成…）来自 stats。stats 是全量统计、
          不随筛选变，但 queryKey 变了就会重新拉取 —— 拉取期间 data 是 undefined，
          计数数字整个消失，页签宽度塌下去、整行横着挪一遍，再弹回来。
          这就是「切页签时页面抖一下」的真凶。
       2. 列表本身也会闪：骨架屏 → 内容，高度变了，滚动位置跟着被钳一次。
       keepPreviousData 两个一起解决（同文件的 useTaskList 也是这么做的）。 */
    placeholderData: keepPreviousData,
    refetchInterval: query => {
      if (pageHidden()) return false;
      const data = query.state.data as TaskFeedResult | undefined;
      return (data?.stats.running ?? 0) > 0 || data?.items.some(item =>
        item.video && needsPolling(item.video),
      ) ? FEED_POLL_INTERVAL : false;
    },
  });
}

/** 标签筛选选项：只依赖 scope，不受状态/来源/关键词影响。 */
export function useTaskTagOptions(scope: string) {
  const owner = useSessionStore(state => state.subject.id);
  return useQuery({
    queryKey: taskKeys.tagOptions(owner, scope),
    queryFn: () => taskApi.tagOptions({ scope }),
    /* 切换 scope 时沿用上一批选项：否则标签选中态会「先掉再回来」，
       筛选条宽度跟着抖两段。旧 scope 的选项只是过渡，真实数据到达后
       由任务中心把已失效的 tag 从 URL 清掉。 */
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
}

/** 任务列表：存在未结束任务时自动轮询，全部完成即停止 */
export function useTaskList(params: TaskListParams) {
  return useQuery({
    queryKey: taskKeys.list(params),
    queryFn: () => taskApi.list(params),
    staleTime: 1_000,
    placeholderData: keepPreviousData,
    refetchInterval: (query) => {
      const data = query.state.data as { items: VideoTask[] } | undefined;
      return data?.items.some(needsPolling) ? POLL_INTERVAL : false;
    },
  });
}

/**
 * 单条任务的成片地址。
 *
 * 详情接口**刻意不返回**它（成片只走 feed 的 `TaskFeedItem.outputUrl`），
 * 所以预览想播片就得从 feed 拿一次。这里按 id 定位：feed 的 keyword 是
 * 模糊匹配（标题 / 模型 / id 都参与），取几条再在客户端按 id 对上，
 * 免得匹配到同名的别条任务。
 *
 * 只在预览打开时查（`enabled`），平时不多打一次接口；
 * 地址是现签的，短时间不必反复要。
 */
export function useTaskOutputUrl(id: string | null) {
  return useQuery({
    queryKey: taskKeys.outputUrl(id ?? ''),
    queryFn: async () => {
      const result = await taskApi.feed({
        keyword: id ?? '',
        scope: 'mine',
        source: 'video',
        page: 1,
        pageSize: 5,
      });
      return result.items.find(item => item.id === id)?.outputUrl ?? null;
    },
    enabled: Boolean(id),
    staleTime: 30_000,
  });
}

/** 任务详情：与列表保持一致的条件轮询，否则弹窗里的进度会冻结 */
export function useTaskDetail(id: string | null) {
  return useQuery({
    queryKey: taskKeys.detail(id ?? ''),
    queryFn: () => taskApi.detail(id as string),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const data = query.state.data as VideoTask | undefined;
      return data && needsPolling(data) ? POLL_INTERVAL : false;
    },
  });
}

/** 新建任务：成功后让列表失效，自动回到第一页最新的位置 */
export function useCreateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateTaskPayload) => taskApi.create(payload),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useRetryTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: string | { id: string; confirmCharged?: boolean }) =>
      typeof input === 'string' ? taskApi.retry(input) : taskApi.retry(input.id, input.confirmCharged),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

/**
 * 派生一条去字幕版。
 *
 * 后端幂等（同一父任务只有一条），所以这里不需要额外防抖：
 * 重复点击最多拿到同一条任务，不会多下一条上游任务。
 */
export function useDesubtitle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => taskApi.desubtitle(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useToggleFavorite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => taskApi.toggleFavorite(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useCancelTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => taskApi.cancel(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

/** 改标题 / 显式置收藏：批量收藏不能用 toggleFavorite（会把已收藏的取消掉） */
export function useUpdateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...patch }: { id: string; title?: string; favorited?: boolean }) =>
      taskApi.update(id, patch),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useDeleteTasks() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: string[]) => taskApi.remove(ids),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

/** 删除生图记录（`DELETE /images`）。 */
export function useDeleteImages() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: string[]) => taskApi.removeImages(ids),
    onSuccess: () => {
      // 两套缓存各有一份投影：任务中心删掉后，生图历史页必须跟着消失，
      // 否则那一页还列着它、点重试直接 404（2026-11-15 审查 3.2）。
      void qc.invalidateQueries({ queryKey: taskKeys.all });
      void qc.invalidateQueries({ queryKey: CACHE_PREFIX.images });
    },
  });
}
