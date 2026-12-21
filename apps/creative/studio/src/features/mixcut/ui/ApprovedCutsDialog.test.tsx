import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutCutOut } from '@/shared/api/schema';
import { ApprovedCutsDialog } from './ApprovedCutsDialog';

const h = vi.hoisted(() => ({
  order: {
    current: null as {
      data?: { cuts: MixcutCutOut[] };
      isPending: boolean;
      isError: boolean;
      isFetching: boolean;
      error: Error | null;
      refetch: () => void;
    } | null,
  },
  orderIdArg: { current: null as string | null },
}));

vi.mock('@app/entities/mixcut/api/task', () => ({
  useMixcutOrder: (orderId: string | null) => {
    h.orderIdArg.current = orderId;
    return (
      h.order.current ?? {
        data: undefined,
        isPending: false,
        isError: false,
        isFetching: false,
        error: null,
        refetch: vi.fn(),
      }
    );
  },
}));

vi.mock('./RenderVideo', () => ({
  RenderVideo: ({ cutId }: { cutId?: string | null }) => <div>播放:{cutId}</div>,
}));

const CUTS: MixcutCutOut[] = [
  {
    id: 'c1',
    index: 0,
    status: 'approved',
    picks: [],
    render: { id: 'r1', attempt: 1, status: 'succeeded', progress: 100, libraryAssetId: 'l1' },
  },
  {
    id: 'c2',
    index: 2,
    status: 'approved',
    picks: [],
    render: { id: 'r2', attempt: 1, status: 'succeeded', progress: 100, libraryAssetId: 'l2' },
  },
  {
    id: 'c3',
    index: 3,
    status: 'pending_review',
    picks: [],
    render: { id: 'r3', attempt: 1, status: 'succeeded', progress: 100, videoUrl: '/video' },
  },
];

beforeEach(() => {
  h.order.current = null;
  h.orderIdArg.current = null;
});

describe('已通过成片弹窗', () => {
  it('只列已通过成片；默认聚焦 initialCutId，点“第 1 条”切换播放', () => {
    render(
      <ApprovedCutsDialog
        open
        orderId="o1"
        orderTitle="工单甲"
        cuts={CUTS}
        initialCutId="c2"
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText('查看成片 · 工单甲')).toBeInTheDocument();
    expect(screen.getByText('播放:c2')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '第 4 条' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '第 1 条' }));
    expect(screen.getByText('播放:c1')).toBeInTheDocument();
  });

  it('没有传 cuts 时按 orderId 拉详情并列出已通过成片', () => {
    h.order.current = {
      data: { cuts: CUTS },
      isPending: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<ApprovedCutsDialog open orderId="o9" onClose={vi.fn()} />);

    expect(h.orderIdArg.current).toBe('o9');
    expect(screen.getByText('播放:c1')).toBeInTheDocument();
  });

  it('没有已通过成片给明确空态', () => {
    render(
      <ApprovedCutsDialog open orderId="o1" cuts={[CUTS[2]!]} onClose={vi.fn()} />,
    );

    expect(screen.getByText('这张工单还没有已通过的成片')).toBeInTheDocument();
  });
});
