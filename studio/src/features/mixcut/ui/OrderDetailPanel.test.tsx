import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderOut } from '@/shared/api/schema';
import { OrderDetailPanel } from './OrderDetailPanel';

/**
 * 详情页挂上只读「组合总览」后，原有操作区（编辑/开始生成/取消）必须原样可用。
 * 组件级数据用 mock 提供；段编辑器/弹窗/播放器替换掉，避免无关查询。
 */
const h = vi.hoisted(() => ({
  order: { current: {} as Record<string, unknown> },
  refetch: vi.fn(),
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutOrder: () => ({ ...h.order.current, refetch: h.refetch }),
  useMixcutTaxonomy: () => ({
    data: {
      categories: [
        { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1, frameworkCount: 0 },
      ],
      tags: [],
      unclassified: 0,
    },
  }),
  useSubmitMixcutOrder: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelMixcutOrder: () => ({ mutate: vi.fn(), isPending: false }),
  useRetryMixcutCut: () => ({ mutate: vi.fn(), isPending: false, variables: undefined }),
}));

vi.mock('@/shared/access/use-access', () => ({
  useCan: () => false,
  useSubject: () => ({ id: 'u1' }),
}));

vi.mock('./EditDraftModal', () => ({ EditDraftModal: () => null }));
vi.mock('./RenderVideo', () => ({ RenderVideo: () => null }));

const ORDER: MixcutOrderOut = {
  id: 'o1',
  title: '组合总览工单',
  ownerId: 'u1',
  reviewerId: 'u1',
  frameworkId: '',
  productId: 'prod_1',
  status: 'draft',
  cutCount: 1,
  config: { schemaVersion: 2, segments: [] },
  cuts: [
    {
      id: 'cut_1',
      index: 0,
      status: 'queued',
      picks: [
        {
          segmentKey: 's_1',
          categoryId: 'cat_front',
          assetId: 'lib_1',
          name: '素材A.mp4',
          durationSec: 3,
        },
      ],
      render: null,
    },
  ],
  createdAt: '2026-12-09T00:00:00Z',
};

beforeEach(() => {
  h.order.current = {
    data: ORDER,
    isLoading: false,
    isError: false,
    isFetching: false,
    error: null,
  };
  h.refetch.mockReset();
});

describe('工单详情 · 组合总览挂载', () => {
  it('出现只读总览，原有编辑/开始生成/取消操作仍在', () => {
    render(
      <MemoryRouter>
        <OrderDetailPanel orderId="o1" onBack={vi.fn()} />
      </MemoryRouter>,
    );

    const overview = screen.getByRole('region', { name: '组合总览' });
    expect(within(overview).getByText(/素材A\.mp4/)).toBeInTheDocument();

    expect(screen.getByRole('button', { name: '编辑' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '开始生成' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '取消工单' })).toBeInTheDocument();
  });
});
describe('工单详情 · 窄屏卡片不撑破', () => {
  it('cuts 卡片与素材名段落带 min-w-0', () => {
    const { container } = render(
      <MemoryRouter>
        <OrderDetailPanel orderId="o1" onBack={vi.fn()} />
      </MemoryRouter>,
    );

    expect(container.querySelectorAll('.rounded-card.min-w-0').length).toBeGreaterThan(0);
    const pickLines = screen.getAllByText(/素材A\.mp4/);
    expect(pickLines.length).toBeGreaterThan(0);
    for (const line of pickLines) {
      expect(line.className).toContain('min-w-0');
      expect(line.className).toContain('truncate');
    }
  });
});
