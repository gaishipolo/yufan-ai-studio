import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  WorkOrderEligibleVersionOut,
  WorkOrderSummaryOut,
} from '@/shared/api/schema';
import WorkOrdersPage from './WorkOrdersPage';

const spies = vi.hoisted(() => ({
  params: { current: {} as Record<string, unknown> },
  orders: { current: [] as WorkOrderSummaryOut[] },
  eligible: { current: [] as WorkOrderEligibleVersionOut[] },
  eligibleLoading: { current: false },
  createMutateAsync: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => spies.navigate };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useWorkOrders: (params: Record<string, unknown>) => {
    spies.params.current = params;
    return {
      data: {
        items: spies.orders.current,
        total: spies.orders.current.length,
        page: 1,
        pageSize: 20,
        counts: {
          total: spies.orders.current.length,
          pendingDispatch: 1,
          preparing: 0,
          waitingMaterial: 0,
          rework: 0,
          delivered: 0,
          cancelled: 0,
        },
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useEligibleVersions: () => ({
    data: spies.eligible.current,
    isLoading: spies.eligibleLoading.current,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCreateWorkOrder: () => ({ mutateAsync: spies.createMutateAsync, isPending: false }),
}));

function order(over: Partial<WorkOrderSummaryOut> = {}): WorkOrderSummaryOut {
  return {
    id: 'w-1',
    code: 'W0001',
    scriptId: 's-1',
    scriptTitle: '通勤外套 · 按段脚本',
    versionId: 'v-2',
    versionNo: 2,
    frameworkCode: 'A+C+D',
    qCode: 'Q0001',
    pCode: 'P0001',
    ownerId: 'u-1',
    ownerName: '崔晓丹',
    dueAt: '2027-01-10',
    note: '',
    status: 'pending_dispatch',
    progress: { total: 3, pending: 2, inProgress: 0, delivered: 0, accepted: 1 },
    createdAt: '2027-01-02T08:00:00Z',
    updatedAt: '2027-01-02T09:00:00Z',
    ...over,
  };
}

function eligible(over: Partial<WorkOrderEligibleVersionOut> = {}): WorkOrderEligibleVersionOut {
  return {
    scriptId: 's-1',
    scriptTitle: '通勤外套 · 按段脚本',
    versionId: 'v-2',
    versionNo: 2,
    frameworkCode: 'A+C+D',
    qId: 'q-1',
    qCode: 'Q0001',
    pId: 'p-1',
    pCode: 'P0001',
    ownerId: 'u-1',
    ownerName: '崔晓丹',
    segmentKeys: ['A', 'C', 'D'],
    ...over,
  };
}

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions }}>
      <MemoryRouter>
        <WorkOrdersPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.params.current = {};
  spies.orders.current = [];
  spies.eligible.current = [];
  spies.eligibleLoading.current = false;
  spies.createMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
});

describe('制作单列表', () => {
  it('展示制作单、进度与绑定信息；筛选状态并进入详情', () => {
    spies.orders.current = [
      order(),
      order({ id: 'w-2', code: 'W0002', status: 'delivered', scriptTitle: '露营外套' }),
    ];
    renderPage();
    expect(screen.getByRole('heading', { name: '制作单' })).toBeInTheDocument();
    const first = screen.getByRole('button', { name: /W0001 通勤外套 · 按段脚本/ });
    expect(first).toHaveTextContent('待派发');
    expect(first).toHaveTextContent('已验收 1/3 段');
    expect(first).toHaveTextContent('Q0001 已过');
    expect(first).toHaveTextContent('P0001 已通过');
    expect(first).toHaveTextContent('交期 2027-01-10');
    expect(first).toHaveTextContent('崔晓丹');
    fireEvent.click(first);
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/work-orders/w-1');

    fireEvent.change(screen.getByLabelText('状态筛选'), { target: { value: 'delivered' } });
    expect(spies.params.current).toMatchObject({ status: 'delivered', page: 1 });
  });

  it('没有制作单权限时不能新建', () => {
    renderPage(['teardown:read', 'page:teardown-work-orders']);
    expect(screen.getByText('还没有制作单')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '新建制作单' })).toBeDisabled();
  });

  it('新建制作单：选择可下单版本、交期和备注后创建并跳转详情', async () => {
    spies.eligible.current = [
      eligible(),
      eligible({
        scriptId: 's-2',
        scriptTitle: '周末露营',
        versionId: 'v-8',
        versionNo: 8,
        frameworkCode: 'A+B+D',
        segmentKeys: ['A', 'B', 'D'],
      }),
    ];
    spies.createMutateAsync.mockResolvedValue({ id: 'w-new', code: 'W0009' });
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: '新建制作单' })[0]);
    expect(screen.getByRole('dialog')).toHaveTextContent('新建制作单');
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('通勤外套 · 按段脚本 · v2');
    expect(dialog).toHaveTextContent('Q0001 已过');
    expect(dialog).toHaveTextContent('P0001 已过');

    fireEvent.click(screen.getByRole('button', { name: '创建制作单' }));
    expect(screen.getByText('请选择要下单的版本')).toBeInTheDocument();
    expect(spies.createMutateAsync).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '选择 通勤外套 · 按段脚本 v2' }));
    fireEvent.change(screen.getByLabelText('整单交期'), { target: { value: '2027-01-15' } });
    fireEvent.change(screen.getByLabelText('备注'), { target: { value: '先备 A 段' } });
    fireEvent.click(screen.getByRole('button', { name: '创建制作单' }));
    await waitFor(() =>
      expect(spies.createMutateAsync).toHaveBeenCalledWith({
        versionId: 'v-2',
        dueAt: '2027-01-15',
        note: '先备 A 段',
      }),
    );
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('已创建制作单 W0009', 'success'),
    );
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/work-orders/w-new');
  });

  it('暂无可下单版本时显示空态且创建按钮禁用', () => {
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: '新建制作单' })[0]);
    expect(screen.getByText(/暂无可下单版本/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '创建制作单' })).toBeDisabled();
  });
});
