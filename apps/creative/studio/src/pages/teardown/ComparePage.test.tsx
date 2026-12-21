import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  ComparisonHistoryItem,
  ComparisonView,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import ComparePage from './ComparePage';

const spies = vi.hoisted(() => ({
  latest: { current: { data: null as ComparisonView | null, isSuccess: true } },
  comparisons: { current: {} as Record<string, ComparisonView> },
  history: { current: [] as ComparisonHistoryItem[] },
  reports: { current: {} as Record<string, TeardownReportView> },
  createMutate: vi.fn(),
  refreshMutate: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  teardownKeys: {
    compareLatest: (l: string, r: string) => ['teardown', 'compare-latest', l, r],
    compareHistoryRoot: ['teardown', 'compare-history'],
  },
  useCreativeItems: () => ({
    data: [
      { id: 'it-a', title: '视频A', status: 'completed', latestReportId: 'rA' },
      { id: 'it-b', title: '视频B', status: 'completed', latestReportId: 'rB' },
    ],
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReport: (id?: string) => ({
    data: id ? spies.reports.current[id] : undefined,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useLatestCompare: (left: string, right: string) => ({
    data: left && right ? spies.latest.current.data : null,
    isSuccess: spies.latest.current.isSuccess,
  }),
  useCompareHistory: () => ({ data: spies.history.current, isLoading: false, isError: false }),
  useCreateCompare: () => ({ mutate: spies.createMutate, isPending: false }),
  useCompare: (id?: string) => ({ data: id ? spies.comparisons.current[id] ?? null : null }),
  useRefreshCompare: () => ({ mutate: spies.refreshMutate, isPending: false }),
  // TeardownShell 弹窗所依赖的 hooks
  useYoumiStatus: () => ({ data: { status: 'disabled' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useLanAddress: (path: string) => ({
    data: { url: 'http://localhost:5173' + path, candidates: [] },
  }),
}));

function makeReport(id: string, itemId: string): TeardownReportView {
  return {
    id,
    itemId,
    templateId: 'builtin',
    templateRevision: 1,
    templateName: '参考图式创意拆解',
    templateSnapshot: {
      name: '参考图式创意拆解',
      description: '',
      analysisGuidance: '',
      structureInstruction: '',
      shotFields: [],
      videoFields: [],
      videoTagGroupIds: [],
      shotTagGroupId: '',
    },
    status: 'succeeded',
    stage: 'done',
    errorMessage: '',
    createdAt: '2026-12-15T10:00:00Z',
    finishedAt: '2026-12-15T10:01:00Z',
    models: '',
    usage: null,
    progressPct: 100,
    shotsDone: 1,
    shotsTotal: 1,
    result: {
      transcriptLanguage: 'zh',
      translated: false,
      transcriptSegments: [],
      shots: [
        {
          index: 1,
          startSec: 0,
          endSec: 5,
          segmentIndex: 0,
          transcriptOriginal: '',
          transcriptZh: '',
          onScreenText: [],
          provenSellingPoints: '',
          functionTags: [],
          fields: {},
          keyframeSeed: 's1',
        },
      ],
      structureSegments: [{ index: 0, startSec: 0, endSec: 5, tagId: 't-01', label: '开头', stage: 'opening' }],
      videoFields: [],
      videoTags: [],
      warnings: [],
    },
    warnings: [],
  } as unknown as TeardownReportView;
}

function makeComparison(
  id: string,
  leftReportId: string,
  rightReportId: string,
  status: 'succeeded' | 'failed',
  summary: string,
): ComparisonView {
  return {
    id,
    leftReportId,
    rightReportId,
    status,
    conclusion:
      status === 'succeeded'
        ? {
            summary,
            stageDiffs: (['opening', 'middle', 'ending', 'unmarked'] as const).map((stage) => ({
              stage,
              stageLabel: stage,
              aSummary: 'A 摘要',
              bSummary: 'B 摘要',
              diff: '阶段差异',
            })),
            learnings: ['可借鉴点'],
            suggestions: ['优化建议'],
          }
        : null,
    model: 'fake/model',
    createdAt: '2026-12-16T09:00:00Z',
    finishedAt: '2026-12-16T09:01:00Z',
  } as ComparisonView;
}

const H_NEW: ComparisonHistoryItem = {
  id: 'h-new',
  leftReportId: 'rA',
  rightReportId: 'rB',
  leftTitle: '视频A',
  rightTitle: '视频B',
  status: 'succeeded',
  model: 'fake/model',
  errorMessage: '',
  createdAt: '2026-12-16T09:00:00Z',
  finishedAt: '2026-12-16T09:01:00Z',
};
const H_OLD: ComparisonHistoryItem = {
  id: 'h-old',
  leftReportId: 'rB',
  rightReportId: 'rA',
  leftTitle: '视频B',
  rightTitle: '视频A',
  status: 'failed',
  model: '',
  errorMessage: '模型失败',
  createdAt: '2026-12-15T09:00:00Z',
  finishedAt: null,
};

function renderCompare(url: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
        <MemoryRouter initialEntries={[url]}>
          <ComparePage />
        </MemoryRouter>
      </AccessProvider>
    </QueryClientProvider>,
  );
}

describe('拆片对比历史', () => {
  beforeEach(() => {
    spies.reports.current = {
      rA: makeReport('rA', 'it-a'),
      rB: makeReport('rB', 'it-b'),
    };
    spies.comparisons.current = {
      'h-new': makeComparison('h-new', 'rA', 'rB', 'succeeded', '新结论：A 更稳'),
      'h-old': makeComparison('h-old', 'rB', 'rA', 'failed', ''),
    };
    spies.history.current = [H_NEW, H_OLD];
    spies.latest.current = { data: spies.comparisons.current['h-new'], isSuccess: true };
    spies.createMutate.mockReset();
    spies.refreshMutate.mockReset();
  });

  it('展示历史列表（含时间与状态），选择旧记录加载其结论并切换左右视频', async () => {
    renderCompare('/teardown/compare?left=rA&right=rB');
    expect(await screen.findByText('新结论：A 更稳')).toBeInTheDocument();
    const select = screen.getByLabelText('历史对比记录');
    expect(select).toHaveValue('');
    const opts = Array.from(select.querySelectorAll('option')).map((o) => o.textContent ?? '');
    expect(opts).toHaveLength(3);
    expect(opts[0]).toBe('最新一次');
    expect(opts[1]).toContain('视频A ↔ 视频B');
    expect(opts[1]).toContain('2026-12-16');
    expect(opts[1]).toContain('成功');
    expect(opts[2]).toContain('视频B ↔ 视频A');
    expect(opts[2]).toContain('2026-12-15');
    expect(opts[2]).toContain('失败');

    fireEvent.change(select, { target: { value: 'h-old' } });
    await waitFor(() => expect(screen.getByLabelText('历史对比记录')).toHaveValue('h-old'));
    expect(screen.getByLabelText('选择第一条视频')).toHaveValue('rB');
    expect(screen.getByLabelText('选择第二条视频')).toHaveValue('rA');
    expect(await screen.findByText('对照结论生成失败')).toBeInTheDocument();
    expect(screen.queryByText('新结论：A 更稳')).toBeNull();
  });

  it('未选择当前视频时也能从历史记录进入并加载结论', async () => {
    spies.latest.current = { data: null, isSuccess: true };
    renderCompare('/teardown/compare');
    expect(screen.queryByText('新结论：A 更稳')).toBeNull();
    const select = screen.getByLabelText('历史对比记录');
    expect(select).toBeEnabled();
    fireEvent.change(select, { target: { value: 'h-new' } });
    await waitFor(() => expect(screen.getByLabelText('选择第一条视频')).toHaveValue('rA'));
    expect(screen.getByLabelText('选择第二条视频')).toHaveValue('rB');
    expect(await screen.findByText('新结论：A 更稳')).toBeInTheDocument();
  });

  it('没有历史对比时下拉禁用并提示暂无', () => {
    spies.history.current = [];
    renderCompare('/teardown/compare');
    const select = screen.getByLabelText('历史对比记录');
    expect(select).toBeDisabled();
    expect(select).toHaveValue('');
    expect(select.querySelector('option')?.textContent).toBe('暂无历史对比');
  });
});
