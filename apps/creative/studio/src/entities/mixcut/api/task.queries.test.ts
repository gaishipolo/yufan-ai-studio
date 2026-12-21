import { createElement, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { adaptivePollDelay, resetPollBackoff } from './mixcut.queries';
import { mixcutApi } from './mixcut.api';
import { taskApi } from './task.api';
import {
  taskKeys,
  useMixcutOrder,
  useMixcutOrderSummaries,
  useMixcutReviewDetail,
  useMixcutReviewSummaries,
  useRenderError,
} from './task.queries';

function wrapper(client: QueryClient) {
  return ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
}

describe('自适应轮询间隔', () => {
  it('基础 2.5s，失败翻倍，30s 封顶', () => {
    expect([0, 1, 2, 3, 4, 7].map(adaptivePollDelay)).toEqual([
      2_500, 5_000, 10_000, 20_000, 30_000, 30_000,
    ]);
  });
});

describe('summary 查询键', () => {
  it('挂在 mixcut 前缀下，提交/审片/取消可按前缀失效', () => {
    expect(taskKeys.orderSummaries({ page: 1 })[0]).toBe('mixcut');
    expect(taskKeys.orderSummaries({ page: 1 })[1]).toBe('order-summaries');
    expect(taskKeys.reviewSummaries()).toEqual(['mixcut', 'review-summaries']);
  });
});

describe('任务摘要轮询', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    resetPollBackoff();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('有 queued/rendering 时 2.5s 轮询一次，全部终态后停止', async () => {
    const spy = vi.spyOn(taskApi, 'orderSummaries').mockResolvedValue({
      items: [{ phase: 'queued' } as never],
      total: 1,
      page: 1,
      pageSize: 12,
      phaseCounts: { queued: 1 },
    });
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const { result } = renderHook(() => useMixcutOrderSummaries({ page: 1 }), {
      wrapper: wrapper(client),
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(1);
    expect(result.current.data?.total).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(2);

    // 数据变成终态：下一次间隔到期后不再请求
    spy.mockResolvedValue({
      items: [{ phase: 'completed' } as never],
      total: 1,
      page: 1,
      pageSize: 12,
      phaseCounts: { completed: 1 },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(3);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(spy).toHaveBeenCalledTimes(3);
  });

  it('失败退避：第 N 次失败后间隔 2.5s×2^N（封顶 30s），成功后重置回 2.5s', async () => {
    const spy = vi
      .spyOn(taskApi, 'orderSummaries')
      .mockRejectedValueOnce(new Error('服务暂时不可用'))
      .mockRejectedValueOnce(new Error('服务暂时不可用'))
      .mockResolvedValue({
        items: [{ phase: 'queued' } as never],
        total: 1,
        page: 1,
        pageSize: 12,
        phaseCounts: { queued: 1 },
      });
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    renderHook(() => useMixcutOrderSummaries({ page: 1 }), {
      wrapper: wrapper(client),
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(1); // 失败 1 次 → 下一次 5s

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(1); // 2.5s 还没到 5s

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(2); // 失败 2 次 → 下一次 10s

    await act(async () => {
      await vi.advanceTimersByTimeAsync(9_000);
    });
    expect(spy).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(spy).toHaveBeenCalledTimes(3); // 这次成功，失败次数重置

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(4); // 回到 2.5s
  });
});

describe('审片队列 summary', () => {
  it('请求审片 summary 并返回轻量数组', async () => {
    const spy = vi.spyOn(taskApi, 'reviewSummaries').mockResolvedValue([
      { id: 'o1', phase: 'pending_review' } as never,
    ]);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const { result } = renderHook(() => useMixcutReviewSummaries(), {
      wrapper: wrapper(client),
    });

    await waitFor(() => expect(result.current.data).toHaveLength(1));
    expect(spy).toHaveBeenCalledTimes(1);
    expect(result.current.data?.[0]?.id).toBe('o1');
  });
});


describe('任务详情/审片详情轮询', () => {
  function order(status: string) {
    return {
      id: 'o1',
      title: '工单',
      ownerId: 'u1',
      reviewerId: 'u1',
      frameworkId: '',
      productId: 'p1',
      status,
      cutCount: 1,
      config: { schemaVersion: 2, segments: [] },
      cuts: [],
      createdAt: '2026-12-09T00:00:00Z',
    } as never;
  }

  function reviewCut(status: string) {
    return {
      order: {
        id: 'o1',
        title: '工单',
        ownerId: 'u1',
        reviewerId: 'u1',
        frameworkId: '',
        productId: 'p1',
        status: 'rendering',
        cutCount: 1,
        config: { schemaVersion: 2, segments: [] },
        cuts: [{ id: 'c1', index: 0, status, picks: [], render: null }],
        createdAt: '2026-12-09T00:00:00Z',
      },
      reviews: [],
      approvedCount: 0,
      rejectedCount: 0,
      pendingCount: 0,
    };
  }

  beforeEach(() => {
    vi.useFakeTimers();
    resetPollBackoff();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('任务详情：rendering 2.5s 轮询，完成后停止', async () => {
    const spy = vi.spyOn(mixcutApi, 'getOrder').mockResolvedValue(order('rendering'));
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    renderHook(() => useMixcutOrder('o1'), { wrapper: wrapper(client) });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(2);

    spy.mockResolvedValue(order('completed'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(3);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(spy).toHaveBeenCalledTimes(3);
  });

  it('审片队列 summary：渲染中 2.5s 轮询，全部待审后停止', async () => {
    const spy = vi
      .spyOn(taskApi, 'reviewSummaries')
      .mockResolvedValue([{ id: 'o1', phase: 'rendering' } as never]);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    renderHook(() => useMixcutReviewSummaries(), { wrapper: wrapper(client) });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(2);

    spy.mockResolvedValue([{ id: 'o1', phase: 'pending_review' } as never]);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(3);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(spy).toHaveBeenCalledTimes(3);
  });

  it('审片详情：cut 排队/渲染时轮询，进入待审后停止', async () => {
    const spy = vi
      .spyOn(mixcutApi, 'receiveOrderReview')
      .mockResolvedValue(reviewCut('queued') as never);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    renderHook(() => useMixcutReviewDetail('o1'), { wrapper: wrapper(client) });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(2);

    spy.mockResolvedValue(reviewCut('pending_review') as never);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_500);
    });
    expect(spy).toHaveBeenCalledTimes(3);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(spy).toHaveBeenCalledTimes(3);
  });

  it('后台标签暂停轮询，focus 回来立即刷新（refetchOnWindowFocus）', async () => {
    const spy = vi
      .spyOn(taskApi, 'reviewSummaries')
      .mockResolvedValue([{ id: 'o1', phase: 'rendering' } as never]);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    renderHook(() => useMixcutReviewSummaries(), { wrapper: wrapper(client) });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(1);

    // jsdom 里模拟标签页不可见：interval 到点也不应发请求
    // （refetchIntervalInBackground 默认 false，focusManager 读 document.visibilityState）
    const setVisibility = (state: 'hidden' | 'visible') => {
      Object.defineProperty(document, 'visibilityState', {
        configurable: true,
        get: () => state,
      });
      window.dispatchEvent(new Event('visibilitychange'));
    };

    act(() => setVisibility('hidden'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(spy).toHaveBeenCalledTimes(1);

    // 回到前台：refetchOnWindowFocus=true 立即补一次
    await act(async () => {
      setVisibility('visible');
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(spy).toHaveBeenCalledTimes(2);
    delete (document as unknown as Record<string, unknown>).visibilityState;
  });
});


describe('渲染错误日志查询', () => {
  it('renderId 为空不请求；有值时读错误详情端点', async () => {
    const spy = vi.spyOn(taskApi, 'getRenderError').mockResolvedValue({
      renderId: 'r1',
      cutId: 'c1',
      orderId: 'o1',
      attempt: 1,
      code: 'RENDER_FAILED',
      message: '渲染失败',
    } as never);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const { result, rerender } = renderHook(
      ({ renderId }: { renderId: string | null }) => useRenderError(renderId),
      { wrapper: wrapper(client), initialProps: { renderId: null as string | null } },
    );

    expect(spy).not.toHaveBeenCalled();
    rerender({ renderId: 'r1' });
    await waitFor(() => expect(result.current.data?.code).toBe('RENDER_FAILED'));
    expect(spy).toHaveBeenCalledWith('r1');
    expect(taskKeys.renderError('r1')[0]).toBe('mixcut');
  });
});
