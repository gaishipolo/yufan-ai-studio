import { createElement, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { libraryApi } from './library.api';
import { libraryKeys, useLibraryMedia } from './library.queries';

function wrapperFor(client: QueryClient) {
  return ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
}

beforeEach(() => {
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    value: vi.fn(() => 'blob:media'),
  });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() });
});

describe('useLibraryMedia · 关掉即还字节', () => {
  it('enabled 由 true 变 false 后清掉缓存的 Blob 并 revoke object URL', async () => {
    const blob = new Blob(['video'], { type: 'video/mp4' });
    const streamMock = vi.spyOn(libraryApi, 'stream').mockResolvedValue(blob);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = wrapperFor(client);

    const { result, rerender } = renderHook(
      ({ enabled }: { enabled: boolean }) => useLibraryMedia('a1', enabled, 'video'),
      { wrapper, initialProps: { enabled: true } },
    );

    await waitFor(() => expect(result.current.url).toBe('blob:media'), { timeout: 2500 });
    expect(streamMock).toHaveBeenCalledTimes(1);
    expect(client.getQueryData(libraryKeys.media('a1', 'stream'))).toBe(blob);

    rerender({ enabled: false });

    await waitFor(
      () => expect(client.getQueryData(libraryKeys.media('a1', 'stream'))).toBeUndefined(),
      { timeout: 2500 },
    );
    await waitFor(() => expect(result.current.url).toBeUndefined(), { timeout: 2500 });
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:media');
    // 停用只清数据，不会重新取流
    expect(streamMock).toHaveBeenCalledTimes(1);
  });
});
