import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderSummaryOut } from '@/shared/api/schema';
import MixcutTaskCenterPage from './TaskCenterPage';

/**
 * 任务中心页：phase 筛选/计数、旧 status URL 兼容、分页写 URL、?order= 进详情、
 * 权限控制操作入口、错误态与骨架。列表数据来自 summary（不带 cuts/picks）。
 */
const h = vi.hoisted(() => ({
  list: { current: {} as Record<string, unknown> },
  lastParams: { current: null as Record<string, unknown> | null },
  refetch: vi.fn(),
  canReview: { current: true },
}));

vi.mock('@app/entities/mixcut/api/task', () => ({
  useMixcutOrderSummaries: (params: Record<string, unknown>) => {
    h.lastParams.current = params;
    return { ...h.list.current, refetch: h.refetch };
  },
}));

vi.mock('@/shared/access/use-access', () => ({
  useCan: (code: string) => (code === 'mixcut:review' ? h.canReview.current : true),
  useSubject: () => ({ id: 'u1' }),
}));

vi.mock('@app/features/mixcut/ui/ApprovedCutsDialog', () => ({
  ApprovedCutsDialog: (props: {
    open: boolean;
    orderId: string;
    orderTitle?: string;
  }) =>
    props.open ? (
      <div>
        成片弹窗:{props.orderId}:{props.orderTitle}
      </div>
    ) : null,
}));

