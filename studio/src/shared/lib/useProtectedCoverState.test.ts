import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/shared/api/http';
import { useProtectedCoverState, useProtectedCoverUrl } from './useProtectedCoverUrl';

vi.mock('@/shared/api/http', () => ({ api: { get: vi.fn() } }));

const getMock = vi.mocked(api.get);

describe('useProtectedCoverState', () => {
  beforeEach(() => {
    getMock.mockReset();
    Object.assign(URL, {
      createObjectURL: vi.fn(() => 'blob:protected-cover'),
      revokeObjectURL: vi.fn(),
    });
  });

  it('外部地址直接 ready，不发鉴权请求', () => {
    const { result } = renderHook(() =>
      useProtectedCoverState('https://cdn.example.com/cover.jpg'),
    );

    expect(result.current).toEqual({
      url: 'https://cdn.example.com/cover.jpg',
      status: 'ready',
    });
    expect(getMock).not.toHaveBeenCalled();
  });

  it('没有地址时是 empty', () => {
    const { result } = renderHook(() => useProtectedCoverState(undefined));

    expect(result.current).toEqual({ url: undefined, status: 'empty' });
  });

  it('接口地址先 loading，取回字节后 ready', async () => {
    getMock.mockResolvedValue(new Blob(['jpeg'], { type: 'image/jpeg' }));

    const { result } = renderHook(() =>
      useProtectedCoverState('/api/v1/library/assets/a1/thumbnail'),
    );

    expect(result.current.status).toBe('loading');
    await waitFor(() =>
      expect(result.current).toEqual({ url: 'blob:protected-cover', status: 'ready' }),
    );
    expect(getMock).toHaveBeenCalledWith(
      '/library/assets/a1/thumbnail',
      undefined,
      expect.objectContaining({ responseType: 'blob' }),
    );
  });

  it('取字节失败后是 failed，且不保留地址', async () => {
    getMock.mockRejectedValue(new Error('404'));

    const { result } = renderHook(() =>
      useProtectedCoverState('/api/v1/library/assets/a2/thumbnail'),
    );

    await waitFor(() => expect(result.current).toEqual({ url: undefined, status: 'failed' }));
  });

  it('卸载时撤销已创建的 blob 地址', async () => {
    getMock.mockResolvedValue(new Blob(['jpeg'], { type: 'image/jpeg' }));

    const { result, unmount } = renderHook(() =>
      useProtectedCoverState('/api/v1/library/assets/a3/thumbnail'),
    );
    await waitFor(() => expect(result.current.status).toBe('ready'));

    unmount();

    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:protected-cover');
  });

  it('换 src 时 loading 不保留已 revoke 的旧 blob 地址', async () => {
    let created = 0;
    Object.assign(URL, {
      createObjectURL: vi.fn(() => `blob:cover-${++created}`),
      revokeObjectURL: vi.fn(),
    });
    let resolveSecond: (blob: Blob) => void = () => {};
    let calls = 0;
    getMock.mockImplementation(() => {
      calls += 1;
      if (calls === 1) return Promise.resolve(new Blob(['a']));
      return new Promise((resolve) => {
        resolveSecond = resolve;
      });
    });
    const { result, rerender } = renderHook(
      ({ src }) => useProtectedCoverState(src),
      { initialProps: { src: '/api/v1/library/assets/a5/thumbnail' } },
    );
    await waitFor(() => expect(result.current).toEqual({ url: 'blob:cover-1', status: 'ready' }));

    rerender({ src: '/api/v1/library/assets/a6/thumbnail' });

    expect(result.current.status).toBe('loading');
    expect(result.current.url).toBeUndefined();
    await act(async () => {
      resolveSecond(new Blob(['b']));
    });
    await waitFor(() => expect(result.current).toEqual({ url: 'blob:cover-2', status: 'ready' }));
  });

  it('旧 hook 委托新状态：失败仍返回 undefined，语义不变', async () => {
    getMock.mockRejectedValue(new Error('404'));

    const { result } = renderHook(() =>
      useProtectedCoverUrl('/api/v1/library/assets/a4/thumbnail'),
    );

    await waitFor(() => expect(getMock).toHaveBeenCalled());
    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current).toBeUndefined();
  });
});
