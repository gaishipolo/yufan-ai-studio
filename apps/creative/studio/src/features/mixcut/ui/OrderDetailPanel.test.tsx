import { fireEvent, render, screen, within } from '@testing-library/react';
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

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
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
vi.mock('./RenderVideo', () => ({
    RenderVideo: (props: { render?: { id?: string }; autoPlay?: boolean }) => (
      <div data-testid="render-video">
        成片播放器 {props.render?.id}
        {props.autoPlay ? ' 自动播放' : ''}
      </div>
    ),
  }));
vi.mock('./ApprovedCutsDialog', () => ({
  ApprovedCutsDialog: (props: { open: boolean; initialCutId?: string; cuts?: unknown[] }) =>
    props.open ? (
      <div>
        成片弹窗 {props.initialCutId ?? 'all'}（{props.cuts?.length ?? 0} 条）
      </div>
    ) : null,
}));
vi.mock('./RenderErrorDialog', () => ({
  RenderErrorDialog: (props: { open: boolean; canRetry: boolean }) =>
    props.open ? (
      <div>错误日志弹窗 {props.canRetry ? 'owner' : '只读'}</div>
    ) : null,
}));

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


describe('工单详情 · 失败 cut 的错误日志与重试权限', () => {
  const failedOrder = (ownerId: string): MixcutOrderOut => ({
    ...ORDER,
    ownerId,
    status: 'failed',
    cuts: [
      {
        id: 'cut_failed',
        index: 0,
        status: 'failed',
        picks: [],
        render: {
          id: 'render_1',
          attempt: 2,
          status: 'failed',
          progress: 0,
          error: '渲染失败，请重试',
        },
      },
    ],
  });

  function setup(ownerId: string) {
    h.order.current = {
      data: failedOrder(ownerId),
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
    };
    render(
      <MemoryRouter>
        <OrderDetailPanel orderId="o1" onBack={vi.fn()} />
      </MemoryRouter>,
    );
  }

  it('owner 可查看日志并重试；弹窗收到 owner 权限', () => {
    setup('u1');

    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看错误日志' }));
    expect(screen.getByText('错误日志弹窗 owner')).toBeInTheDocument();
  });

  it('非 owner 不显示重试按钮，日志弹窗为只读', () => {
    setup('u9');

    expect(screen.queryByRole('button', { name: '重试' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看错误日志' }));
    expect(screen.getByText('错误日志弹窗 只读')).toBeInTheDocument();
  });
});

describe('工单详情 · 待审成片按需加载', () => {
  const pendingOrder: MixcutOrderOut = {
    ...ORDER,
    status: 'pending_review',
    cuts: [
      {
        id: 'cut_1',
        index: 0,
        status: 'pending_review',
        picks: [],
        render: {
          id: 'render_1',
          attempt: 1,
          status: 'succeeded',
          progress: 100,
          videoUrl: '/api/v1/mixcut/renders/render_1/video',
          durationSec: 45.3,
        },
      },
      {
        id: 'cut_2',
        index: 1,
        status: 'pending_review',
        picks: [],
        render: {
          id: 'render_2',
          attempt: 1,
          status: 'succeeded',
          progress: 100,
          videoUrl: '/api/v1/mixcut/renders/render_2/video',
          durationSec: 70,
        },
      },
    ],
  };

  it('展开工单时不挂播放器；点哪条只加载哪条，切换或收起即卸载', () => {
    h.order.current = {
      data: pendingOrder,
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
    };
    render(
      <MemoryRouter>
        <OrderDetailPanel orderId="o1" onBack={vi.fn()} />
      </MemoryRouter>,
    );

    expect(screen.queryAllByTestId('render-video')).toHaveLength(0);
    expect(screen.getByRole('button', { name: '播放第 1 条成片' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '播放第 2 条成片' })).toBeInTheDocument();
    expect(screen.getByText(/45\.3s/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '播放第 1 条成片' }));
    expect(screen.getAllByTestId('render-video')).toHaveLength(1);
    expect(screen.getByTestId('render-video')).toHaveTextContent('render_1');
    expect(screen.getByTestId('render-video')).toHaveTextContent('自动播放');

    fireEvent.click(screen.getByRole('button', { name: '播放第 2 条成片' }));
    expect(screen.getAllByTestId('render-video')).toHaveLength(1);
    expect(screen.getByTestId('render-video')).toHaveTextContent('render_2');

    fireEvent.click(screen.getByRole('button', { name: '收起视频' }));
    expect(screen.queryAllByTestId('render-video')).toHaveLength(0);
    expect(screen.getByRole('button', { name: '播放第 2 条成片' })).toBeInTheDocument();
  });
});

describe('工单详情 · 成片弹窗', () => {
  it('已通过成片的“查看成片”与“查看已入库成片”都打开当前页弹窗，不跳资产库', () => {
    h.order.current = {
      data: {
        ...ORDER,
        status: 'completed',
        cuts: [
          {
            id: 'cut_ok',
            index: 0,
            status: 'approved',
            picks: [],
            render: {
              id: 'render_ok',
              attempt: 1,
              status: 'succeeded',
              progress: 100,
              libraryAssetId: 'lib_ok',
            },
          },
        ],
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
    };
    render(
      <MemoryRouter>
        <OrderDetailPanel orderId="o1" onBack={vi.fn()} />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: '查看成片' }));
    expect(screen.getByText('成片弹窗 cut_ok（1 条）')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '查看已入库成片' }));
    expect(screen.getByText('成片弹窗 all（1 条）')).toBeInTheDocument();
  });
});
