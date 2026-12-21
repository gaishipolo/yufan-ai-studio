import axios from 'axios';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { http } from '@/shared/api/http';
import { taskApi } from './task.api';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('task api · summary', () => {
  it('orderSummaries 命中 /mixcut/orders/summary，空串不落查询串', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: { items: [] } } as never);

    await taskApi.orderSummaries({
      phase: 'queued',
      mine: true,
      page: 2,
      pageSize: 12,
      sort: 'createdAt_asc',
    });

    const [url, config] = get.mock.calls[0];
    expect(url).toBe('/mixcut/orders/summary');
    const uri = axios.getUri({ url, params: config?.params });
    expect(uri).toBe(
      '/mixcut/orders/summary?phase=queued&mine=true&page=2&pageSize=12&sort=createdAt_asc',
    );
    expect(uri).not.toContain('status=');
  });

  it('旧 status 筛选仍可单独下发（与 phase 不同时出现）', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: { items: [] } } as never);

    await taskApi.orderSummaries({ status: 'rendering', page: 1 });

    const [url, config] = get.mock.calls[0];
    const uri = axios.getUri({ url, params: config?.params });
    expect(uri).toBe('/mixcut/orders/summary?status=rendering&page=1');
  });

  it('getRenderError 命中渲染错误详情端点', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: {} } as never);

    await taskApi.getRenderError('render_1');

    expect(get).toHaveBeenCalledWith('/mixcut/renders/render_1/error', {
      params: undefined,
    });
  });

  it('reviewSummaries 命中审片 summary 端点', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: [] } as never);

    await taskApi.reviewSummaries();

    expect(get).toHaveBeenCalledWith('/mixcut/review/orders/summary', { params: undefined });
  });

  it('详情/审片/重试/成片复用既有实现（facade，不另写 URL）', () => {
    expect(taskApi.getOrder).toBeTypeOf('function');
    expect(taskApi.receiveOrderReview).toBeTypeOf('function');
    expect(taskApi.reviewCut).toBeTypeOf('function');
    expect(taskApi.approveAll).toBeTypeOf('function');
    expect(taskApi.retryCut).toBeTypeOf('function');
    expect(taskApi.renderVideo).toBeTypeOf('function');
  });
});
