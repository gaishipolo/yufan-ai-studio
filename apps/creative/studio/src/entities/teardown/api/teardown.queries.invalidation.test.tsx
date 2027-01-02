import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { teardownApi } from './teardown.api';
import {
  useDecideReviewOrder,
  useSubmitCardSubmissionResult,
  useUpdateWorkOrder,
} from './teardown.queries';

vi.mock('./teardown.api', () => ({
  teardownApi: {
    compliance: { submitResult: vi.fn() },
    reviewOrders: { decide: vi.fn() },
    workOrders: { update: vi.fn() },
  },
}));

function makeWrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

function makeClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });
}

afterEach(() => {
  vi.mocked(teardownApi.compliance.submitResult).mockReset();
  vi.mocked(teardownApi.reviewOrders.decide).mockReset();
  vi.mocked(teardownApi.workOrders.update).mockReset();
});

describe('teardown 跨单据查询缓存失效', () => {
  it('Q 结果录入后失效审稿队列缓存（Q 通过自动建 P）', async () => {
    const client = makeClient();
    const listKey = [
      'teardown',
      'review-orders',
      'list',
      { only: 'all', scriptId: '', versionId: '', page: 1, pageSize: 30 },
    ];
    client.setQueryData(listKey, { items: [], total: 0 });
    vi.mocked(teardownApi.compliance.submitResult).mockResolvedValue({ id: 'q-1' } as never);
    const { result } = renderHook(() => useSubmitCardSubmissionResult(), {
      wrapper: makeWrapper(client),
    });
    await act(async () => {
      await result.current.mutateAsync({ id: 'q-1', body: { result: 'approved' } });
    });
    expect(client.getQueryState(listKey)?.isInvalidated).toBe(true);
  });

  it('P 通过/退回后失效可下单版本缓存', async () => {
    const client = makeClient();
    const eligibleKey = ['teardown', 'work-orders', 'eligible'];
    client.setQueryData(eligibleKey, []);
    vi.mocked(teardownApi.reviewOrders.decide).mockResolvedValue({ id: 'p-1' } as never);
    const { result } = renderHook(() => useDecideReviewOrder(), {
      wrapper: makeWrapper(client),
    });
    await act(async () => {
      await result.current.mutateAsync({ id: 'p-1', body: { decision: 'approved' } });
    });
    expect(client.getQueryState(eligibleKey)?.isInvalidated).toBe(true);
  });

  it('制作单状态更新（取消）后失效可下单版本缓存', async () => {
    const client = makeClient();
    const eligibleKey = ['teardown', 'work-orders', 'eligible'];
    client.setQueryData(eligibleKey, []);
    vi.mocked(teardownApi.workOrders.update).mockResolvedValue({ id: 'w-1' } as never);
    const { result } = renderHook(() => useUpdateWorkOrder(), {
      wrapper: makeWrapper(client),
    });
    await act(async () => {
      await result.current.mutateAsync({ id: 'w-1', body: { status: 'cancelled' } });
    });
    expect(client.getQueryState(eligibleKey)?.isInvalidated).toBe(true);
  });
});
