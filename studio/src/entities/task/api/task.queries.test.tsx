import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClientProvider, type QueryObserverOptions } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { taskApi } from './task.api';
import {
  useTaskDetail,
  useTaskFeed,
  useTaskList,
  useTaskOutputUrl,
  useTaskTagOptions,
} from './task.queries';
import type { VideoTask } from '../model/types';
import type { TaskFeedResult } from '../model/feed.types';
import type { TaskTagOptionsOut } from '@/shared/api/schema';

vi.mock('./task.api', () => ({
  taskApi: { detail: vi.fn(), feed: vi.fn(), list: vi.fn(), tagOptions: vi.fn() },
}));
/* 生产代码是 `useSessionStore(state => state.subject.id)` —— 带选择器的 zustand 钩子。
   原来的 mock 是 `useSessionStore: () => 'owner'`：忽略选择器、直接返回字符串。
   用例照样绿（调用方只把结果当 queryKey 的一部分），但它与生产签名不同形，
   哪天生产改成 `useSessionStore(state => state.subject.permissions)`，
   这个 mock 不会跟着响——它返回的还是那个字符串。
   改成「真的按选择器取」，形状就与生产一致了。 */
vi.mock('@/shared/access/session', () => ({
  useSessionStore: (selector: (state: { subject: { id: string } }) => unknown) =>
    selector({ subject: { id: 'owner' } }),
}));

const parent = {
  id: 'parent', status: 'completed',
  subtitleErase: { id: 'child', status: 'running', progress: 42 },
} as VideoTask;

