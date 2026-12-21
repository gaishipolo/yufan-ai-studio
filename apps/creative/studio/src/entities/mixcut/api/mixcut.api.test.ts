import axios from 'axios';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { http } from '@/shared/api/http';
import { mixcutApi } from './mixcut.api';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('mixcut 已引用原片 id', () => {
  it('referencedLibraryIds 带 productId/folderId（空串也是合法目标，要下发）', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: {} } as never);

    await mixcutApi.referencedLibraryIds({ productId: 'prod_1', folderId: '' });

    expect(get).toHaveBeenCalledWith('/mixcut/referenced-library-ids', {
      params: { productId: 'prod_1', folderId: '' },
    });
  });
});

describe('mixcut 列表查询参数', () => {
  it('tagIds 序列化成重复 key，不用 tagIds[]', async () => {
    const get = vi
      .spyOn(http, 'get')
      .mockResolvedValue({ data: { items: [], total: 0 } } as never);

    await mixcutApi.list({ tagIds: ['t1', 't2'] });

    const [url, config] = get.mock.calls[0];
    const uri = axios.getUri({
      url,
      params: config?.params,
      paramsSerializer: config?.paramsSerializer,
    });

    expect(uri).toContain('tagIds=t1&tagIds=t2');
    expect(uri).not.toContain('tagIds%5B%5D');
  });
});

describe('mixcut 素材预览视频超时', () => {
  it('assetVideo 与成片视频一致使用 600s，不沿用 20s 默认值', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: new Blob() } as never);

    await mixcutApi.assetVideo('/api/v1/mixcut/assets/a1/stream');

    expect(get).toHaveBeenCalledWith('/api/v1/mixcut/assets/a1/stream', {
      params: undefined,
      responseType: 'blob',
      baseURL: '',
      timeout: 600_000,
    });
  });
});