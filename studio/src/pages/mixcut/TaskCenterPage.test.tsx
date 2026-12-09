import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderOut } from '@/shared/api/schema';
import MixcutTaskCenterPage from './TaskCenterPage';

/**
 * 任务中心页：筛选/只看我的/分页写 URL、?order= 进详情、权限控制操作入口。
 * 详情面板用占位（它有自己的测试）；卡片用真实组件验证按钮显隐。
 */
const h = vi.hoisted(() => ({
  orders: { current: {} as Record<string, unknown> },
  lastParams: { current: null as Record<string, unknown> | null },
  refetch: vi.fn(),
  canReview: { current: true },
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutOrders: (params: Record<string, unknown>) => {
    h.lastParams.current = params;
    return { ...h.orders.current, refetch: h.refetch };
  },
  useMixcutReviewers: () => ({ data: [] }),
}));

vi.mock('@/shared/access/use-access', () => ({
  useCan: (code: string) => (code === 'mixcut:review' ? h.canReview.current : true),
  useSubject: () => ({ id: 'u1' }),
}));

vi.mock('@/features/mixcut/ui/OrderDetailPanel', () => ({
  OrderDetailPanel: ({
    orderId,
    onBack,
  }: {
    orderId: string;
    onBack: () => void;
  }) => (
    <div>
      <span>工单详情:{orderId}</span>
      <button type="button" onClick={onBack}>
        返回列表
      </button>
    </div>
  ),
}));

function listOf(items: MixcutOrderOut[], total = items.length) {
  return { data: { items, total }, isLoading: false, isFetching: false };
}

function orderOf(overrides: Partial<MixcutOrderOut> = {}): MixcutOrderOut {
  return {
    id: 'o1',
    title: '工单甲',
    ownerId: 'u1',
    reviewerId: 'u1',
    frameworkId: '',
    productId: 'p1',
    status: 'pending_review',
    cutCount: 1,
    config: { schemaVersion: 2, segments: [] },
    createdAt: '2026-12-09T00:00:00Z',
    cuts: [],
    ...overrides,
  };
}

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="loc">{location.pathname + location.search}</output>;
}

function renderPage(entry = '/mixcut/tasks') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <MixcutTaskCenterPage />
      <LocationProbe />
    </MemoryRouter>,
  );
}

function loc(): string {
  return screen.getByTestId('loc').textContent ?? '';
}

beforeEach(() => {
  h.refetch.mockReset();
  h.lastParams.current = null;
  h.canReview.current = true;
  h.orders.current = listOf([]);
});

describe('任务中心 · 死占位清理', () => {
  it('不再渲染自动补齐/显示内部测试等无设计依据的入口', () => {
    renderPage();

    expect(screen.queryByText(/自动补齐/)).not.toBeInTheDocument();
    expect(screen.queryByText(/显示内部测试/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '改名' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '日志' })).not.toBeInTheDocument();

    expect(screen.getByRole('button', { name: '刷新' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '新建工单' })).toBeInTheDocument();
  });
});

describe('任务中心 · 加载与空态', () => {
  it('加载中显示骨架，空列表显示空态', () => {
    h.orders.current = { data: undefined, isLoading: true, isFetching: true };
    const loading = renderPage();
    expect(document.querySelectorAll('.animate-pulse')).toHaveLength(6);
    loading.unmount();

    h.orders.current = listOf([]);
    renderPage();
    expect(screen.getByText('没有符合条件的工单')).toBeInTheDocument();
  });
});

describe('任务中心 · 筛选写 URL', () => {
  it('切状态写 status 并清掉 page；只看我的可切换', () => {
    renderPage('/mixcut/tasks?page=2');

    fireEvent.click(screen.getByRole('button', { name: '草稿' }));
    expect(loc()).toBe('/mixcut/tasks?status=draft');
    expect(h.lastParams.current).toMatchObject({ status: 'draft', page: 1 });

    fireEvent.click(screen.getByRole('button', { name: '只看我的' }));
    expect(loc()).toBe('/mixcut/tasks?status=draft&mine=1');

    fireEvent.click(screen.getByRole('button', { name: '只看我的' }));
    expect(loc()).toBe('/mixcut/tasks?status=draft');
  });
});

describe('任务中心 · 分页', () => {
  it('多页时显示 Pager，翻页写 page', () => {
    h.orders.current = listOf([orderOf()], 13);
    renderPage();

    expect(screen.getByText('第 1 / 2 页')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));

    expect(loc()).toBe('/mixcut/tasks?page=2');
    expect(h.lastParams.current).toMatchObject({ page: 2 });
  });
});

describe('任务中心 · 详情入口', () => {
  it('?order=id 渲染详情，返回列表清掉 order 参数', () => {
    renderPage('/mixcut/tasks?order=o9');

    expect(screen.getByText('工单详情:o9')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '返回列表' }));

    expect(loc()).toBe('/mixcut/tasks');
    expect(screen.queryByText(/工单详情/)).not.toBeInTheDocument();
  });
});

describe('任务中心 · 权限与操作入口', () => {
  it('去审片受 review 权限控制；看成片仅在已有入库成片时出现', () => {
    h.orders.current = listOf([
      orderOf({
        id: 'o2',
        status: 'completed',
        cuts: [
          { id: 'c1', index: 0, status: 'pending_review', picks: [], render: null },
          {
            id: 'c2',
            index: 1,
            status: 'approved',
            picks: [],
            render: { id: 'r1', attempt: 1, status: 'succeeded', progress: 100, libraryAssetId: 'lib_9' },
          },
        ],
      }),
    ]);
    const view = renderPage();

    expect(screen.getByRole('button', { name: '去审片' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '看成片（1 条）' })).toBeInTheDocument();

    h.canReview.current = false;
    view.rerender(
      <MemoryRouter initialEntries={['/mixcut/tasks']}>
        <MixcutTaskCenterPage />
        <LocationProbe />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: '去审片' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '看成片（1 条）' })).toBeInTheDocument();
  });

  it('新建工单跳转到创建页', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '新建工单' }));
    expect(loc()).toBe('/mixcut/create');
  });
});