vi.mock('@app/features/mixcut/ui/OrderDetailPanel', () => ({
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

function summaryOf(
  overrides: Partial<MixcutOrderSummaryOut> = {},
): MixcutOrderSummaryOut {
  return {
    id: 'o1',
    title: '工单甲',
    ownerId: 'u1',
    ownerName: '甲用户',
    reviewerId: 'u2',
    reviewerName: '乙用户',
    status: 'pending_review',
    phase: 'pending_review',
    cutCount: 1,
    pendingCount: 1,
    createdAt: '2026-12-09T00:00:00Z',
    ...overrides,
  };
}

function listOf(
  items: MixcutOrderSummaryOut[],
  total = items.length,
  phaseCounts: Record<string, number> = {},
) {
  return {
    data: { items, total, page: 1, pageSize: 12, phaseCounts },
    isPending: false,
    isFetching: false,
    isError: false,
    error: null,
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
  h.list.current = listOf([]);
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

describe('任务中心 · 加载/空态/错误态', () => {
  it('加载中显示固定尺寸骨架，成功且 0 条才显示空态', () => {
    h.list.current = {
      data: undefined,
      isPending: true,
      isFetching: true,
      isError: false,
      error: null,
    };
    const loading = renderPage();
    expect(screen.getAllByTestId('mixcut-order-card-skeleton')).toHaveLength(12);
    // 任务中心卡片常态带操作条（去审片/看成片）：骨架必须有等高 footer
    expect(
      screen.getAllByTestId('mixcut-order-card-skeleton-actions'),
    ).toHaveLength(12);
    expect(screen.queryByText('没有符合条件的工单')).not.toBeInTheDocument();
    loading.unmount();

    h.list.current = listOf([]);
    renderPage();
    expect(screen.getByText('没有符合条件的工单')).toBeInTheDocument();
  });

  it('接口失败显示错误态与重试，不伪装空列表', () => {
    h.list.current = {
      data: undefined,
      isPending: false,
      isFetching: false,
      isError: true,
      error: new Error('网络中断'),
    };
    renderPage();

    expect(screen.getByText('任务列表加载失败')).toBeInTheDocument();
    expect(screen.queryByText('没有符合条件的工单')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });
});

describe('任务中心 · 阶段筛选与旧 status 兼容', () => {
  it('切 phase 写 URL 并清 page/status；「全部」清除 phase', () => {
    renderPage('/mixcut/tasks?page=2');

    fireEvent.click(screen.getByRole('button', { name: /待审片/ }));
    expect(loc()).toBe('/mixcut/tasks?phase=pending_review');
    expect(h.lastParams.current).toMatchObject({
      phase: 'pending_review',
      status: undefined,
      page: 1,
    });

    fireEvent.click(screen.getByRole('button', { name: /全部/ }));
    expect(loc()).toBe('/mixcut/tasks');
    expect(h.lastParams.current).toMatchObject({ phase: undefined });
  });

  it('旧 ?status= 仍生效；选 phase 时移除 status，二者不双发', () => {
    renderPage('/mixcut/tasks?status=rendering');
    expect(h.lastParams.current).toMatchObject({
      status: 'rendering',
      phase: undefined,
    });

    fireEvent.click(screen.getByRole('button', { name: /待提交/ }));
    expect(loc()).toBe('/mixcut/tasks?phase=draft');
    expect(h.lastParams.current).toMatchObject({
      phase: 'draft',
      status: undefined,
    });
  });

  it('侧栏显示后端 phaseCounts，全部=各阶段之和', () => {
    h.list.current = listOf([], 0, {
      draft: 2,
      queued: 1,
      rendering: 3,
      pending_review: 4,
      rejected: 0,
      cancelled: 0,
      completed: 5,
      failed: 1,
    });
    renderPage();

    expect(screen.getByRole('button', { name: '全部 16' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '排队 1' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '待审片 4' })).toBeInTheDocument();
  });
});

describe('任务中心 · 分页', () => {
  it('多页时显示 Pager，翻页写 page', () => {
    h.list.current = listOf([summaryOf()], 13);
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

describe('任务中心 · 权限/文案/操作入口', () => {
  it('去审片受 review 权限控制；看成片仅在已有入库成片时出现', () => {
    h.list.current = listOf([
      summaryOf({
        id: 'o2',
        phase: 'completed',
        status: 'completed',
        pendingCount: 1,
        approvedCount: 2,
        firstApprovedLibraryAssetId: 'lib_9',
      }),
    ]);
    const view = renderPage();

    expect(screen.getByRole('button', { name: '去审片' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '看成片（2 条）' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '看成片（2 条）' }));
    expect(screen.getByText('成片弹窗:o2:工单甲')).toBeInTheDocument();
    expect(loc()).toBe('/mixcut/tasks');

    h.canReview.current = false;
    view.rerender(
      <MemoryRouter initialEntries={['/mixcut/tasks']}>
        <MixcutTaskCenterPage />
        <LocationProbe />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: '去审片' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '看成片（2 条）' })).toBeInTheDocument();
  });

  it('无操作 phase 的卡片 footer 用真实元数据补足高度（创建/完成/审片人）', () => {
    h.canReview.current = false;
    h.list.current = listOf([
      summaryOf({
        id: 'd1',
        phase: 'draft',
        status: 'draft',
        pendingCount: 0,
        createdAt: '2026-12-09T00:00:00Z',
      }),
      summaryOf({
        id: 'c1',
        phase: 'completed',
        status: 'completed',
        pendingCount: 0,
        finishedAt: '2026-12-12T00:00:00Z',
      }),
      summaryOf({
        id: 'p1',
        phase: 'pending_review',
        pendingCount: 1,
        reviewerName: '乙审片人',
      }),
    ]);
    renderPage();

    expect(screen.getByText(/创建于/)).toBeInTheDocument();
    expect(screen.getByText(/完成于/)).toBeInTheDocument();
    expect(screen.getByText('审片人：乙审片人')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '去审片' })).not.toBeInTheDocument();
  });

  it('失败卡显示 latestErrorCode 与查看详情提示（不新增 summary 字段）', () => {
    h.list.current = listOf([
      summaryOf({
        id: 'f1',
        phase: 'failed',
        status: 'failed',
        pendingCount: 0,
        error: 'ffmpeg 退出码 1',
        latestErrorCode: 'FFMPEG_FAILED',
      }),
    ]);
    renderPage();

    expect(screen.getByText(/FFMPEG_FAILED/)).toBeInTheDocument();
    expect(screen.getByText(/查看详情/)).toBeInTheDocument();
  });

  it('生成人/审片人缺失时给真实兜底文案', () => {
    h.list.current = listOf([
      summaryOf({
        id: 'o3',
        ownerId: 'u9',
        ownerName: null,
        reviewerId: 'u8',
        reviewerName: null,
      }),
    ]);
    renderPage();

    expect(screen.getByText(/生成人：未知用户/)).toBeInTheDocument();
    expect(screen.getByText(/审片人：未指派/)).toBeInTheDocument();
  });

  it('新建工单跳转到创建页', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '新建工单' }));
    expect(loc()).toBe('/mixcut/create');
  });
});
