import { afterEach, describe, expect, it, vi } from 'vitest';

describe('mock 适配器按需加载', () => {
  afterEach(() => {
    vi.resetModules();
    vi.doUnmock('@/mocks/adapter');
  });

  it('首次加载失败不会被永久缓存成 rejected promise', async () => {
    vi.resetModules();
    let first = true;
    vi.doMock('@/mocks/adapter', () => {
      if (first) {
        first = false;
        throw new Error('chunk failed');
      }
      return {mockAdapter: {name: 'mock'}};
    });

    const {loadMockAdapter} = await import('./mock-adapter-loader');
    await expect(loadMockAdapter()).rejects.toBeTruthy();
    const adapter = await loadMockAdapter();
    expect(adapter).toBeTruthy();
  });
});
