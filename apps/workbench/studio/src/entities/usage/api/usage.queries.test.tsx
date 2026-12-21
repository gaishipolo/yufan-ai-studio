import { renderHook, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { createTestQueryClient } from '@/test/query-client';
import type { Page, UsageCostOut, UsageOverviewOut, UsageRecordOut } from '../model/types';
import { usageApi } from './usage.api';
import { useUsageCost, useUsageOverview, useUsageRecords } from './usage.queries';

vi.mock('./usage.api', () => ({
  usageApi: { overview: vi.fn(), cost: vi.fn(), records: vi.fn() },
}));

/**
 * 「改一下日期抖一下」的回归守卫（2026-12-07 实测修复）。
 *
 * 抖动的成因：区间一变 queryKey 就变，新 query 没有缓存 → data 是 undefined →
 * `isLoading` 变 true → 整页塌成骨架再撑回来。任务中心早就踩过同一个坑，
 * 用 `keepPreviousData` 治好了（见 `task.queries.ts`），用量看板当时漏了。
 *
 * 这里守的是「换区间后旧数据仍在、`isLoading` 不为 true」——
 * 撤掉 `placeholderData: keepPreviousData` 这条用例必须变红。
 */
describe('换区间时数据不塌陷', () => {
  function setup() {
    const client = createTestQueryClient({ queries: { gcTime: 0 } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    return { client, wrapper };
  }

  it('总览：换区间后旧数据仍在，isLoading 不翻 true', async () => {
    let resolveSecond: ((value: UsageOverviewOut) => void) | undefined;
    vi.mocked(usageApi.overview)
      .mockResolvedValueOnce({ summary: { total: 5 }, trend: [] } as never)
      .mockImplementationOnce(() => new Promise(resolve => { resolveSecond = resolve; }));

    const { client, wrapper } = setup();
    const { result, rerender } = renderHook(
      ({ start }: { start: string }) => useUsageOverview({ start, end: '2026-12-07' }),
      { wrapper, initialProps: { start: '2026-11-08' } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ start: '2026-11-20' });
    /* 新一批还在飞：data 不能是 undefined，否则概览区会塌成骨架 */
    expect(result.current.isFetching).toBe(true);
    expect(result.current.data).toBeDefined();
    expect(result.current.isLoading).toBe(false);
    expect(result.current.isPlaceholderData).toBe(true);

    resolveSecond?.({ summary: { total: 9 }, trend: [] } as never);
    await waitFor(() => expect(result.current.data?.summary.total).toBe(9));
    client.clear();
  });

  it('明细：换区间后旧表格仍在，isLoading 不翻 true', async () => {
    let resolveSecond: ((value: Page<UsageRecordOut>) => void) | undefined;
    vi.mocked(usageApi.records)
      .mockResolvedValueOnce({ items: [{ id: 'a' }], total: 1 } as never)
      .mockImplementationOnce(() => new Promise(resolve => { resolveSecond = resolve; }));

    const { client, wrapper } = setup();
    const { result, rerender } = renderHook(
      ({ start }: { start: string }) => useUsageRecords({ start, end: '2026-12-07' }),
      { wrapper, initialProps: { start: '2026-11-08' } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ start: '2026-11-20' });
    expect(result.current.isFetching).toBe(true);
    expect(result.current.data).toBeDefined();
    expect(result.current.isLoading).toBe(false);

    resolveSecond?.({ items: [{ id: 'b' }], total: 1 } as never);
    await waitFor(() => expect(result.current.data?.items[0].id).toBe('b'));
    client.clear();
  });

  it('花费：换区间后旧数据仍在，isPending 不翻 true', async () => {
    let resolveSecond: ((value: UsageCostOut) => void) | undefined;
    vi.mocked(usageApi.cost)
      .mockResolvedValueOnce({ summary: { totalFen: 100 }, trend: [] } as never)
      .mockImplementationOnce(() => new Promise(resolve => { resolveSecond = resolve; }));

    const { client, wrapper } = setup();
    const { result, rerender } = renderHook(
      ({ start }: { start: string }) => useUsageCost({ start, end: '2026-12-07' }),
      { wrapper, initialProps: { start: '2026-11-08' } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ start: '2026-11-20' });
    expect(result.current.isFetching).toBe(true);
    expect(result.current.data).toBeDefined();
    /* 花费页签用的是 isPending（没有数据才为 true）而不是 isLoading */
    expect(result.current.isPending).toBe(false);

    resolveSecond?.({ summary: { totalFen: 200 }, trend: [] } as never);
    await waitFor(() => expect(result.current.data?.summary.totalFen).toBe(200));
    client.clear();
  });
});
