import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  CardSubmissionOut,
  ComplianceCheckOut,
  ContentScriptDetailOut,
  ContentScriptVersionOut,
  ReviewOrderDetailOut,
  ReviewOrderSummaryOut,
} from '@/shared/api/schema';
import ContentScriptDeskPage from './ContentScriptDeskPage';

const spies = vi.hoisted(() => ({
  detail: { current: null as ContentScriptDetailOut | null },
  versions: { current: {} as Record<string, ContentScriptVersionOut | undefined> },
  saveMutateAsync: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
  libraryItems: { current: [] as unknown[] },
  report: { current: undefined as unknown },
  checkMutateAsync: vi.fn(),
  submissions: { current: [] as CardSubmissionOut[] },
  createSubmissionMutateAsync: vi.fn(),
  reviewOrders: { current: [] as ReviewOrderSummaryOut[] },
  reviewDetail: { current: null as ReviewOrderDetailOut | null },
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return {
    ...actual,
    useNavigate: () => spies.navigate,
    useParams: () => ({ scriptId: 's-1' }),
  };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useContentScript: () => ({
    data: spies.detail.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useContentScriptVersion: (_scriptId: string, versionId: string) => ({
    data: versionId ? spies.versions.current[versionId] : undefined,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useSaveContentScriptVersion: () => ({
    mutateAsync: spies.saveMutateAsync,
    isPending: false,
  }),
  useCreativeLibrary: () => ({
    data: { items: spies.libraryItems.current },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReport: () => ({
    data: spies.report.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useRunComplianceCheck: () => ({
    mutateAsync: spies.checkMutateAsync,
    isPending: false,
  }),
  useCardSubmissions: () => ({
    data: {
      items: spies.submissions.current,
      total: spies.submissions.current.length,
      page: 1,
      pageSize: 10,
      counts: {
        total: spies.submissions.current.length,
        submitted: spies.submissions.current.filter((item) => item.status === 'submitted').length,
        approved: spies.submissions.current.filter((item) => item.status === 'approved').length,
        rejected: spies.submissions.current.filter((item) => item.status === 'rejected').length,
      },
    },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCreateCardSubmission: () => ({
    mutateAsync: spies.createSubmissionMutateAsync,
    isPending: false,
  }),
  useReviewOrders: () => ({
    data: {
      items: spies.reviewOrders.current,
      total: spies.reviewOrders.current.length,
      page: 1,
      pageSize: 5,
      counts: {
        total: spies.reviewOrders.current.length,
        pending: 0,
        recheck: 0,
        returned: 0,
        approved: 0,
      },
    },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReviewOrder: () => ({
    data: spies.reviewDetail.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

const CLEAN_CHECK: ComplianceCheckOut = {
  id: '',
  scriptId: 's-1',
  versionId: 'v-2',
  trigger: 'realtime',
  passed: true,
  high: 0,
  medium: 0,
  low: 0,
  ruleCount: 8,
  hits: [],
  createdBy: 'u-1',
  createdAt: '2027-01-02T08:00:00Z',
};

const V1: ContentScriptVersionOut = {
  id: 'v-1',
  scriptId: 's-1',
  versionNo: 1,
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
      content: '旧开头',
      visual: '起皱特写',
      subtitle: '一坐就皱？',
      assign: { mode: 'live', assigneeId: null },
    },
  ],
  createdAt: '2027-01-01T00:00:00Z',
};

const V2: ContentScriptVersionOut = {
  ...V1,
  id: 'v-2',
  versionNo: 2,
  segments: [
    {
      ...V1.segments![0],
      content: '新开头',
    },
  ],
};

function detail(): ContentScriptDetailOut {
  return {
    id: 's-1',
    title: '通勤外套 · 按段脚本',
    ownerId: 'u-1',
    ownerName: '崔晓丹',
    frameworkCode: 'A',
    currentVersionId: 'v-2',
    currentVersionNo: 2,
    status: 'draft',
    createdAt: '2027-01-01T00:00:00Z',
    updatedAt: '2027-01-02T08:00:00Z',
    versions: [
      { id: 'v-2', versionNo: 2, createdAt: '2027-01-02T08:00:00Z' },
      { id: 'v-1', versionNo: 1, createdAt: '2027-01-01T00:00:00Z' },
    ],
    currentVersion: V2,
  };
}

function renderPage(permissions: string[] = ['*'], subjectId = 'u-1') {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: subjectId, permissions }}>
      <ContentScriptDeskPage />
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.detail.current = detail();
  spies.versions.current = { 'v-1': V1, 'v-2': V2 };
  spies.saveMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.libraryItems.current = [];
  spies.report.current = undefined;
  spies.checkMutateAsync.mockReset();
  spies.checkMutateAsync.mockResolvedValue(CLEAN_CHECK);
  spies.submissions.current = [];
  spies.createSubmissionMutateAsync.mockReset();
  spies.reviewOrders.current = [];
  spies.reviewDetail.current = null;
});

describe('创意脚本写作台', () => {
  it('展示按段内容与对标；修改后保存新版本', async () => {
    spies.saveMutateAsync.mockResolvedValue({ ...detail(), currentVersionNo: 3, currentVersion: { ...V2, id: 'v-3', versionNo: 3 } });
    renderPage();
    expect(screen.getByRole('heading', { name: '通勤外套 · 按段脚本' })).toBeInTheDocument();
    expect(screen.getByText('场景钩子')).toBeInTheDocument();
    expect(screen.getByText('一坐下就皱')).toBeInTheDocument();
    const content = screen.getByLabelText('第 1 段口播');
    fireEvent.change(content, { target: { value: '再改一版' } });
    expect(screen.getByText('有未保存修改')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '保存新版本' }));
    await waitFor(() => expect(spies.saveMutateAsync).toHaveBeenCalledTimes(1));
    const vars = spies.saveMutateAsync.mock.calls[0][0] as {
      id: string;
      body: { segments: { key: string; content: string; visual: string }[] };
    };
    expect(vars.id).toBe('s-1');
    expect(vars.body.segments[0]).toMatchObject({
      key: 'A',
      content: '再改一版',
      visual: '起皱特写',
    });
    await waitFor(() => expect(spies.toast).toHaveBeenCalledWith('已保存为 v3', 'success'));
  });

  it('切换版本查看历史（只读）并可对比两个版本', async () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('查看版本'), { target: { value: 'v-1' } });
    expect(screen.getByText(/正在查看历史版本 v1/)).toBeInTheDocument();
    expect(screen.getByText('旧开头')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存新版本' })).toBeNull();

    fireEvent.change(screen.getByLabelText('查看版本'), { target: { value: 'v-2' } });
    fireEvent.click(screen.getByRole('button', { name: '版本对比' }));
    await waitFor(() => expect(screen.getByText('口播/脚本')).toBeInTheDocument());
    expect(screen.getByText(/改前：旧开头/)).toBeInTheDocument();
    expect(screen.getByText(/改后：新开头/)).toBeInTheDocument();
  });

  it('从拆解报告选对标并加入当前段', () => {
    spies.detail.current = {
      ...detail(),
      currentVersion: { ...V2, segments: [{ ...V2.segments![0], benchmark: [] }] },
    };
    spies.libraryItems.current = [
      {
        id: 'it-1',
        title: '通勤外套',
        status: 'completed',
        latestReportId: 'rep-1',
        authorName: '',
        ownerName: '',
        durationSec: 32,
      },
    ];
    spies.report.current = {
      id: 'rep-1',
      result: {
        structureSegments: [
          { index: 0, label: '场景钩子', startSec: 0, endSec: 4, stage: 'opening', tagId: null },
        ],
        shots: [{ segmentIndex: 0, transcriptZh: '一坐下就皱', transcriptOriginal: '' }],
      },
    };
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '选对标' }));
    expect(screen.getByText('选择对标段落')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /通勤外套/ }));
    fireEvent.click(screen.getByRole('button', { name: '引用为对标' }));
    expect(screen.getByText('场景钩子')).toBeInTheDocument();
    expect(screen.getByText('一坐下就皱')).toBeInTheDocument();
  });

  it('没有写权限或不是作者时只读', () => {
    renderPage(['teardown:read', 'page:teardown-scripts']);
    expect(screen.getByText('只读：当前账号没有创意脚本编辑权限')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存新版本' })).toBeNull();
  });

  it('不是作者时只读', () => {
    renderPage(['*'], 'u-other');
    expect(screen.getByText('只读：只能编辑自己的脚本')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存新版本' })).toBeNull();
    expect(screen.queryByRole('button', { name: '提交卡审' })).toBeNull();
  });

  it('写作台实时卡审：加载后自动检查，按段展示命中与改法；改动后再次检查', async () => {
    spies.detail.current = {
      ...detail(),
      currentVersion: {
        ...V2,
        segments: [{ ...V2.segments![0], content: '全网最低价外套', subtitle: '三天见效' }],
      },
    };
    spies.checkMutateAsync.mockResolvedValue({
      ...CLEAN_CHECK,
      passed: false,
      high: 1,
      hits: [
        {
          ruleId: 'r-1',
          ruleCode: 'K-0008',
          violationType: '广告法极限词',
          riskLevel: 'high',
          segmentKey: 'A',
          field: 'voiceover',
          matchedText: '全网最低价',
          quote: '“全网最低价外套”',
          suggestion: '改为可核实的客观描述',
          status: 'open',
        },
      ],
    });
    renderPage();
    expect(screen.getByLabelText('卡审提示')).toBeInTheDocument();
    await waitFor(() => expect(spies.checkMutateAsync).toHaveBeenCalledTimes(1), { timeout: 2000 });
    const first = spies.checkMutateAsync.mock.calls[0][0] as {
      title: string;
      persist: boolean;
      segments: { key: string; content: string; subtitle: string }[];
    };
    expect(first.persist).toBe(false);
    expect(first.title).toBe('通勤外套 · 按段脚本');
    expect(first.segments[0]).toMatchObject({
      key: 'A',
      content: '全网最低价外套',
      subtitle: '三天见效',
    });
    await waitFor(() => expect(screen.getByText('未通过')).toBeInTheDocument());
    expect(screen.getByText('K-0008')).toBeInTheDocument();
    expect(screen.getByText('A 段 · 口播')).toBeInTheDocument();
    expect(screen.getByText('全网最低价')).toBeInTheDocument();
    expect(screen.getByText('改法：改为可核实的客观描述')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('第 1 段口播'), { target: { value: '改干净的口播' } });
    await waitFor(() => expect(spies.checkMutateAsync.mock.calls.length).toBeGreaterThanOrEqual(2), {
      timeout: 2000,
    });
    const second = spies.checkMutateAsync.mock.calls[1][0] as {
      segments: { content: string }[];
    };
    expect(second.segments[0].content).toBe('改干净的口播');
  });

  it('显示当前版本最新送审单状态；有未保存修改时不能提交卡审', async () => {
    spies.saveMutateAsync.mockResolvedValue(detail());
    spies.createSubmissionMutateAsync.mockResolvedValue({
      id: 'q-1',
      code: 'Q0001',
      scriptId: 's-1',
      scriptTitle: '通勤外套 · 按段脚本',
      versionId: 'v-2',
      versionNo: 2,
      platform: '抖音',
      account: '小店账号',
      status: 'submitted',
      createdAt: '2027-01-02T08:00:00Z',
      updatedAt: '2027-01-02T08:00:00Z',
    });
    spies.submissions.current = [
      {
        id: 'q-0',
        code: 'Q0000',
        scriptId: 's-1',
        versionId: 'v-2',
        versionNo: 2,
        platform: '小红书',
        account: '种草号',
        status: 'rejected',
        rejectText: '第 1 段口播“最低价”表述违规',
        createdAt: '2027-01-01T08:00:00Z',
        updatedAt: '2027-01-01T08:00:00Z',
      },
    ];
    renderPage();
    expect(screen.getByText('当前版本送审单')).toBeInTheDocument();
    expect(screen.getByText('Q0000')).toBeInTheDocument();
    expect(screen.getByText('驳回')).toBeInTheDocument();
    expect(screen.getByText('第 1 段口播“最低价”表述违规')).toBeInTheDocument();

    const submitButton = screen.getByRole('button', { name: '提交卡审' });
    fireEvent.change(screen.getByLabelText('第 1 段口播'), { target: { value: '脏数据' } });
    expect(submitButton).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: '保存新版本' }));
    await waitFor(() =>
      expect(spies.saveMutateAsync).toHaveBeenCalledWith({
        id: 's-1',
        body: expect.objectContaining({
          segments: expect.arrayContaining([expect.objectContaining({ content: '脏数据' })]),
        }),
      }),
    );
  });

  it('提交卡审：填写平台和账号后创建送审单；预检未通过时展示错误', async () => {
    spies.createSubmissionMutateAsync.mockResolvedValue({
      id: 'q-1',
      code: 'Q0001',
      scriptId: 's-1',
      versionId: 'v-2',
      status: 'submitted',
      createdAt: '2027-01-02T08:00:00Z',
      updatedAt: '2027-01-02T08:00:00Z',
    });
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '提交卡审' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('提交卡审');
    fireEvent.click(screen.getByRole('button', { name: '提交送审' }));
    expect(screen.getByText('请填写送审平台')).toBeInTheDocument();
    expect(spies.createSubmissionMutateAsync).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/^送审平台/), { target: { value: '抖音' } });
    fireEvent.change(screen.getByLabelText('账号'), { target: { value: '小店账号' } });
    fireEvent.click(screen.getByRole('button', { name: '提交送审' }));
    await waitFor(() =>
      expect(spies.createSubmissionMutateAsync).toHaveBeenCalledWith({
        versionId: 'v-2',
        platform: '抖音',
        account: '小店账号',
      }),
    );
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('已提交送审单 Q0001', 'success'),
    );
  });

  it('提交卡审预检未通过：保留弹窗并显示后端错误', async () => {
    spies.createSubmissionMutateAsync.mockRejectedValue(
      new Error('预检未通过：高风险 1 项、中风险 0 项未清零，请先修改再提交'),
    );
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '提交卡审' }));
    fireEvent.change(screen.getByLabelText(/^送审平台/), { target: { value: '抖音' } });
    fireEvent.click(screen.getByRole('button', { name: '提交送审' }));
    await waitFor(() =>
      expect(screen.getByText('预检未通过：高风险 1 项、中风险 0 项未清零，请先修改再提交')).toBeInTheDocument(),
    );
    expect(screen.getByRole('dialog')).toHaveTextContent('提交卡审');
  });

  it('写作台显示当前版本审稿状态与批注，可跳转审稿单；通过显示审稿通过版', () => {
    spies.reviewOrders.current = [
      {
        id: 'p-1',
        code: 'P0001',
        scriptId: 's-1',
        scriptTitle: '通勤外套 · 按段脚本',
        versionId: 'v-2',
        versionNo: 2,
        roundNo: 1,
        status: 'returned',
        submittedAt: '2027-01-02T09:00:00Z',
        createdAt: '2027-01-02T09:00:00Z',
        updatedAt: '2027-01-02T09:00:00Z',
      },
    ];
    spies.reviewDetail.current = {
      id: 'p-1',
      code: 'P0001',
      scriptId: 's-1',
      scriptTitle: '通勤外套 · 按段脚本',
      versionId: 'v-2',
      versionNo: 2,
      roundNo: 1,
      status: 'returned',
      summaryNote: '请按批注修改',
      comments: [
        {
          id: 'c-1',
          reviewId: 'p-1',
          versionId: 'v-2',
          segmentKey: 'A',
          field: 'voiceover',
          issue: '卖点不聚焦',
          suggestion: '改成具体场合',
          authorId: 'u-2',
          authorName: '张敏',
          createdAt: '2027-01-02T09:30:00Z',
        },
      ],
      createdAt: '2027-01-02T09:00:00Z',
      updatedAt: '2027-01-02T09:30:00Z',
    };
    const { unmount } = renderPage();
    expect(screen.getByText('审稿状态')).toBeInTheDocument();
    expect(screen.getByText('退回修改')).toBeInTheDocument();
    expect(screen.getByText('P0001')).toBeInTheDocument();
    expect(screen.getByText('请按批注修改')).toBeInTheDocument();
    expect(screen.getByText('卖点不聚焦')).toBeInTheDocument();
    expect(screen.getByText('建议：改成具体场合')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看审稿单' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/reviews/p-1');
    unmount();

    spies.reviewOrders.current = [
      { ...spies.reviewOrders.current[0], status: 'approved', summaryNote: '' },
    ];
    spies.reviewDetail.current = {
      ...spies.reviewDetail.current,
      status: 'approved',
      summaryNote: '',
      comments: [],
    };
    renderPage();
    expect(screen.getByText('审稿通过版')).toBeInTheDocument();
  });
});
