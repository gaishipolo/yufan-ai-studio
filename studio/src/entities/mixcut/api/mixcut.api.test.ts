import axios from 'axios';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { http } from '@/shared/api/http';
import { mixcutApi } from './mixcut.api';

afterEach(() => {
  vi.restoreAllMocks();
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