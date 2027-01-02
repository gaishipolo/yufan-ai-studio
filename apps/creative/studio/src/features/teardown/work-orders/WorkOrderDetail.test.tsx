import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeliverableOut, WorkOrderOut } from '@/shared/api/schema';
import WorkOrderDetailPage from './WorkOrderDetail';

const spies = vi.hoisted(() => ({
  detail: { current: null as WorkOrderOut | null },
  updateOrder: vi.fn(),
  updateSegments: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
  deliverables: { current: [] as DeliverableOut[] },
  createDeliverable: vi.fn(),
  uploadDeliverable: vi.fn(),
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
  useWorkOrder: () => ({
    data: spies.detail.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useUpdateWorkOrder: () => ({ mutateAsync: spies.updateOrder, isPending: false }),
  useUpdateWorkOrderSegments: () => ({ mutateAsync: spies.updateSegments, isPending: false }),
  useDeliverables: () => ({
    data: {
      items: spies.deliverables.current,
      total: spies.deliverables.current.length,
      page: 1,
      pageSize: 20,
    },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCreateDeliverable: () => ({ mutateAsync: spies.createDeliverable, isPending: false }),
  useUploadDeliverableFile: () => ({
    mutateAsync: spies.uploadDeliverable,
    isPending: false,
  }),
  useWorkOrders: () => ({
    data: { items: [], total: 0 },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
}));
vi.mock('@/entities/library/ui/LibraryPicker', () => ({
  LibraryPicker: ({
    onConfirm,
    onClose,
  }: {
    onConfirm: (assets: { id: string; name: string }[]) => void;
    onClose: () => void;
  }) => (
    <div role="dialog" aria-label="素材选择器">
      <button
        type="button"
        onClick={() => onConfirm([{ id: 'asset-9', name: '通勤外套素材' }])}
      >
        确认选素材
      </button>
      <button type="button" onClick={onClose}>
        关闭素材
      </button>
    </div>
  ),
}));

function detail(over: Partial<WorkOrderOut> = {}): WorkOrderOut {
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
    qId: 'q-1',
    pId: 'p-1',
    ownerId: 'u-1',
    ownerName: '崔晓丹',
    dueAt: '2027-01-10',
    note: '按段备料',
    status: 'pending_dispatch',
    progress: { total: 3, pending: 2, inProgress: 1, delivered: 0, accepted: 0 },
    segments: [
      {
        id: 'seg-a',
        workOrderId: 'w-1',
        segmentKey: 'A',
        seq: 1,
        title: '开头钩子',
        content: '早上出门最怕外套一坐就皱。',
        visual: '起身起皱特写',
        subtitle: '一坐就皱？',
        method: 'live',
        assigneeId: '阿强',
        dueAt: '',
        effectiveDueAt: '2027-01-10',
        status: 'pending',
        libraryAssetId: '',
        materialId: '',
        note: '',
      },
      {
        id: 'seg-c',
        workOrderId: 'w-1',
        segmentKey: 'C',
        seq: 2,
        title: '卖点口播',
        content: '一件外套三套都能穿。',
        visual: '面料特写',
        subtitle: '三套都能穿',
        method: 'aigc',
        assigneeId: '阿柯',
        dueAt: '2027-01-11',
        effectiveDueAt: '2027-01-11',
        status: 'in_progress',
        libraryAssetId: '',
        materialId: '',
        note: '',
      },
      {
        id: 'seg-d',
        workOrderId: 'w-1',
        segmentKey: 'D',
        seq: 3,
        title: '活动 CTA',
        content: '通勤清单放下面，点开对照。',
        visual: '清单展示',
        subtitle: '见下方清单',
        method: 'existing',
        assigneeId: '阿杰',
        dueAt: '',
        effectiveDueAt: '2027-01-10',
        status: 'pending',
        libraryAssetId: 'asset-d',
        materialId: '',
        note: '',
      },
    ],
    createdAt: '2027-01-02T08:00:00Z',
    updatedAt: '2027-01-02T09:00:00Z',
    ...over,
  };
}

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions }}>
      <WorkOrderDetailPage workOrderId="w-1" />
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.detail.current = detail();
  spies.updateOrder.mockReset();
  spies.updateSegments.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.deliverables.current = [];
  spies.createDeliverable.mockReset();
  spies.uploadDeliverable.mockReset();
});

describe('制作单详情', () => {
  it('展示锁定版本、段位内容与沿用整单交期；保存整单状态/交期/备注', async () => {
    spies.updateOrder.mockResolvedValue(detail({ status: 'preparing' }));
    renderPage();
    expect(screen.getByText('通勤外套 · 按段脚本 · v2')).toBeInTheDocument();
    expect(screen.getByText('Q0001 已过')).toBeInTheDocument();
    expect(screen.getByText('P0001 已通过')).toBeInTheDocument();
    expect(screen.getByText('已验收 0/3 段')).toBeInTheDocument();
    expect(screen.getByText('早上出门最怕外套一坐就皱。')).toBeInTheDocument();
    expect(screen.getByText('一件外套三套都能穿。')).toBeInTheDocument();
    expect(screen.getByText('通勤清单放下面，点开对照。')).toBeInTheDocument();
    // A / D 段交期为空：显示沿用整单交期；C 段有独立交期不显示沿用
    expect(screen.getAllByText('沿用整单 2027-01-10').length).toBe(2);
    expect(screen.getByText('引用素材：asset-d')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('制作单状态'), {
      target: { value: 'preparing' },
    });
    fireEvent.change(screen.getByLabelText('整单交期'), {
      target: { value: '2027-01-12' },
    });
    fireEvent.change(screen.getByLabelText('制作单备注'), {
      target: { value: '改为周一提早备料' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存制作单' }));
    await waitFor(() =>
      expect(spies.updateOrder).toHaveBeenCalledWith({
        id: 'w-1',
        body: { status: 'preparing', dueAt: '2027-01-12', note: '改为周一提早备料' },
      }),
    );
    await waitFor(() => expect(spies.toast).toHaveBeenCalledWith('已保存制作单', 'success'));
  });

  it('编辑段位派发：改做法/执行人/交期/状态/备注，已有素材走资产库选择并保存', async () => {
    spies.updateSegments.mockResolvedValue(detail());
    renderPage();
    // A 段改为已有素材并去资产库选素材
    fireEvent.change(screen.getByLabelText('A 段做法'), { target: { value: 'existing' } });
    expect(screen.getByText('引用素材：未选择')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '选择已有素材' }));
    expect(screen.getByRole('dialog', { name: '素材选择器' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '确认选素材' }));
    expect(screen.getByText('引用素材：通勤外套素材')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('A 段执行人'), { target: { value: '阿杰' } });
    fireEvent.change(screen.getByLabelText('A 段交期'), { target: { value: '2027-01-11' } });
    fireEvent.change(screen.getByLabelText('A 段状态'), { target: { value: 'accepted' } });
    fireEvent.change(screen.getByLabelText('A 段备注'), { target: { value: '素材已验收' } });

    // D 段从已有素材改为剪辑混剪：清空原素材引用
    fireEvent.change(screen.getByLabelText('D 段做法'), { target: { value: 'edit' } });
    const dArticle = screen.getByRole('article', { name: 'D 段派发' });
    expect(dArticle).not.toHaveTextContent('引用素材');
    expect(screen.queryByText('引用素材：asset-d')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '保存派发' }));
    await waitFor(() => expect(spies.updateSegments).toHaveBeenCalledTimes(1));
    const vars = spies.updateSegments.mock.calls[0][0] as {
      id: string;
      body: {
        segments: {
          id: string;
          method: string;
          assigneeId: string;
          dueAt: string;
          status: string;
          libraryAssetId: string;
          note: string;
        }[];
      };
    };
    expect(vars.id).toBe('w-1');
    const a = vars.body.segments.find((item) => item.id === 'seg-a');
    expect(a).toMatchObject({
      method: 'existing',
      libraryAssetId: 'asset-9',
      assigneeId: '阿杰',
      dueAt: '2027-01-11',
      status: 'accepted',
      note: '素材已验收',
    });
    const d = vars.body.segments.find((item) => item.id === 'seg-d');
    expect(d).toMatchObject({ method: 'edit', libraryAssetId: '' });
    await waitFor(() => expect(spies.toast).toHaveBeenCalledWith('已保存段位派发', 'success'));
  });

  it('只读账号看不到保存按钮，输入全部禁用', () => {
    renderPage(['teardown:read', 'page:teardown-work-orders']);
    expect(
      screen.getByText('只读：当前账号没有制作单编辑权限（teardown:produce）。'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('整单交期')).toBeDisabled();
    expect(screen.getByLabelText('A 段做法')).toBeDisabled();
    expect(screen.queryByRole('button', { name: '保存制作单' })).toBeNull();
    expect(screen.queryByRole('button', { name: '保存派发' })).toBeNull();
    expect(screen.queryByRole('button', { name: '选择已有素材' })).toBeNull();
  });

  it('已取消制作单不能再修改', () => {
    spies.detail.current = detail({ status: 'cancelled' });
    renderPage();
    expect(screen.getByText('制作单已取消，不能再修改。')).toBeInTheDocument();
    expect(screen.getByLabelText('制作单状态')).toBeDisabled();
    expect(screen.queryByRole('button', { name: '保存制作单' })).toBeNull();
    expect(screen.queryByRole('button', { name: '保存派发' })).toBeNull();
  });

  it('返回列表', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '返回列表' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/work-orders');
  });

  it('本单成片列表与回填成片入口', () => {
    spies.deliverables.current = [
      {
        id: 'f-1',
        code: 'F0001',
        workOrderId: 'w-1',
        workOrderCode: 'W0001',
        scriptId: 's-1',
        scriptTitle: '通勤外套 · 按段脚本',
        versionId: 'v-2',
        versionNo: 2,
        actualMethod: 'mixcut',
        deliveredByName: '老大',
        deliveredAt: '2027-01-02T10:00:00Z',
        note: '第一版',
        createdAt: '2027-01-02T10:00:00Z',
        updatedAt: '2027-01-02T10:00:00Z',
      },
    ];
    renderPage();
    expect(screen.getByText('本单成片')).toBeInTheDocument();
    expect(screen.getByText('1 条')).toBeInTheDocument();
    const row = screen.getByRole('button', { name: /F0001/ });
    expect(row).toHaveTextContent('F0001');
    expect(row).toHaveTextContent('剪辑混剪');
    expect(row).toHaveTextContent('第一版');
    fireEvent.click(screen.getByRole('button', { name: /F0001/ }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/deliverables/f-1');
    fireEvent.click(screen.getByRole('button', { name: '回填成片' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('回填成片');
  });
});
