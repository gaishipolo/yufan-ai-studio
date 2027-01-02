import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  ReviewOrderDetailOut,
  ReviewOrderSummaryOut,
} from '@/shared/api/schema';
import ReviewsPage from './ReviewsPage';

const spies = vi.hoisted(() => ({
  reviewId: { current: '' as string },
  queueParams: { current: {} as Record<string, unknown> },
  orders: { current: [] as ReviewOrderSummaryOut[] },
  counts: {
    current: { total: 0, pending: 0, recheck: 0, returned: 0, approved: 0 },
  },
  detail: { current: null as ReviewOrderDetailOut | null },
  navigate: vi.fn(),
  toast: vi.fn(),
  claim: vi.fn(),
  updateGates: vi.fn(),
  addComment: vi.fn(),
  deleteComment: vi.fn(),
  decide: vi.fn(),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return {
    ...actual,
    useNavigate: () => spies.navigate,
    useParams: () => ({ reviewId: spies.reviewId.current || undefined }),
  };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useReviewOrders: (params: Record<string, unknown>) => {
    spies.queueParams.current = params;
    return {
      data: {
        items: spies.orders.current,
        total: spies.orders.current.length,
        page: 1,
        pageSize: 30,
        counts: spies.counts.current,
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useReviewOrder: () => ({
    data: spies.detail.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useClaimReviewOrder: () => ({ mutateAsync: spies.claim, isPending: false }),
  useUpdateReviewGates: () => ({ mutateAsync: spies.updateGates, isPending: false }),
  useAddReviewComment: () => ({ mutateAsync: spies.addComment, isPending: false }),
  useDeleteReviewComment: () => ({ mutateAsync: spies.deleteComment, isPending: false }),
  useDecideReviewOrder: () => ({ mutateAsync: spies.decide, isPending: false }),
}));

function summary(over: Partial<ReviewOrderSummaryOut> = {}): ReviewOrderSummaryOut {
  return {
    id: 'p-1',
    code: 'P0001',
    scriptId: 's-1',
    scriptTitle: '通勤外套 · 按段脚本',
    versionId: 'v-2',
    versionNo: 2,
    qId: 'q-1',
    qCode: 'Q0001',
    frameworkCode: 'A+C',
    roundNo: 1,
    status: 'pending',
    assigneeId: '',
    assigneeName: '',
    submittedBy: 'u-1',
    submittedByName: '崔晓丹',
    submittedAt: '2027-01-02T08:00:00Z',
    summaryNote: '',
    commentCount: 0,
    createdAt: '2027-01-02T08:00:00Z',
    updatedAt: '2027-01-02T08:00:00Z',
    ...over,
  };
}

function detail(over: Partial<ReviewOrderDetailOut> = {}): ReviewOrderDetailOut {
  const base = summary();
  return {
    ...base,
    gates: { caseVideo: false, framework: false, script: false },
    checklist: {
      caseValid: false,
      originalOk: false,
      frameworkMatch: false,
      audienceMatch: false,
      hook3s: false,
      ctaProduct: false,
    },
    version: {
      id: 'v-2',
      scriptId: 's-1',
      versionNo: 2,
      segments: [
        {
          key: 'A',
          benchmark: [
            {
              reportId: 'rep-1',
              itemId: 'it-1',
              segmentIndex: 0,
              label: '场景钩子',
              itemTitle: '通勤外套',
              startSec: 0,
              endSec: 4,
              excerpt: '一坐下就皱',
            },
          ],
          content: '早上出门最怕外套一坐就皱。',
          visual: '起身起皱特写',
          subtitle: '一坐就皱？',
          assign: { mode: 'live', assigneeId: null },
        },
        {
          key: 'C',
          benchmark: [],
          content: '一件外套三套都能穿。',
          visual: '面料特写',
          subtitle: '三套都能穿',
          assign: { mode: '', assigneeId: null },
        },
      ],
      createdAt: '2027-01-02T08:00:00Z',
    },
    comments: [],
    history: [base],
    ...over,
  };
}

function renderPage(
  permissions: string[] = ['*'],
  subjectId = 'u-1',
) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: subjectId, permissions }}>
      <MemoryRouter>
        <ReviewsPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.reviewId.current = '';
  spies.queueParams.current = {};
  spies.orders.current = [];
  spies.counts.current = { total: 0, pending: 0, recheck: 0, returned: 0, approved: 0 };
  spies.detail.current = null;
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.claim.mockReset();
  spies.updateGates.mockReset();
  spies.addComment.mockReset();
  spies.deleteComment.mockReset();
  spies.decide.mockReset();
});

describe('审稿台', () => {
  it('队列：展示审稿单并支持全部/待审/复审切换，点条目进入详情', () => {
    spies.orders.current = [
      summary(),
      summary({
        id: 'p-2',
        code: 'P0002',
        status: 'recheck',
        roundNo: 2,
        versionNo: 3,
        assigneeName: '张敏',
      }),
    ];
    spies.counts.current = { total: 2, pending: 1, recheck: 1, returned: 0, approved: 0 };
    renderPage();
    expect(screen.getByRole('heading', { name: '审稿台' })).toBeInTheDocument();
    expect(screen.getByText('审稿队列')).toBeInTheDocument();
    expect(screen.getByText('2 条')).toBeInTheDocument();
    const p1 = screen.getByRole('button', { name: /P0001 通勤外套 · 按段脚本/ });
    expect(p1).toHaveTextContent('待审');
    expect(p1).toHaveTextContent('第 1 轮');
    expect(p1).toHaveTextContent('Q0001 ✓');
    expect(p1).toHaveTextContent('未认领');
    const p2 = screen.getByRole('button', { name: /P0002 通勤外套 · 按段脚本/ });
    expect(p2).toHaveTextContent('复审中');
    expect(p2).toHaveTextContent('审稿人：张敏');
    expect(screen.queryByText('还没有审稿单')).toBeNull();

    fireEvent.click(p1);
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/reviews/p-1');

    fireEvent.click(screen.getByRole('button', { name: /复审 1/ }));
    expect(spies.queueParams.current).toMatchObject({ only: 'recheck', page: 1 });
    fireEvent.click(screen.getByRole('button', { name: /待审 1/ }));
    expect(spies.queueParams.current).toMatchObject({ only: 'pending', page: 1 });
    expect(screen.getByRole('button', { name: /全部 2/ })).toBeInTheDocument();
  });

  it('队列为空时显示空态', () => {
    renderPage();
    expect(screen.getByText('还没有审稿单')).toBeInTheDocument();
  });

  it('详情（未认领）：展示三关/检查单/按段脚本/对标；可认领，勾选保存，添加与删除批注', async () => {
    spies.reviewId.current = 'p-1';
    spies.orders.current = [summary()];
    spies.detail.current = detail({
      comments: [
        {
          id: 'c-old',
          reviewId: 'p-1',
          versionId: 'v-2',
          segmentKey: 'A',
          field: 'voiceover',
          issue: '开头可以更具体',
          suggestion: '补充场景',
          authorId: 'u-1',
          authorName: '老大',
          createdAt: '2027-01-02T08:30:00Z',
        },
      ],
    });
    spies.claim.mockResolvedValue(detail({ status: 'in_review', assigneeId: 'u-1', assigneeName: '老大' }));
    spies.updateGates.mockResolvedValue(detail());
    spies.addComment.mockResolvedValue(detail());
    spies.deleteComment.mockResolvedValue(detail({ comments: [] }));
    renderPage();

    expect(
      screen.getByRole('heading', { name: '通勤外套 · 按段脚本 · v2' }),
    ).toBeInTheDocument();
    expect(screen.getAllByText('P0001').length).toBeGreaterThan(0);
    expect(screen.getByText('Q0001 已过')).toBeInTheDocument();
    expect(screen.getByText('0/3 关 · 0/6 项')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '认领审稿' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '通过并冻结 v2' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '退回修改' })).toBeEnabled();

    // 按段只读脚本与对标
    expect(screen.getByText('场景钩子')).toBeInTheDocument();
    expect(screen.getByText('00:00–00:04')).toBeInTheDocument();
    expect(screen.getByText('一坐下就皱')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '查看拆解报告' })).toHaveAttribute(
      'href',
      '/teardown/items/it-1',
    );
    expect(screen.getByText('早上出门最怕外套一坐就皱。')).toBeInTheDocument();
    expect(screen.getByText('一件外套三套都能穿。')).toBeInTheDocument();
    expect(screen.getByText('问题：开头可以更具体')).toBeInTheDocument();

    // 认领
    fireEvent.click(screen.getByRole('button', { name: '认领审稿' }));
    await waitFor(() => expect(spies.claim).toHaveBeenCalledWith('p-1'));

    // 三关 / 检查单勾选
    fireEvent.click(screen.getByLabelText('过案例视频'));
    await waitFor(() =>
      expect(spies.updateGates).toHaveBeenCalledWith({
        id: 'p-1',
        body: { gates: { caseVideo: true } },
      }),
    );
    fireEvent.click(screen.getByLabelText('案例引用成立'));
    await waitFor(() =>
      expect(spies.updateGates).toHaveBeenCalledWith({
        id: 'p-1',
        body: { checklist: { caseValid: true } },
      }),
    );

    // 删除自己的批注
    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    await waitFor(() =>
      expect(spies.deleteComment).toHaveBeenCalledWith({ id: 'p-1', commentId: 'c-old' }),
    );

    // 添加批注：空问题拦截；段+字段批注；案例关不带段位
    fireEvent.click(screen.getByRole('button', { name: '添加批注' }));
    expect(screen.getByText('请填写批注问题')).toBeInTheDocument();
    expect(spies.addComment).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('批注字段'), { target: { value: 'visual' } });
    fireEvent.change(screen.getByLabelText('批注段位'), { target: { value: 'C' } });
    fireEvent.change(screen.getByLabelText(/^问题/), { target: { value: '画面信息不足' } });
    fireEvent.change(screen.getByLabelText('建议改法'), { target: { value: '延长平铺镜头' } });
    fireEvent.click(screen.getByRole('button', { name: '添加批注' }));
    await waitFor(() =>
      expect(spies.addComment).toHaveBeenCalledWith({
        id: 'p-1',
        body: {
          segmentKey: 'C',
          field: 'visual',
          issue: '画面信息不足',
          suggestion: '延长平铺镜头',
        },
      }),
    );

    fireEvent.change(screen.getByLabelText('批注字段'), { target: { value: 'framework' } });
    expect(screen.getByLabelText('批注段位')).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^问题/), { target: { value: '框架缺转折' } });
    fireEvent.click(screen.getByRole('button', { name: '添加批注' }));
    await waitFor(() =>
      expect(spies.addComment).toHaveBeenLastCalledWith({
        id: 'p-1',
        body: {
          segmentKey: '',
          field: 'framework',
          issue: '框架缺转折',
          suggestion: '',
        },
      }),
    );
  });

  it('详情（只读）：无审稿权限或已被他人认领时不可操作', () => {
    spies.reviewId.current = 'p-1';
    spies.orders.current = [summary()];
    spies.detail.current = detail();
    const { unmount } = renderPage(['teardown:read', 'page:teardown-reviews']);
    expect(screen.getByText('只读：当前账号没有审稿权限（teardown:review）。')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '认领审稿' })).toBeNull();
    expect(screen.queryByRole('button', { name: '添加批注' })).toBeNull();
    expect(screen.getByLabelText('过案例视频')).toBeDisabled();
    unmount();

    spies.detail.current = detail({
      status: 'in_review',
      assigneeId: 'u-2',
      assigneeName: '张敏',
    });
    renderPage(['teardown:read', 'teardown:review', 'page:teardown-reviews']);
    expect(screen.getByText('该审稿单已由 张敏 认领，当前只读。')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '认领审稿' })).toBeNull();
    expect(screen.getByLabelText('过案例视频')).toBeDisabled();
    expect(screen.queryByRole('button', { name: /通过并冻结/ })).toBeNull();
  });

  it('通过流程：三关与检查单全绿且有段+字段批注时可打开确认弹窗并提交', async () => {
    spies.reviewId.current = 'p-1';
    spies.orders.current = [summary({ status: 'in_review', assigneeId: 'u-1', assigneeName: '老大' })];
    spies.detail.current = detail({
      status: 'in_review',
      assigneeId: 'u-1',
      assigneeName: '老大',
      gates: { caseVideo: true, framework: true, script: true },
      checklist: {
        caseValid: true,
        originalOk: true,
        frameworkMatch: true,
        audienceMatch: true,
        hook3s: true,
        ctaProduct: true,
      },
      comments: [
        {
          id: 'c-1',
          reviewId: 'p-1',
          versionId: 'v-2',
          segmentKey: 'C',
          field: 'voiceover',
          issue: '卖点不聚焦',
          suggestion: '写具体场合',
          authorId: 'u-1',
          authorName: '老大',
          createdAt: '2027-01-02T09:00:00Z',
        },
      ],
    });
    spies.decide.mockResolvedValue(detail({ status: 'approved', summaryNote: '内容通过' }));
    renderPage();
    expect(screen.getByText('3/3 关 · 6/6 项')).toBeInTheDocument();
    const approve = screen.getByRole('button', { name: '通过并冻结 v2' });
    expect(approve).toBeEnabled();
    fireEvent.click(approve);
    expect(screen.getByRole('dialog')).toHaveTextContent('通过并冻结 v2');
    fireEvent.change(screen.getByLabelText('审稿备注'), { target: { value: '内容通过' } });
    fireEvent.click(screen.getByRole('button', { name: '确认通过并冻结' }));
    await waitFor(() =>
      expect(spies.decide).toHaveBeenCalledWith({
        id: 'p-1',
        body: { decision: 'approved', summaryNote: '内容通过' },
      }),
    );
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('审稿通过，v2 已冻结', 'success'),
    );
  });

  it('退回流程：有段+字段批注才能退回；确认弹窗带备注提交', async () => {
    spies.reviewId.current = 'p-1';
    spies.orders.current = [summary({ status: 'in_review', assigneeId: 'u-1', assigneeName: '老大' })];
    spies.detail.current = detail({
      status: 'in_review',
      assigneeId: 'u-1',
      assigneeName: '老大',
      gates: { caseVideo: true, framework: false, script: false },
      comments: [
        {
          id: 'c-1',
          reviewId: 'p-1',
          versionId: 'v-2',
          segmentKey: 'C',
          field: 'voiceover',
          issue: '卖点不聚焦',
          suggestion: '写具体场合',
          authorId: 'u-1',
          authorName: '老大',
          createdAt: '2027-01-02T09:00:00Z',
        },
      ],
    });
    spies.decide.mockResolvedValue(detail({ status: 'returned', summaryNote: '请按批注修改' }));
    renderPage();
    const reject = screen.getByRole('button', { name: '退回修改' });
    expect(reject).toBeEnabled();
    fireEvent.click(reject);
    expect(screen.getByRole('dialog')).toHaveTextContent('退回修改 P0001');
    fireEvent.change(screen.getByLabelText('审稿备注'), { target: { value: '请按批注修改' } });
    fireEvent.click(screen.getByRole('button', { name: '确认退回' }));
    await waitFor(() =>
      expect(spies.decide).toHaveBeenCalledWith({
        id: 'p-1',
        body: { decision: 'returned', summaryNote: '请按批注修改' },
      }),
    );
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('已退回修改 P0001', 'success'),
    );
  });

  it('已结束审稿单：通过/退回后展示状态提示且不再显示操作区；审稿记录可切换轮次', () => {
    spies.reviewId.current = 'p-1';
    spies.orders.current = [summary({ status: 'approved', summaryNote: '内容通过' })];
    spies.detail.current = detail({
      status: 'approved',
      summaryNote: '内容通过',
      history: [
        summary({ status: 'approved', summaryNote: '内容通过' }),
        summary({
          id: 'p-0',
          code: 'P0000',
          roundNo: 1,
          status: 'returned',
          summaryNote: '首轮退回',
        }),
      ],
    });
    const { unmount } = renderPage();
    expect(screen.getByText(/已通过，v2 已冻结为审稿通过版/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /通过并冻结/ })).toBeNull();
    expect(screen.queryByRole('button', { name: '退回修改' })).toBeNull();
    expect(screen.queryByRole('button', { name: '添加批注' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /P0000/ }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/reviews/p-0');
    unmount();

    spies.detail.current = detail({ status: 'returned', summaryNote: '请按批注修改' });
    renderPage();
    expect(screen.getByText(/已退回修改，等待编导改稿/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '退回修改' })).toBeNull();
  });

  it('队列处理完当前页最后一条后页码回退到有效页，不显示假空态', async () => {
    spies.orders.current = Array.from({ length: 31 }, (_, index) =>
      summary({
        id: `p-${index}`,
        code: `P${String(index + 1).padStart(4, '0')}`,
      }),
    );
    spies.counts.current = { total: 31, pending: 31, recheck: 0, returned: 0, approved: 0 };
    const tree = () => (
      <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions: ['*'] }}>
        <MemoryRouter>
          <ReviewsPage />
        </MemoryRouter>
      </AccessProvider>
    );
    const { rerender } = render(tree());
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    expect(spies.queueParams.current).toMatchObject({ page: 2 });

    // 模拟该页最后一条被处理后：总数降到 0，当前仍停在 page=2
    spies.orders.current = [];
    spies.counts.current = { total: 0, pending: 0, recheck: 0, returned: 0, approved: 0 };
    rerender(tree());
    await waitFor(() => expect(spies.queueParams.current).toMatchObject({ page: 1 }));
  });
});
