import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeliverableOut, WorkOrderSummaryOut } from '@/shared/api/schema';
import DeliverablesPage from './DeliverablesPage';

const spies = vi.hoisted(() => ({
  items: { current: [] as DeliverableOut[] },
  deliverablesParams: { current: {} as Record<string, unknown> },
  orders: { current: [] as WorkOrderSummaryOut[] },
  navigate: vi.fn(),
  toast: vi.fn(),
  create: vi.fn(),
  upload: vi.fn(),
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
  useDeliverables: (params: Record<string, unknown>) => {
    spies.deliverablesParams.current = params;
    return {
      data: {
        items: spies.items.current,
        total: spies.items.current.length,
        page: 1,
        pageSize: 20,
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useWorkOrders: () => ({
    data: { items: spies.orders.current, total: spies.orders.current.length },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCreateDeliverable: () => ({ mutateAsync: spies.create, isPending: false }),
  useUploadDeliverableFile: () => ({ mutateAsync: spies.upload, isPending: false }),
}));

function deliverable(over: Partial<DeliverableOut> = {}): DeliverableOut {
  return {
    id: 'f-1',
    code: 'F0001',
    workOrderId: 'w-1',
    workOrderCode: 'W0001',
    scriptId: 's-1',
    scriptTitle: '通勤外套 · 按段脚本',
    versionId: 'v-2',
    versionNo: 2,
    frameworkCode: 'A+C+D',
    linkUrl: 'https://example.com/f1',
    storageKey: 'teardown/deliverables/f1.mp4',
    fileName: 'final.mp4',
    actualMethod: 'mixcut',
    durationSec: 31.5,
    deliveredBy: 'u-1',
    deliveredByName: '老大',
    deliveredAt: '2027-01-02T10:00:00Z',
    note: '第一版',
    createdAt: '2027-01-02T10:00:00Z',
    updatedAt: '2027-01-02T10:00:00Z',
    ...over,
  };
}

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

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions }}>
      <DeliverablesPage />
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.items.current = [];
  spies.orders.current = [];
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.create.mockReset();
  spies.upload.mockReset();
});

describe('成片列表', () => {
  it('展示成片条目与交付信息，点击进入详情', () => {
    spies.items.current = [deliverable()];
    renderPage();
    expect(screen.getByRole('heading', { name: '成片' })).toBeInTheDocument();
    const row = screen.getByRole('button', { name: 'F0001 通勤外套 · 按段脚本' });
    expect(row).toHaveTextContent('剪辑混剪');
    expect(row).toHaveTextContent('通勤外套 · 按段脚本 · v2');
    expect(row).toHaveTextContent('W0001');
    expect(row).toHaveTextContent('31.5 秒');
    expect(row).toHaveTextContent('已填链接');
    expect(row).toHaveTextContent('已传文件 final.mp4');
    expect(row).toHaveTextContent('老大 回填');
    expect(row).toHaveTextContent('第一版');
    fireEvent.click(row);
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/deliverables/f-1');
  });

  it('没有成片回填权限时按钮禁用且空态不提供入口', () => {
    renderPage(['teardown:read', 'page:teardown-deliverables']);
    expect(screen.getByText('还没有成片')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '回填成片' })).toBeDisabled();
  });

  it('回填成片：校验必填，上传文件后创建并进入详情', async () => {
    spies.orders.current = [
      order(),
      order({ id: 'w-2', code: 'W0002', status: 'cancelled', scriptTitle: '已取消单' }),
    ];
    spies.upload.mockResolvedValue({
      storageKey: 'teardown/deliverables/f-new.mp4',
      fileName: 'final.mp4',
      sizeBytes: 5,
    });
    spies.create.mockResolvedValue({ id: 'f-new', code: 'F0002' });
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: '回填成片' })[0]);
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('回填成片');
    expect(within(dialog).getByRole('option', { name: /W0001/ })).toBeInTheDocument();
    expect(within(dialog).queryByRole('option', { name: /W0002/ })).toBeNull();

    fireEvent.click(within(dialog).getByRole('button', { name: '回填成片' }));
    expect(screen.getByRole('alert')).toHaveTextContent('请选择制作单');
    expect(spies.create).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText(/所属制作单/), {
      target: { value: 'w-1' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: '回填成片' }));
    expect(screen.getByRole('alert')).toHaveTextContent('成片链接和上传文件至少填一个');

    const file = new File(['video'], 'final.mp4', { type: 'video/mp4' });
    fireEvent.change(within(dialog).getByLabelText('成片链接'), {
      target: { value: 'https://example.com/final' },
    });
    fireEvent.change(within(dialog).getByLabelText('上传成片文件'), {
      target: { files: [file] },
    });
    expect(within(dialog).getByText('已选：final.mp4')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/实际做法/), {
      target: { value: 'aigc' },
    });
    fireEvent.change(within(dialog).getByLabelText('成片时长（秒）'), {
      target: { value: '31.5' },
    });
    fireEvent.change(within(dialog).getByLabelText('成片备注'), {
      target: { value: '第一版交付' },
    });

    fireEvent.click(within(dialog).getByRole('button', { name: '回填成片' }));
    await waitFor(() => expect(spies.upload).toHaveBeenCalledWith(file));
    await waitFor(() =>
      expect(spies.create).toHaveBeenCalledWith({
        workOrderId: 'w-1',
        linkUrl: 'https://example.com/final',
        storageKey: 'teardown/deliverables/f-new.mp4',
        fileName: 'final.mp4',
        actualMethod: 'aigc',
        durationSec: 31.5,
        note: '第一版交付',
      }),
    );
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('已回填成片 F0002', 'success'),
    );
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/deliverables/f-new');
  });

  it('回填失败时把错误留在弹窗里且不跳转', async () => {
    spies.orders.current = [order()];
    spies.create.mockRejectedValue(new Error('制作单已取消，不能回填成片'));
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: '回填成片' })[0]);
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText(/所属制作单/), {
      target: { value: 'w-1' },
    });
    fireEvent.change(within(dialog).getByLabelText('成片链接'), {
      target: { value: 'https://example.com/fail' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: '回填成片' }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('制作单已取消，不能回填成片'),
    );
    expect(spies.navigate).not.toHaveBeenCalled();
  });
});
