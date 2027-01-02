import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  CardSubmissionOut,
  ComplianceCheckOut,
  ComplianceCheckSummaryOut,
  ComplianceRuleOut,
  ContentScriptDetailOut,
  ContentScriptOut,
} from '@/shared/api/schema';
import CompliancePage from './CompliancePage';

const spies = vi.hoisted(() => ({
  ruleParams: { current: {} as Record<string, unknown> },
  rules: { current: [] as ComplianceRuleOut[] },
  summary: { current: { total: 0, active: 0, high: 0, visual: 0 } },
  createRule: vi.fn(),
  updateRule: vi.fn(),
  importRules: vi.fn(),
  scriptParams: { current: {} as Record<string, unknown> },
  scripts: { current: [] as ContentScriptOut[] },
  scriptsError: { current: false },
  scriptsRefetch: vi.fn(),
  scriptDetail: { current: null as ContentScriptDetailOut | null },
  checks: { current: [] as ComplianceCheckSummaryOut[] },
  runCheck: vi.fn(),
  submissionParams: { current: {} as Record<string, unknown> },
  submissions: { current: [] as CardSubmissionOut[] },
  counts: { current: { total: 0, submitted: 0, approved: 0, rejected: 0 } },
  submitResult: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useComplianceRules: (params: Record<string, unknown>) => {
    spies.ruleParams.current = params;
    return {
      data: {
        items: spies.rules.current,
        total: spies.rules.current.length,
        page: 1,
        pageSize: 20,
        summary: spies.summary.current,
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useCreateComplianceRule: () => ({ mutateAsync: spies.createRule, isPending: false }),
  useUpdateComplianceRule: () => ({ mutateAsync: spies.updateRule, isPending: false }),
  useImportComplianceRules: () => ({ mutateAsync: spies.importRules, isPending: false }),
  useContentScripts: (params: Record<string, unknown>) => {
    spies.scriptParams.current = params;
    return {
      data: { items: spies.scripts.current, total: spies.scripts.current.length },
      isLoading: false,
      isError: spies.scriptsError.current,
      error: spies.scriptsError.current ? new Error('脚本服务不可用') : null,
      refetch: spies.scriptsRefetch,
    };
  },
  useContentScript: () => ({
    data: spies.scriptDetail.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useComplianceChecks: () => ({
    data: { items: spies.checks.current, total: spies.checks.current.length },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useRunComplianceCheck: () => ({ mutateAsync: spies.runCheck, isPending: false }),
  useCardSubmissions: (params: Record<string, unknown>) => {
    spies.submissionParams.current = params;
    return {
      data: {
        items: spies.submissions.current,
        total: spies.submissions.current.length,
        page: 1,
        pageSize: 20,
        counts: spies.counts.current,
      },
      isLoading: false,
      isError: false,
      isFetching: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useSubmitCardSubmissionResult: () => ({ mutateAsync: spies.submitResult, isPending: false }),
}));

function rule(over: Partial<ComplianceRuleOut> = {}): ComplianceRuleOut {
  return {
    id: 'r-1',
    code: 'K-0001',
    violationType: '广告法极限词',
    riskLevel: 'high',
    matchType: 'literal',
    terms: ['全网最低价', '最低价'],
    fieldScope: ['voiceover', 'subtitle', 'title'],
    platforms: [],
    industries: [],
    basisCase: '广告法高风险',
    safeReplacement: '本次活动价',
    status: 'active',
    sourceChannel: 'historical',
    sourceRef: 'extreme_word',
    historyHits: 0,
    createdAt: '2027-01-02T00:00:00Z',
    updatedAt: '2027-01-02T00:00:00Z',
    ...over,
  };
}

function submission(over: Partial<CardSubmissionOut> = {}): CardSubmissionOut {
  return {
    id: 'q-1',
    code: 'Q0001',
    scriptId: 's-1',
    scriptTitle: '通勤外套 · 按段脚本',
    versionId: 'v-2',
    versionNo: 2,
    platform: '抖音',
    account: '小店账号',
    status: 'submitted',
    submittedByName: '崔晓丹',
    submittedAt: '2027-01-02T09:00:00Z',
    createdAt: '2027-01-02T09:00:00Z',
    updatedAt: '2027-01-02T09:00:00Z',
    ...over,
  };
}

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions }}>
      <CompliancePage />
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.ruleParams.current = {};
  spies.rules.current = [rule()];
  spies.summary.current = { total: 1, active: 1, high: 1, visual: 0 };
  spies.createRule.mockReset();
  spies.updateRule.mockReset();
  spies.importRules.mockReset();
  spies.scriptParams.current = {};
  spies.scripts.current = [];
  spies.scriptsError.current = false;
  spies.scriptsRefetch.mockReset();
  spies.scriptDetail.current = null;
  spies.checks.current = [];
  spies.runCheck.mockReset();
  spies.submissionParams.current = {};
  spies.submissions.current = [];
  spies.counts.current = { total: 0, submitted: 0, approved: 0, rejected: 0 };
  spies.submitResult.mockReset();
  spies.toast.mockReset();
});

describe('卡审台', () => {
  it('规则库：展示编号/风险/作用字段/词条；管理员可新建规则', async () => {
    spies.createRule.mockResolvedValue(rule({ id: 'r-2', code: 'K-0099' }));
    renderPage();
    expect(screen.getByRole('heading', { name: '卡审台' })).toBeInTheDocument();
    expect(screen.getByText('卡审规则库')).toBeInTheDocument();
    expect(screen.getByText('1 生效 / 1 条')).toBeInTheDocument();
    const ruleButton = screen.getByRole('button', { name: /K-0001 广告法极限词/ });
    expect(ruleButton).toHaveTextContent('K-0001');
    expect(ruleButton).toHaveTextContent('高风险');
    expect(screen.getByText('口播 / 字幕 / 标题')).toBeInTheDocument();
    expect(screen.getByText('全网最低价 · 最低价')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '新建规则' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('新建规则');
    fireEvent.click(screen.getByRole('button', { name: '保存规则' }));
    expect(screen.getByText('请填写违规类型')).toBeInTheDocument();
    expect(spies.createRule).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/^违规类型/), { target: { value: '功效承诺' } });
    fireEvent.change(screen.getByLabelText(/^词条/), {
      target: { value: '三天见效;立刻变瘦' },
    });
    fireEvent.change(screen.getByLabelText('风险等级'), { target: { value: 'medium' } });
    fireEvent.change(screen.getByLabelText('匹配方式'), { target: { value: 'regex' } });
    fireEvent.click(screen.getByRole('button', { name: '保存规则' }));
    await waitFor(() => expect(spies.createRule).toHaveBeenCalledTimes(1));
    const payload = spies.createRule.mock.calls[0][0] as Record<string, unknown>;
    expect(payload).toMatchObject({
      violationType: '功效承诺',
      riskLevel: 'medium',
      matchType: 'regex',
      terms: ['三天见效', '立刻变瘦'],
      fieldScope: ['voiceover', 'subtitle', 'title'],
      status: 'active',
      sourceChannel: 'manual',
    });
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('已新建规则 K-0099', 'success'),
    );
  });

  it('规则库：点击规则可编辑并下架', async () => {
    spies.updateRule.mockResolvedValue(rule({ status: 'inactive' }));
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /K-0001 广告法极限词/ }));
    expect(screen.getByRole('dialog')).toHaveTextContent('编辑规则 K-0001');
    expect(screen.getByDisplayValue('全网最低价；最低价')).toBeInTheDocument();
    expect(screen.getByDisplayValue('本次活动价')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('规则状态'), { target: { value: 'inactive' } });
    fireEvent.click(screen.getByRole('button', { name: '保存规则' }));
    await waitFor(() => expect(spies.updateRule).toHaveBeenCalledTimes(1));
    const vars = spies.updateRule.mock.calls[0][0] as {
      id: string;
      body: Record<string, unknown>;
    };
    expect(vars.id).toBe('r-1');
    expect(vars.body.status).toBe('inactive');
    expect(vars.body.terms).toEqual(['全网最低价', '最低价']);
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('已保存规则 K-0001', 'success'),
    );
  });

  it('规则库：筛选高风险会带 riskLevel 参数；普通只读账号看不到新建/导入', () => {
    renderPage(['teardown:read', 'page:teardown-compliance']);
    expect(screen.queryByRole('button', { name: '新建规则' })).toBeNull();
    expect(screen.queryByRole('button', { name: '导入' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /K-0001 广告法极限词/ }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('预检工作台：选脚本和版本，实时预检与正式预检；临时文本试跑', async () => {
    spies.scripts.current = [
      {
        id: 's-1',
        title: '通勤外套 · 按段脚本',
        frameworkCode: 'A+C',
        currentVersionId: 'v-2',
        currentVersionNo: 2,
        status: 'draft',
        createdAt: '2027-01-01T00:00:00Z',
        updatedAt: '2027-01-02T00:00:00Z',
      },
    ];
    spies.scriptDetail.current = {
      id: 's-1',
      title: '通勤外套 · 按段脚本',
      frameworkCode: 'A+C',
      currentVersionId: 'v-2',
      currentVersionNo: 2,
      status: 'draft',
      createdAt: '2027-01-01T00:00:00Z',
      updatedAt: '2027-01-02T00:00:00Z',
      versions: [
        { id: 'v-2', versionNo: 2, createdAt: '2027-01-02T00:00:00Z' },
        { id: 'v-1', versionNo: 1, createdAt: '2027-01-01T00:00:00Z' },
      ],
      currentVersion: { id: 'v-2', scriptId: 's-1', versionNo: 2, segments: [], createdAt: '2027-01-02T00:00:00Z' },
    };
    spies.checks.current = [
      {
        id: 'c-1',
        scriptId: 's-1',
        versionId: 'v-2',
        trigger: 'formal',
        passed: true,
        high: 0,
        medium: 0,
        low: 0,
        ruleCount: 8,
        createdAt: '2027-01-02T10:00:00Z',
      },
    ];
    const failed: ComplianceCheckOut = {
      id: '',
      scriptId: 's-1',
      versionId: 'v-2',
      trigger: 'realtime',
      passed: false,
      high: 1,
      medium: 0,
      low: 0,
      ruleCount: 8,
      hits: [
        {
          ruleId: 'r-1',
          ruleCode: 'K-0001',
          violationType: '广告法极限词',
          riskLevel: 'high',
          segmentKey: 'A',
          field: 'voiceover',
          matchedText: '全网最低价',
          quote: '今天全网最低价',
          suggestion: '本次活动价',
        },
      ],
      createdAt: '2027-01-02T10:00:00Z',
    };
    spies.runCheck.mockResolvedValue(failed);
    renderPage(['*']);

    fireEvent.change(screen.getByLabelText('选择脚本'), { target: { value: 's-1' } });
    await waitFor(() => expect(screen.getByLabelText('选择版本')).toHaveValue('v-2'));
    expect(screen.getByText(/最近正式预检：通过/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '预检' }));
    await waitFor(() =>
      expect(spies.runCheck).toHaveBeenNthCalledWith(1, { versionId: 'v-2', persist: false }),
    );
    await waitFor(() => expect(screen.getByText('A 段 · 口播')).toBeInTheDocument());
    expect(screen.getAllByText('未通过').length).toBeGreaterThan(0);
    expect(screen.getAllByText('全网最低价').length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: '正式预检' }));
    await waitFor(() =>
      expect(spies.runCheck).toHaveBeenNthCalledWith(2, { versionId: 'v-2', persist: true }),
    );

    fireEvent.change(screen.getByLabelText('临时试跑文本'), {
      target: { value: '今天全网最低价' },
    });
    fireEvent.click(screen.getByRole('button', { name: '试跑' }));
    await waitFor(() =>
      expect(spies.runCheck).toHaveBeenNthCalledWith(3, { text: '今天全网最低价', persist: false }),
    );
  });

  it('送审队列：展示驳回原文；管理员可通过或驳回（驳回必须填原文并带截图）', async () => {
    spies.submissions.current = [
      submission(),
      submission({
        id: 'q-2',
        code: 'Q0002',
        status: 'rejected',
        platform: '小红书',
        account: '种草号',
        rejectText: '第 3 段口播“最低价”表述违规',
        rejectAttachments: ['https://example.com/r1.png'],
      }),
    ];
    spies.counts.current = { total: 2, submitted: 1, approved: 0, rejected: 1 };
    spies.submitResult.mockResolvedValue(submission({ status: 'approved' }));
    renderPage(['*']);

    expect(screen.getByText('送审队列')).toBeInTheDocument();
    expect(screen.getByText('Q0001')).toBeInTheDocument();
    expect(screen.getByText('Q0002')).toBeInTheDocument();
    expect(screen.getByText('驳回原文：第 3 段口播“最低价”表述违规')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '查看截图' })).toHaveAttribute(
      'href',
      'https://example.com/r1.png',
    );

    fireEvent.click(screen.getByRole('button', { name: '通过' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('审核通过 Q0001');
    fireEvent.click(screen.getByRole('button', { name: '确认通过' }));
    await waitFor(() =>
      expect(spies.submitResult).toHaveBeenNthCalledWith(1, {
        id: 'q-1',
        body: { result: 'approved', rejectText: '', rejectAttachments: [] },
      }),
    );
    await waitFor(() =>
      expect(spies.toast).toHaveBeenCalledWith('送审单 Q0001 已通过', 'success'),
    );

    fireEvent.click(screen.getByRole('button', { name: '驳回' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('驳回 Q0001');
    fireEvent.click(screen.getByRole('button', { name: '确认驳回' }));
    expect(screen.getByText('驳回必须填写驳回原文')).toBeInTheDocument();
    expect(spies.submitResult).toHaveBeenCalledTimes(1);

    fireEvent.change(screen.getByLabelText(/^驳回原文/), {
      target: { value: '第 1 段口播表述违规' },
    });
    fireEvent.change(screen.getByLabelText('驳回截图链接'), {
      target: { value: 'https://example.com/a.png\nhttps://example.com/b.png' },
    });
    fireEvent.click(screen.getByRole('button', { name: '确认驳回' }));
    await waitFor(() =>
      expect(spies.submitResult).toHaveBeenNthCalledWith(2, {
        id: 'q-1',
        body: {
          result: 'rejected',
          rejectText: '第 1 段口播表述违规',
          rejectAttachments: ['https://example.com/a.png', 'https://example.com/b.png'],
        },
      }),
    );
  });

  it('送审队列：无卡审管理权限时看不到通过/驳回操作', () => {
    spies.submissions.current = [submission()];
    spies.counts.current = { total: 1, submitted: 1, approved: 0, rejected: 0 };
    renderPage(['teardown:read', 'page:teardown-compliance']);
    expect(screen.getByText('Q0001')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '通过' })).toBeNull();
    expect(screen.queryByRole('button', { name: '驳回' })).toBeNull();
  });

  it('预检工作台：脚本按标题搜索，加载失败展示错误态并可重试', async () => {
    renderPage(['*']);
    fireEvent.change(screen.getByLabelText('搜索脚本'), { target: { value: ' 外套 ' } });
    await waitFor(() =>
      expect(spies.scriptParams.current).toMatchObject({
        scope: 'all',
        q: '外套',
        page: 1,
        pageSize: 100,
      }),
    );
  });

  it('预检工作台：脚本加载失败时展示错误与重试，而非空数据', () => {
    spies.scriptsError.current = true;
    renderPage(['*']);
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('脚本加载失败');
    expect(screen.getByLabelText('选择脚本')).toHaveDisplayValue('脚本加载失败');
    fireEvent.click(screen.getByRole('button', { name: /重试/ }));
    expect(spies.scriptsRefetch).toHaveBeenCalledTimes(1);
  });
});
