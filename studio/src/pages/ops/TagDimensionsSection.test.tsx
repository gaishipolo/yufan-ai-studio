import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TagDimensionsSection from './TagDimensionsSection';

const { tagDimensionsMock, updateTagDimensionsMock } = vi.hoisted(() => ({
  tagDimensionsMock: vi.fn(),
  updateTagDimensionsMock: vi.fn(),
}));
vi.mock('@/entities/model/api/driver.api', () => ({
  driverApi: {
    tagDimensions: tagDimensionsMock,
    updateTagDimensions: updateTagDimensionsMock,
  },
}));

function renderSection() {
  const client = createTestQueryClient();
  const view = render(
    <QueryClientProvider client={client}>
      <TagDimensionsSection />
    </QueryClientProvider>,
  );
  return { ...view, client };
}

const DIMENSIONS = {
  configured: [],
  dimensions: [
    {
      id: 'dim-product',
      name: '产品',
      values: [
        { id: 'v-3030', name: '3030' },
        { id: 'v-t35', name: 'T35' },
      ],
    },
    { id: 'dim-role', name: '角色', values: [{ id: 'v-c', name: '菜菜' }] },
  ],
  source: 'default',
  editable: true,
};

describe('运维页 · 任务中心标签维度', () => {
  beforeEach(() => {
    tagDimensionsMock.mockReset().mockResolvedValue(DIMENSIONS);
    updateTagDimensionsMock.mockReset().mockResolvedValue({ configured: [] });
  });

  it('列出词表里的一级维度与它们下面的取值', async () => {
    renderSection();

    expect(await screen.findByText('产品')).toBeInTheDocument();
    expect(screen.getByText('角色')).toBeInTheDocument();
    expect(screen.getByText('3030 · T35')).toBeInTheDocument();
  });

  it('勾选后保存：只提交勾中的一级标签', async () => {
    const user = userEvent.setup();
    updateTagDimensionsMock.mockResolvedValue({ configured: ['dim-product'] });
    renderSection();

    await user.click(await screen.findByRole('checkbox', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '保存标签维度' }));

    expect(updateTagDimensionsMock).toHaveBeenCalledWith(['dim-product']);
  });

  it('保存成功后复选框仍是勾选状态（不被旧数据冲掉）', async () => {
    const user = userEvent.setup();
    /* 服务器这次回读到的还是旧值（配置没生效）：勾选状态不能因此被重置 ——
       那正是「提示说已生效、复选框却自己取消」的那种坏。 */
    updateTagDimensionsMock.mockResolvedValue({ configured: ['dim-product'] });
    renderSection();

    await user.click(await screen.findByRole('checkbox', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '保存标签维度' }));

    await waitFor(() => expect(updateTagDimensionsMock).toHaveBeenCalled());
    const checkbox = await screen.findByRole('checkbox', { name: /产品/ });
    expect((checkbox as HTMLInputElement).checked).toBe(true);
  });

  /* 回归守卫（2026-12-07）：保存配置后切到任务中心还是旧标签，得整页刷新才对。
       根因是卡片标签由后端随任务一起返回，而任务中心的缓存没人失效：
       全局 staleTime 30 秒内切回去不会重新拉，feed 又只在有任务在跑时轮询。 */
  it('保存成功后让任务中心与生图的缓存失效', async () => {
    const user = userEvent.setup();
    updateTagDimensionsMock.mockResolvedValue({ configured: ['dim-product'] });
    const { client } = renderSection();

    /* 预置两份缓存：任务中心的 feed 与生图那一屏 */
    const feedKey = ['tasks', 'feed', 'u1', { page: 1 }];
    const imagesKey = ['images', 'list', { page: 1 }];
    await client.prefetchQuery({ queryKey: feedKey, queryFn: () => Promise.resolve({ items: [] }) });
    await client.prefetchQuery({ queryKey: imagesKey, queryFn: () => Promise.resolve({ items: [] }) });

    await user.click(await screen.findByRole('checkbox', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '保存标签维度' }));

    await waitFor(() => {
      expect(client.getQueryState(feedKey)?.isInvalidated).toBe(true);
    });
    expect(client.getQueryState(imagesKey)?.isInvalidated).toBe(true);
  });

  it('说清「一个都不勾 = 显示全部标签」', async () => {
    renderSection();

    expect(await screen.findByText(/一个都不勾/)).toBeInTheDocument();
    // 这一项同时收窄「卡片显示」与「标签筛选」，不能只说一半
    expect(screen.getByText(/标签筛选也可选全部/)).toBeInTheDocument();
    expect(
      screen.getByText('勾选一级标签，任务卡只显示它下面的二级标签，任务中心也按这些标签筛选'),
    ).toBeInTheDocument();
  });

  it('由环境变量提供时只读，并说清原因', async () => {
    tagDimensionsMock.mockResolvedValue({
      ...DIMENSIONS,
      source: 'environment',
      editable: false,
    });
    renderSection();

    expect(await screen.findByText(/由环境变量提供/)).toBeInTheDocument();
    const checkboxes = await screen.findAllByRole('checkbox');
    expect(checkboxes.length).toBeGreaterThan(0);
    expect((checkboxes[0] as HTMLInputElement).disabled).toBe(true);
  });
});