describe('成片地址查询', () => {
  /* client 只建一次：wrapper 每次渲染都新建 client 的话，
     react-query 会当成换了实例，一直重查。 */
  const client = createTestQueryClient({ queries: { gcTime: 0 } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );

  it('按 id 精确取 feed 里那条的成片地址', async () => {
    vi.mocked(taskApi.feed).mockResolvedValue({
      items: [
        { id: 'parent-x', outputUrl: '/other.mp4' },
        { id: 'parent', outputUrl: '/parent.mp4' },
      ],
    } as never);
    const { result } = renderHook(() => useTaskOutputUrl('parent'), { wrapper });

    await waitFor(() => expect(result.current.data).toBe('/parent.mp4'));
    expect(vi.mocked(taskApi.feed).mock.calls[0][0]).toMatchObject({ keyword: 'parent' });
  });

  it('没有 id 时不发请求', () => {
    const { result } = renderHook(() => useTaskOutputUrl(null), { wrapper });

    expect(result.current.fetchStatus).toBe('idle');
    expect(taskApi.feed).not.toHaveBeenCalled();
  });
});

describe('去字幕进度轮询', () => {
  it.each(['detail', 'list', 'feed'] as const)('%s 在父任务完成后继续跟踪派生任务', async (kind) => {
    let finish = false;
    const current = () => ({
      ...parent,
      subtitleErase: { ...parent.subtitleErase!, status: finish ? 'completed' : 'running' },
    });
    vi.mocked(taskApi.detail).mockImplementation(async () => current() as VideoTask);
    vi.mocked(taskApi.list).mockImplementation(async () => ({ items: [current()] }) as never);
    vi.mocked(taskApi.feed).mockImplementation(async () => ({
      items: [{ video: current() }], stats: { running: 0 },
    }) as TaskFeedResult);
    const client = createTestQueryClient({ queries: { gcTime: 0 } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result, unmount } = renderHook(() => {
      const detail = useTaskDetail(kind === 'detail' ? 'parent' : null);
      const list = useTaskList({});
      const feed = useTaskFeed({});
      return { detail, list, feed }[kind];
    }, { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const query = client.getQueryCache().getAll().find(q => q.state.data && (
      kind === 'detail' ? q.queryKey.includes('detail') : q.queryKey.includes(kind)
    ))!;
    const interval = (query.options as QueryObserverOptions).refetchInterval;
    expect(typeof interval).toBe('function');
    expect((interval as (q: typeof query) => number | false)(query)).toBeGreaterThan(0);
    finish = true;
    await act(async () => { await client.refetchQueries(); });
    expect((interval as (q: typeof query) => number | false)(query)).toBe(false);
    unmount();
    client.clear();
  });
});

describe('切筛选条件时数据不塌陷', () => {
  /* 「切页签时页面抖一下」的回归守卫（2026-12-05 实测修复）。
     页签上的计数来自 stats；queryKey 一变就重新拉取，拉取期间 data 是 undefined，
     计数数字整个消失 → 页签宽度塌下去 → 整行横着挪一遍，再弹回来。
     keepPreviousData 让新一批数据到达前仍沿用上一批，计数不消失。 */
  it('换筛选条件后仍沿用上一批 stats，页签计数不消失', async () => {
    let resolveSecond: ((value: TaskFeedResult) => void) | undefined;
    vi.mocked(taskApi.feed)
      .mockResolvedValueOnce({ items: [], total: 12, stats: { all: 12, running: 2 } } as never)
      .mockImplementationOnce(() => new Promise<TaskFeedResult>(resolve => { resolveSecond = resolve; }));
    const client = createTestQueryClient({ queries: { gcTime: 0 } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result, rerender } = renderHook(
      ({ status }: { status: string }) => useTaskFeed({ status } as never),
      { wrapper, initialProps: { status: 'all' } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ status: 'running' });
    /* 新一批还在飞：data 不能是 undefined，否则页签计数会塌 */
    expect(result.current.isFetching).toBe(true);
    expect(result.current.data?.stats?.all).toBe(12);
    expect(result.current.isPlaceholderData).toBe(true);

    resolveSecond?.({ items: [], total: 2, stats: { all: 2, running: 2 } } as never);
    await waitFor(() => expect(result.current.data?.stats?.all).toBe(2));
    client.clear();
  });
});

describe('标签筛选选项查询', () => {
  it('只按 scope 请求；缓存键带账号与范围，切回同一组合不重拉', async () => {
    vi.mocked(taskApi.tagOptions).mockResolvedValue({
      dimensions: [{ id: 'dim_product', name: '产品', values: [{ id: 'v6030', name: '6030' }] }],
    });
    const client = createTestQueryClient({ queries: { gcTime: 0 } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useTaskTagOptions('all'), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(taskApi.tagOptions).toHaveBeenCalledWith({ scope: 'all' });
    const key = client.getQueryCache().getAll().map(query => query.queryKey)[0];
    expect(key).toEqual(['tasks', 'tag-options', 'owner', 'all']);
    // 标签选项不受关键词/状态/来源影响：参数里只有 scope
    expect(Object.keys(vi.mocked(taskApi.tagOptions).mock.calls[0][0])).toEqual(['scope']);
  });
});

describe('标签筛选选项 · 切换范围', () => {
  it('切 scope 时沿用上一批选项，标签选中态不掉', async () => {
    let resolveSecond: ((value: TaskTagOptionsOut) => void) | undefined;
    vi.mocked(taskApi.tagOptions)
      .mockResolvedValueOnce({
        dimensions: [{ id: 'dim_product', name: '产品', values: [{ id: 'v6030', name: '6030' }] }],
      })
      .mockImplementationOnce(
        () => new Promise((resolve) => { resolveSecond = resolve; }),
      );
    const client = createTestQueryClient({ queries: { gcTime: 0 } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result, rerender } = renderHook(
      ({ scope }: { scope: string }) => useTaskTagOptions(scope),
      { wrapper, initialProps: { scope: 'mine' } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ scope: 'all' });
    // 新 scope 的选项还在飞：旧选项继续可用，不能先清空（否则触发器宽度/选中态抖两段）
    expect(result.current.isPlaceholderData).toBe(true);
    expect(result.current.isFetching).toBe(true);
    expect(result.current.data?.dimensions?.[0]?.values?.[0]?.name).toBe('6030');

    resolveSecond?.({ dimensions: [] });
    await waitFor(() => expect(result.current.isPlaceholderData).toBe(false));
  });
});
