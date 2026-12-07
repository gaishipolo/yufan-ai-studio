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
  return render(
    <QueryClientProvider client={client}>
      <TagDimensionsSection />
    </QueryClientProvider>,
  );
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

  it('说清「一个都不勾 = 显示全部标签」', async () => {
    renderSection();

    expect(await screen.findByText(/一个都不勾/)).toBeInTheDocument();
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

