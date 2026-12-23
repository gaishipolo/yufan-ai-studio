import type { ReactNode } from 'react';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { teardownApi } from './teardown.api';
import { useCreativeItem } from './teardown.queries';

vi.mock('./teardown.api', () => ({
  teardownApi: {
    creative: { get: vi.fn() },
  },
}));

function makeWrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

describe('useCreativeItem 转码状态轮询', () => {
  afterEach(() => {
    vi.mocked(teardownApi.creative.get).mockReset();
  });

  it(
    '转码中约每 3 秒轮询，ready 后停止',
    async () => {
      const get = vi.mocked(teardownApi.creative.get);
      get
        .mockResolvedValueOnce({ id: 'i1', playbackStatus: 'pending' } as never)
        .mockResolvedValueOnce({ id: 'i1', playbackStatus: 'ready' } as never);
      const client = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: 0 } },
      });
      const { result } = renderHook(() => useCreativeItem('i1'), {
        wrapper: makeWrapper(client),
      });

      await waitFor(() => expect(result.current.data?.playbackStatus).toBe('pending'));
      expect(get).toHaveBeenCalledTimes(1);

      await waitFor(() => expect(result.current.data?.playbackStatus).toBe('ready'), {
        timeout: 4500,
      });
      expect(get).toHaveBeenCalledTimes(2);

      // ready 后不再按 3 秒轮询：再等一个周期仍只有 2 次请求
      await new Promise((resolve) => setTimeout(resolve, 3300));
      expect(get).toHaveBeenCalledTimes(2);
    },
    15000,
  );
});
