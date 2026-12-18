import { StrictMode, createElement, type ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { libraryApi } from './library.api';
import { libraryKeys, useLibraryLargePreview, useLibraryMedia } from './library.queries';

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

describe('useLibraryLargePreview · 封面缓存', () => {
  it('组件卸载后仍保留缓存，重新挂载不重新拉 /large（切页不闪空白）', async () => {
    const blob = new Blob(['img'], { type: 'image/jpeg' });
    const largeMock = vi.spyOn(libraryApi, 'large').mockResolvedValue(blob);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = wrapperFor(client);

    const first = renderHook(() => useLibraryLargePreview('a2', true), { wrapper });
    await waitFor(() => expect(first.result.current.url).toBe('blob:media'), { timeout: 2500 });
    expect(largeMock).toHaveBeenCalledTimes(1);

    first.unmount();
    expect(client.getQueryData(libraryKeys.large('a2'))).toBe(blob);

    const second = renderHook(() => useLibraryLargePreview('a2', true), { wrapper });
    await waitFor(() => expect(second.result.current.url).toBe('blob:media'), { timeout: 2500 });
    expect(largeMock).toHaveBeenCalledTimes(1);
  });

  it('StrictMode 下 effect 清理重挂后拿到的仍是有效 object URL（不被撤销）', async () => {
    const blob = new Blob(['img'], { type: 'image/jpeg' });
    const largeMock = vi.spyOn(libraryApi, 'large').mockResolvedValue(blob);
    let seq = 0;
    const created: string[] = [];
    const revoked: string[] = [];
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: vi.fn(() => {
        const url = `blob:media-${++seq}`;
        created.push(url);
        return url;
      }),
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: vi.fn((url: string) => revoked.push(url)),
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    /* 预先塞好缓存：模拟切页重挂载时 useQuery 同步拿到 Blob 的情形。 */
    client.setQueryData(libraryKeys.large('a4'), blob);
    const strictWrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, createElement(StrictMode, null, children));

    const { result } = renderHook(() => useLibraryLargePreview('a4', true), {
      wrapper: strictWrapper,
    });

    await waitFor(() => expect(result.current.url).toBeDefined(), { timeout: 2500 });
    expect(created.length).toBeGreaterThanOrEqual(2);
    expect(revoked).toContain(created[0]);
    expect(revoked).not.toContain(result.current.url);
    expect(largeMock).not.toHaveBeenCalled();
  });
});
