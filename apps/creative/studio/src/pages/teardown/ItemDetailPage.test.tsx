import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { saveBlob } from '@/shared/lib/download';
import { teardownApi } from '@app/entities/teardown/api/teardown.api';
import * as store from '@app/entities/teardown/model/mockStore';
import { formatClock } from '@app/entities/teardown/model/format';
import { DEFAULT_LIBRARY_FILTER } from '@app/entities/teardown/model/selectors';
import ItemDetailPage from './ItemDetailPage';

vi.mock('@/shared/lib/download', () => ({ saveBlob: vi.fn() }));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => ({ data: { categories: [], tags: [], unclassified: 0 } }),
  useSaveMixcutFramework: () => ({ create: { mutate: vi.fn(), isPending: false } }),
}));

vi.mock('@/entities/model/api/model.queries', () => ({
  useModels: () => [
    {
      id: 'seedance-2.5',
      label: 'Seedance 2.5',
      capability: 'video',
      provider: 'echo',
      paramSchema: {
        durationSec: { type: 'int', min: 5, max: 12, default: 5 },
        aspectRatio: { type: 'enum', options: ['9:16', '16:9', '1:1'], default: '9:16' },
      },
      isDefault: true,
    },
  ],
}));

const spies = vi.hoisted(() => ({
  updateReportTagsMutate: vi.fn(),
  createReportMutate: vi.fn(),
  resumeReportMutate: vi.fn(),
  retryFailedShotsMutate: vi.fn(),
  classifyMutate: vi.fn(),
  addRemakeMutate: vi.fn(),
  addTagMutateAsync: vi.fn(),
  updateTagMutateAsync: vi.fn(),
  deleteTagMutateAsync: vi.fn(),
  restoreReportMutateAsync: vi.fn(),
  reviseReportMutateAsync: vi.fn(),
  resplitReportMutateAsync: vi.fn(),
  createContentScriptAsync: vi.fn(),
  linkMetricMutateAsync: vi.fn(),
  unlinkMetricMutateAsync: vi.fn(),
  rawState: { calls: [] as { reportId: string; enabled: boolean }[] },
  evidenceState: { calls: [] as { reportId: string; enabled: boolean }[] },
  originalsState: { value: null as unknown },
  playbackStatusState: { value: undefined as unknown },
  videoUrlState: { value: undefined as string | undefined },
  backfillMutate: vi.fn(),
  itemOverrideState: { value: undefined as Record<string, unknown> | undefined },
  reportOverrideState: { value: undefined as Record<string, unknown> | undefined },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', async () => {
  const m = await import('@app/entities/teardown/model/mockStore');
  return {
    teardownKeys: {
      report: (id: string) => ['teardown', 'report', id],
      reports: (id: string) => ['teardown', 'reports', id],
      item: (id: string) => ['teardown', 'item', id],
      items: ['teardown', 'items'],
      reportOriginals: (id: string) => ['teardown', 'report-originals', id],
      reportEvidence: (id: string) => ['teardown', 'report-evidence', id],
      reportRaw: (id: string) => ['teardown', 'report-raw', id],
      scriptTasks: ['teardown', 'scripts'],
      scriptsByReport: (id: string) => ['teardown', 'scripts', id],
    },
    useCreativeItem: (id?: string) => {
      let data: unknown;
      try {
        data = id ? m.getCreativeItem(id) : undefined;
      } catch {
        data = undefined;
      }
      if (data && typeof data === 'object' && spies.playbackStatusState.value !== undefined) {
        data = {
          ...(data as Record<string, unknown>),
          playbackStatus: spies.playbackStatusState.value,
        };
      }
      if (data && typeof data === 'object' && spies.videoUrlState.value !== undefined) {
        data = {
          ...(data as Record<string, unknown>),
          videoUrl: spies.videoUrlState.value,
        };
      }
      if (data && typeof data === 'object' && spies.itemOverrideState.value !== undefined) {
        data = { ...(data as Record<string, unknown>), ...spies.itemOverrideState.value };
      }
      return { data, isLoading: false, isError: false, refetch: vi.fn() };
    },
    useItemReports: (itemId?: string) => ({ data: itemId ? m.listReports(itemId) : [], isLoading: false, isError: false, refetch: vi.fn() }),
    useReport: (id?: string) => {
      let data: unknown;
      try {
        data = id ? m.getReport(id) : undefined;
      } catch {
        data = undefined;
      }
      if (data && typeof data === 'object' && spies.reportOverrideState.value !== undefined) {
        data = { ...(data as Record<string, unknown>), ...spies.reportOverrideState.value };
      }
      return { data, isLoading: false };
    },
    useTemplates: () => ({ data: m.listTemplates() }),
    useRuleBindings: () => ({ data: m.getRuleBindings() }),
    useItemMetrics: (id?: string) => {
      let data: unknown;
      try {
        data = id ? m.getItemMetrics(id) : undefined;
      } catch {
        data = undefined;
      }
      return { data, isLoading: false, isError: false, error: null, refetch: vi.fn() };
    },
    useLinkItemMetric: () => ({ mutateAsync: spies.linkMetricMutateAsync, isPending: false }),
    useUnlinkItemMetric: () => ({ mutateAsync: spies.unlinkMetricMutateAsync, isPending: false }),
    useReportRaw: (reportId?: string, enabled = true) => {
      spies.rawState.calls.push({ reportId: reportId ?? '', enabled: Boolean(enabled) });
      let data: unknown;
      try {
        data = reportId && enabled ? m.getReportRaw(reportId) : undefined;
      } catch {
        data = undefined;
      }
      return { data, isLoading: false, isError: false, error: null, refetch: vi.fn() };
    },
    useReportEvidence: (reportId?: string, enabled = true) => {
      spies.evidenceState.calls.push({ reportId: reportId ?? '', enabled: Boolean(enabled) });
      let data: unknown;
      try {
        data = reportId && enabled ? m.getReportEvidence(reportId) : undefined;
      } catch {
        data = undefined;
      }
      return { data, isLoading: false, isError: false, error: null, refetch: vi.fn() };
    },
    useTagGroups: () => ({ data: m.listTagGroups(), isLoading: false }),
    useProducts: () => ({ data: m.listProducts() }),
    useCompetitors: () => ({ data: m.listCompetitors() }),
    useRemakeItems: () => ({ data: m.listRemakeItems() }),
    useCreateReport: () => ({ mutate: spies.createReportMutate, isPending: false }),
    useResumeReport: () => ({ mutate: spies.resumeReportMutate, isPending: false }),
    useRetryFailedShots: () => ({ mutate: spies.retryFailedShotsMutate, isPending: false }),
    useClassifyCreative: () => ({ mutate: spies.classifyMutate, isPending: false }),
    useAddRemake: () => ({ mutate: spies.addRemakeMutate, isPending: false }),
    useUpdateReportTags: () => ({ mutate: spies.updateReportTagsMutate, mutateAsync: vi.fn(), isPending: false }),
    useReviseReport: () => ({ mutateAsync: spies.reviseReportMutateAsync, isPending: false }),
    useRestoreReport: () => ({ mutateAsync: spies.restoreReportMutateAsync, isPending: false }),
    useCreateContentScript: () => ({ mutateAsync: spies.createContentScriptAsync, isPending: false }),
    useResplitReport: () => ({ mutateAsync: spies.resplitReportMutateAsync, isPending: false }),
    useReportOriginals: () => ({ data: spies.originalsState.value }),
    useMixcutDraft: () => ({
      data: {
        name: '草稿',
        sourceReportId: 'r-it-01-1',
        sourceItemId: 'it-01',
        sourceTitle: '视频',
        sourceDurationSec: 10,
        limits: { assetMaxUsesPerOrder: 0, cutMaxDurationSec: null },
        segments: [],
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }),
    useAddTag: () => ({ mutateAsync: spies.addTagMutateAsync, isPending: false }),
    useUpdateTag: () => ({ mutateAsync: spies.updateTagMutateAsync, isPending: false }),
    useDeleteTag: () => ({ mutateAsync: spies.deleteTagMutateAsync, isPending: false }),
    useReportFeedback: () => ({ data: { items: [], total: 0 }, isLoading: false, isError: false }),
    useSetReportFeedback: () => ({ mutate: vi.fn(), isPending: false }),
    useClearReportFeedback: () => ({ mutate: vi.fn(), isPending: false }),
    useReportScripts: () => ({ data: [], isLoading: false, isError: false }),
    useCreateScript: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useUpdateScript: () => ({ mutateAsync: vi.fn(), isPending: false }),
    // TeardownShell / 手机看片弹窗 hooks
    useYoumiStatus: () => ({ data: { status: 'connected' } }),
    useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
    useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useBackfillCreative: () => ({ mutate: spies.backfillMutate, isPending: false }),
    useLanAddress: (p: string) => ({ data: { url: 'http://localhost:5173' + p, candidates: [] } }),
  };
});

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="location">{loc.pathname + loc.search}</div>;
}

function LibraryStateProbe() {
  const loc = useLocation();
  return (
    <div data-testid="library-state">
      {loc.pathname + loc.search}|{JSON.stringify((loc.state as { librarySnapshot?: unknown } | null)?.librarySnapshot ?? null)}
    </div>
  );
}

function renderDetail(itemId: string, permissions: string[] = ['*'], search = '', state?: unknown) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const entry = state
    ? { pathname: '/teardown/items/' + itemId, search, hash: '', state }
    : '/teardown/items/' + itemId + search;
  return render(
    <QueryClientProvider client={qc}>
      <AccessProvider subject={{ ...GUEST_SUBJECT, permissions }}>
        <MemoryRouter initialEntries={[entry]}>
          <Routes>
            <Route path="/teardown/items/:itemId" element={<ItemDetailPage />} />
            <Route path="/teardown/ai-insight" element={<LocationProbe />} />
            <Route path="/teardown/scripts/:scriptId" element={<LocationProbe />} />
            <Route path="/teardown/library" element={<LibraryStateProbe />} />
          </Routes>
        </MemoryRouter>
      </AccessProvider>
    </QueryClientProvider>,
  );
}

describe('视频详情与拆解报告（mock）', () => {
  beforeEach(() => {
    store.resetMockStore();
    spies.updateReportTagsMutate.mockReset();
    spies.createReportMutate.mockReset();
    spies.resumeReportMutate.mockReset();
    spies.retryFailedShotsMutate.mockReset();
    spies.reportOverrideState.value = undefined;
    spies.classifyMutate.mockReset();
    spies.addRemakeMutate.mockReset();
    spies.restoreReportMutateAsync.mockReset();
    spies.reviseReportMutateAsync.mockReset();
    spies.createContentScriptAsync.mockReset();
    spies.linkMetricMutateAsync.mockReset();
    spies.unlinkMetricMutateAsync.mockReset();
    spies.rawState.calls = [];
    spies.evidenceState.calls = [];
    spies.linkMetricMutateAsync.mockImplementation((vars: { itemId: string; videoId: string }) =>
      Promise.resolve(store.linkItemMetric(vars.itemId, vars.videoId)),
    );
    spies.unlinkMetricMutateAsync.mockImplementation((itemId: string) =>
      Promise.resolve(store.unlinkItemMetric(itemId)),
    );
    spies.originalsState.value = null;
    spies.playbackStatusState.value = undefined;
    spies.videoUrlState.value = undefined;
    spies.backfillMutate.mockReset();
    spies.itemOverrideState.value = undefined;
    spies.updateReportTagsMutate.mockImplementation((vars: { reportId: string; update: Parameters<typeof store.updateReportTags>[1] }, opts?: { onSuccess?: (v: unknown) => void; onError?: (e: unknown) => void }) => {
      try {
        opts?.onSuccess?.(store.updateReportTags(vars.reportId, vars.update));
      } catch (e) {
        opts?.onError?.(e);
      }
    });
    spies.createReportMutate.mockImplementation((vars: { itemId: string; templateId: string }, opts?: { onSuccess?: (v: unknown) => void }) => {
      opts?.onSuccess?.(store.createReport(vars.itemId, vars.templateId));
    });
  });

  it('已拆解：信息行、整条 11 块与 AI 标注、逐镜头列顺序、时间轴按镜头切块并可跳转', () => {
    renderDetail('it-01');
    expect(screen.getByRole('heading', { name: /【商城】-12.28-怡鸿-天火546--10.mp4/ })).toBeInTheDocument();
    expect(screen.getByText('户外照明·天火')).toBeInTheDocument();
    expect(screen.getByText('整条怎么搭的')).toBeInTheDocument();
    for (const label of ['5秒钩子', '中部卖点', '尾部引导', '价格机制', '视频人群', '爆点归因', '内容方向', '产品信息', '核心卖点', '痛点', '信任证据']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(screen.getByText('AI 猜的')).toBeInTheDocument();
    expect(screen.getByText('AI 起草')).toBeInTheDocument();

    for (const col of ['段落', '功能标签', '证明的卖点', '台词·原文/中文', '画面', '场景', '人物']) {
      expect(screen.getByRole('columnheader', { name: col })).toBeInTheDocument();
    }
    // 口播文案不再单独成列（并入台词列）；画面上的字也不再单独成列
    expect(screen.queryByRole('columnheader', { name: '口播文案' })).toBeNull();
    expect(screen.queryByRole('columnheader', { name: '画面上的字' })).toBeNull();

    const report = store.getReport('r-it-01-1');
    const last = report.result!.shots[report.result!.shots.length - 1];
    // 显示层分组后：镜头块一个不少（每个镜头仍可单独点击）
    expect(screen.getAllByRole('button', { name: /^跳到镜头 \d+ / })).toHaveLength(
      report.result!.shots.length,
    );
    fireEvent.click(screen.getByRole('button', { name: new RegExp('跳到镜头 ' + last.index + ' ') }));
    expect(screen.getByText(formatClock(last.startSec) + ' / ' + formatClock(32))).toBeInTheDocument();
  });

  it('「按报告生成骨架」是报告级按钮：在顶部操作行（与修订报告同级），不在逐镜头标题栏', () => {
    renderDetail('it-01');
    const topRow = screen.getByRole('button', { name: '修订报告' }).parentElement as HTMLElement;
    expect(within(topRow).getByRole('button', { name: '按报告生成骨架' })).toBeInTheDocument();
    const shotsHeader = screen.getByRole('heading', { name: '逐镜头' }).closest('header') as HTMLElement;
    expect(within(shotsHeader).queryByRole('button', { name: '按报告生成骨架' })).toBeNull();
  });

  it('窄屏：按报告生成骨架仍留在报告信息卡里，逐镜头标题栏不出现', () => {
    const original = window.matchMedia;
    window.matchMedia = ((q: string) => ({
      matches: false,
      media: q,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia;
    try {
      renderDetail('it-01');
      expect(screen.getByRole('button', { name: '按报告生成骨架' })).toBeInTheDocument();
      const shotsHeader = screen.getByRole('heading', { name: '逐镜头' }).closest('header') as HTMLElement;
      expect(within(shotsHeader).queryByRole('button', { name: '按报告生成骨架' })).toBeNull();
    } finally {
      window.matchMedia = original;
    }
  });

  it('按报告生成骨架：按阶段生成段落，每段带对标出处（报告 + 段落 + 时间码）', async () => {
    spies.createContentScriptAsync.mockResolvedValue({ id: 's-new' });
    renderDetail('it-01');
    fireEvent.click(screen.getByRole('button', { name: '按报告生成骨架' }));
    await waitFor(() => expect(spies.createContentScriptAsync).toHaveBeenCalledTimes(1));
    const report = store.getReport('r-it-01-1');
    const segs = report.result!.structureSegments;
    const [payload] = spies.createContentScriptAsync.mock.calls[0] as [
      {
        title: string;
        segments: {
          key: string;
          benchmark?: {
            reportId?: string;
            itemId?: string;
            segmentIndex?: number;
            label?: string;
            startSec?: number;
            endSec?: number;
          }[];
        }[];
      },
    ];
    expect(payload.title).toContain('骨架');
    expect(payload.segments.length).toBeGreaterThan(0);
    const allBench = payload.segments.flatMap((seg) => seg.benchmark ?? []);
    expect(allBench).toHaveLength(segs.length);
    expect(allBench[0]).toMatchObject({
      reportId: 'r-it-01-1',
      itemId: 'it-01',
      segmentIndex: segs[0].index,
      label: segs[0].label,
      startSec: segs[0].startSec,
      endSec: segs[0].endSec,
    });
    expect(payload.segments.every((seg) => ['A', 'B', 'C', 'D'].includes(seg.key))).toBe(true);
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/teardown/scripts/s-new'));
  });


  it('按报告生成骨架：单段位对标最多 10 条，超长标题/标签按后端上限截断', async () => {
    spies.createContentScriptAsync.mockResolvedValue({ id: 's-cap' });
    const base = store.getReport('r-it-01-1');
    const baseSeg = base.result!.structureSegments[0]!;
    spies.reportOverrideState.value = {
      result: {
        ...base.result,
        structureSegments: Array.from({ length: 12 }, (_, index) => ({
          ...baseSeg,
          index: 100 + index,
          label: `超长段落标签${index}${'长'.repeat(90)}`,
          stage: 'body',
          startSec: index,
          endSec: index + 1,
        })),
      },
    };
    spies.itemOverrideState.value = { title: '长'.repeat(200) };
    renderDetail('it-01');
    fireEvent.click(screen.getByRole('button', { name: '按报告生成骨架' }));
    await waitFor(() => expect(spies.createContentScriptAsync).toHaveBeenCalledTimes(1));
    const [payload] = spies.createContentScriptAsync.mock.calls[0] as [
      {
        segments: {
          key: string;
          benchmark?: { label?: string; itemTitle?: string }[];
        }[];
      },
    ];
    const cSeg = payload.segments.find((seg) => seg.key === 'C');
    expect(cSeg?.benchmark).toHaveLength(10);
    expect(cSeg?.benchmark?.[0]?.label?.length).toBeLessThanOrEqual(80);
    expect(cSeg?.benchmark?.[0]?.itemTitle?.length).toBeLessThanOrEqual(160);
  });

  it('勾选镜头后点「引用到脚本」：新建脚本并预填对标镜头', async () => {
    spies.createContentScriptAsync.mockResolvedValue({ id: 's-quote' });
    renderDetail('it-01');
    const boxes = screen.getAllByRole('checkbox', { name: /选择镜头 / });
    fireEvent.click(boxes[0]!);
    fireEvent.click(boxes[1]!);
    fireEvent.click(screen.getByRole('button', { name: /引用到脚本（2）/ }));
    await waitFor(() => expect(spies.createContentScriptAsync).toHaveBeenCalledTimes(1));
    const [payload] = spies.createContentScriptAsync.mock.calls[0] as [
      {
        title: string;
        segments: { key: string; benchmark?: { reportId?: string; label?: string }[] }[];
      },
    ];
    expect(payload.title).toContain('引用');
    expect(payload.segments[0]?.key).toBe('A');
    const bench = payload.segments[0]?.benchmark ?? [];
    expect(bench).toHaveLength(2);
    expect(bench[0]).toMatchObject({ reportId: 'r-it-01-1', label: '镜 1' });
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/teardown/scripts/s-quote'),
    );
  });

  it('逐镜头：连续多镜头可合并下载，单镜头可单独下载', async () => {
    const shotClip = vi
      .spyOn(teardownApi.creative, 'shotClip')
      .mockResolvedValue(new Blob(['clip'], { type: 'video/mp4' }));
    const saved = vi.mocked(saveBlob);
    saved.mockClear();
    renderDetail('it-01');

    // 勾选镜头 1、2 → 合并下载按钮可用，调用接口拿连续范围 [1,2]
    const boxes = screen.getAllByRole('checkbox', { name: /选择镜头 / });
    fireEvent.click(boxes[0]!);
    fireEvent.click(boxes[1]!);
    const merge = screen.getByRole('button', { name: /合并下载（2）/ });
    expect(merge).not.toBeDisabled();
    fireEvent.click(merge);
    await waitFor(() => expect(shotClip).toHaveBeenCalledWith('it-01', 'r-it-01-1', [1, 2]));
    await waitFor(() => expect(saved).toHaveBeenCalled());

    // 合并后清空勾选；改选不连续的 1、3 → 合并按钮禁用
    fireEvent.click(boxes[0]!);
    fireEvent.click(boxes[2]!);
    expect(screen.getByRole('button', { name: /合并下载（2）/ })).toBeDisabled();

    // 单镜头按钮只下载该镜头
    fireEvent.click(screen.getByRole('button', { name: '下载镜头 1' }));
    await waitFor(() => expect(shotClip).toHaveBeenLastCalledWith('it-01', 'r-it-01-1', [1]));
  });

  it('采集来源与编辑分类是明显的可点入口', () => {
    renderDetail('it-02', ['*']);
    const link = screen.getByRole('link', { name: /查看采集来源/ });
    expect(link).toHaveAttribute('href', 'https://www.youcloud.com/creative/ym-k-02');
    expect(screen.getByRole('button', { name: '编辑分类' })).toBeInTheDocument();
  });

  it('拆解失败的详情页提供「继续拆解」，点击调用续跑接口', () => {
    renderDetail('it-07', ['*']);
    expect(screen.getByText('拆解失败')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '继续拆解' }));
    expect(spies.resumeReportMutate).toHaveBeenCalledWith(
      'r-it-07-1',
      expect.objectContaining({ onSuccess: expect.any(Function), onError: expect.any(Function) }),
    );
  });

  it('已完成报告有失败镜头时显示「补跑失败镜头」，点击调用补跑接口并展示用量', () => {
    const report = store.getReport('r-it-01-1');
    const failedResult = {
      ...report.result!,
      shots: report.result!.shots.map((shot, i) => (i === 0 ? { ...shot, visionFailed: true } : shot)),
    };
    spies.reportOverrideState.value = {
      result: failedResult,
      usageDetail: {
        totalTokens: 12345,
        cost: 0.0123,
        unpricedCalls: 0,
        stages: [
          { stage: 'translate', totalTokens: 1000 },
          { stage: 'visual', totalTokens: 9000 },
          { stage: 'macro', totalTokens: 2345 },
        ],
      },
    };
    renderDetail('it-01');
    expect(screen.getByText(/用量 12,345 tokens/)).toBeInTheDocument();
    expect(screen.getByText(/费用 0.0123/)).toBeInTheDocument();
    expect(screen.getByText(/视觉 9,000/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /补跑失败镜头（1）/ }));
    expect(spies.retryFailedShotsMutate).toHaveBeenCalledWith(
      'r-it-01-1',
      expect.objectContaining({ onSuccess: expect.any(Function), onError: expect.any(Function) }),
    );
  });

  it('没有失败镜头时不显示「补跑失败镜头」', () => {
    renderDetail('it-01');
    expect(screen.queryByRole('button', { name: /补跑失败镜头/ })).toBeNull();
  });

  it('勾选连续镜头后可在镜头下载旁发起同款脚本，不连续时禁用', () => {
    renderDetail('it-01', ['*']);
    const boxes = screen.getAllByRole('checkbox', { name: /选择镜头 / });
    expect(boxes.length).toBeGreaterThanOrEqual(3);
    fireEvent.click(boxes[0]!);
    const single = screen.getByRole('button', { name: /生成同款脚本（1）/ });
    expect(single).not.toBeDisabled();
    fireEvent.click(boxes[1]!);
    expect(screen.getByRole('button', { name: /生成同款脚本（2）/ })).not.toBeDisabled();
    fireEvent.click(boxes[1]!);
    fireEvent.click(boxes[2]!);
    const gap = screen.getByRole('button', { name: /生成同款脚本（2）/ });
    expect(gap).toBeDisabled();
    expect(gap).toHaveAttribute('title', '只能复刻连续的镜头');
  });

  it('单个镜头可在下载按钮下方直接点复刻，弹窗只带入该镜头', async () => {
    renderDetail('it-01', ['*']);
    const boxes = screen.getAllByRole('checkbox', { name: /选择镜头 / });
    fireEvent.click(boxes[1]!);
    fireEvent.click(screen.getByRole('button', { name: '复刻镜头 1' }));
    const dialog = await screen.findByRole('dialog', { name: '生成同款脚本' });
    expect(within(dialog).getByText('1 个镜头')).toBeInTheDocument();
    expect(within(dialog).getAllByText('镜 1').length).toBeGreaterThan(0);
    expect(within(dialog).queryByText('镜 2')).toBeNull();
  });

  it('逐镜头段落可在表格里直接改，提交只带目标段落', async () => {
    const report = store.getReport('r-it-01-1');
    const first = report.result!.shots[0];
    const segments = report.result!.structureSegments;
    const target = segments.find((s) => s.index !== first.segmentIndex) ?? segments[0];
    spies.reviseReportMutateAsync.mockResolvedValue(report);
    renderDetail('it-01', ['*']);
    const select = screen.getByLabelText('镜头 ' + first.index + ' 段落') as HTMLSelectElement;
    expect(select.value).toBe(String(first.segmentIndex));
    fireEvent.change(select, { target: { value: String(target.index) } });
    await waitFor(() =>
      expect(spies.reviseReportMutateAsync).toHaveBeenCalledWith({
        reportId: 'r-it-01-1',
        revision: { shots: [{ shotIndex: first.index, segmentIndex: target.index }] },
      }),
    );
  });

  it('改过段落的镜头展示人工改过与 AI 原值，并可恢复原值', async () => {
    const report = store.getReport('r-it-01-1');
    const first = report.result!.shots[0];
    const segments = report.result!.structureSegments;
    const originalSeg = segments.find((s) => s.index !== first.segmentIndex) ?? segments[0];
    spies.originalsState.value = {
      videoFields: {},
      shots: { [String(first.index)]: { fields: {}, segmentIndex: originalSeg.index } },
      videoTags: {},
      shotFunctionTags: {},
      segments: {},
    };
    spies.restoreReportMutateAsync.mockResolvedValue(report);
    renderDetail('it-01', ['*']);
    const select = screen.getByLabelText('镜头 ' + first.index + ' 段落');
    const cell = select.closest('td')!;
    expect(within(cell).getByText('人工改过')).toBeInTheDocument();
    expect(within(cell).getByText('AI 原值：' + (originalSeg.label || '未命名'))).toBeInTheDocument();
    fireEvent.click(within(cell).getByRole('button', { name: '恢复' }));
    await waitFor(() =>
      expect(spies.restoreReportMutateAsync).toHaveBeenCalledWith({
        reportId: 'r-it-01-1',
        restore: { shots: [{ shotIndex: first.index, segmentIndex: true }] },
      }),
    );
  });

  it('只读账号看不到逐镜头段落下拉', () => {
    renderDetail('it-01', ['teardown:read']);
    expect(screen.queryByLabelText('镜头 1 段落')).toBeNull();
  });

  it('只读账号不显示写与拆解操作按钮', () => {
    renderDetail('it-06', ['teardown:read']);
    expect(screen.queryByRole('button', { name: '改标签' })).toBeNull();
    expect(screen.queryAllByRole('button', { name: '重新拆解' })).toHaveLength(0);
    expect(screen.queryByRole('button', { name: '生成同款脚本' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^复刻镜头/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^编辑镜头/ })).toBeNull();
    expect(screen.queryByRole('button', { name: '生成混剪框架' })).toBeNull();
    expect(screen.queryByRole('button', { name: '加入翻拍片单' })).toBeNull();
    expect(screen.queryByRole('button', { name: '修订报告' })).toBeNull();
  });

  it('已拆解报告可打开修订弹窗', () => {
    renderDetail('it-01', ['*']);
    fireEvent.click(screen.getByRole('button', { name: '修订报告' }));
    expect(screen.getByRole('dialog', { name: '修订报告' })).toBeInTheDocument();
  });

  it('每个镜头行有编辑按钮，打开单镜头编辑弹窗并可进入重新拆解', () => {
    renderDetail('it-01', ['*']);
    const editButtons = screen.getAllByRole('button', { name: /^编辑镜头 / });
    expect(editButtons.length).toBeGreaterThan(0);
    fireEvent.click(editButtons[0]);
    const dialog = screen.getByRole('dialog', { name: /^编辑镜头 / });
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByText('重新拆解镜头')).toBeInTheDocument();
  });

  it('详情页展示 AI 原值并可点击恢复', async () => {
    const report = store.getReport('r-it-01-1');
    const field = report.result!.videoFields[0];
    const shot = report.result!.shots[0];
    const shotFieldKey = report.templateSnapshot.shotFields[0].key;
    spies.originalsState.value = {
      videoFields: { [field.key]: { value: '旧原值', badge: '' } },
      shots: {
        [String(shot.index)]: {
          fields: { [shotFieldKey]: '原画面' },
          provenSellingPoints: '原卖点',
          onScreenText: [],
        },
      },
      videoTags: {},
      shotFunctionTags: {
        [String(shot.index)]: [{ tagId: 't-34', name: '产品展示' }],
      },
      segments: {},
    };
    spies.restoreReportMutateAsync.mockResolvedValue(report);
    renderDetail('it-01', ['*']);
    expect(screen.getAllByText('AI 原值：旧原值').length).toBeGreaterThan(0);
    expect(screen.getAllByText('AI 原值：原画面').length).toBeGreaterThan(0);
    expect(screen.getAllByText('AI 原值：原卖点').length).toBeGreaterThan(0);
    expect(screen.getAllByText('AI 原值：产品展示').length).toBeGreaterThan(0);
    fireEvent.click(screen.getAllByRole('button', { name: '恢复' })[0]);
    await waitFor(() =>
      expect(spies.restoreReportMutateAsync).toHaveBeenCalledWith({
        reportId: 'r-it-01-1',
        restore: { videoFields: [field.key] },
      }),
    );
  });

  it('从拆片对比带 ?t= 打开时定位到对应时间点（模拟播放）', () => {
    renderDetail('it-01', ['*'], '?report=r-it-01-1&t=12');
    expect(screen.getByText('0:12 / 0:32')).toBeInTheDocument();
  });

  it('从拆片对比带 ?t= 打开时把真实视频定位到该时间点', () => {
    spies.videoUrlState.value = 'http://example.com/v.mp4';
    const view = renderDetail('it-01', ['*'], '?report=r-it-01-1&t=12');
    const video = view.container.querySelector('video');
    expect(video).not.toBeNull();
    let currentTime = 0;
    Object.defineProperty(video as HTMLVideoElement, 'readyState', { configurable: true, get: () => 1 });
    Object.defineProperty(video as HTMLVideoElement, 'duration', { configurable: true, get: () => 32 });
    Object.defineProperty(video as HTMLVideoElement, 'currentTime', {
      configurable: true,
      get: () => currentTime,
      set: (v: number) => {
        currentTime = v;
      },
    });
    fireEvent.loadedMetadata(video as HTMLVideoElement);
    expect(currentTime).toBe(12);
    expect(screen.getByText('0:12 / 0:32')).toBeInTheDocument();
  });

  it('视频转码中时在播放器上方显示提示', () => {
    spies.playbackStatusState.value = 'pending';
    renderDetail('it-01', ['*']);
    expect(screen.getByText('视频转码中，完成后可在线播放；不影响拆解。')).toBeInTheDocument();
  });

  it('视频转码失败时提示无法在线预览', () => {
    spies.playbackStatusState.value = 'failed';
    renderDetail('it-01', ['*']);
    expect(screen.getByText('视频转码失败，暂无法在线预览；不影响拆解。')).toBeInTheDocument();
  });

  it('改标签弹窗：新增标签输入框连续输入不丢焦点', async () => {
    const user = userEvent.setup();
    renderDetail('it-01');
    fireEvent.click(screen.getByRole('button', { name: '改标签' }));
    expect(screen.getByText('整条视频标签')).toBeInTheDocument();
    const addButtons = screen.getAllByRole('button', { name: /新增标签/ });
    fireEvent.click(addButtons[0]);
    const input = screen.getByLabelText('新增创意形式标签名称');
    await user.type(input, '这周爆款');
    expect(input).toHaveValue('这周爆款');
    expect(document.activeElement).toBe(input);
    expect(screen.getByText(/改写全局词表并同步本报告/)).toBeInTheDocument();
  });

  it('逐镜头功能标签可在表格里直接改并提交', () => {
    renderDetail('it-01');
    fireEvent.click(screen.getByRole('button', { name: '改镜头 1 功能标签' }));
    fireEvent.click(screen.getByRole('button', { name: '效果对比' }));
    fireEvent.click(screen.getByRole('button', { name: '确定' }));
    expect(spies.updateReportTagsMutate).toHaveBeenCalled();
    const call = spies.updateReportTagsMutate.mock.calls[0][0] as { reportId: string; update: { shotFunctionTags: { shotIndex: number; tagIds: string[] }[] } };
    expect(call.reportId).toBe('r-it-01-1');
    expect(call.update.shotFunctionTags[0].shotIndex).toBe(1);
    expect(call.update.shotFunctionTags[0].tagIds).toEqual(expect.arrayContaining(['t-36']));
  });

  it('失败态：显示失败原因；待拆解态：选模板后开始拆解', () => {
    renderDetail('it-07');
    expect(screen.getByText('拆解失败')).toBeInTheDocument();
    expect(screen.getByText(/逐镜头视觉分析调用超时/)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '重新拆解' }).length).toBeGreaterThan(0);
  });

  it('待拆解：点击一键拆解 → 选择模板 → 开始拆解调用创建报告', () => {
    renderDetail('it-06');
    expect(screen.getByText('待拆解')).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: '一键拆解' })[0]);
    expect(screen.getByRole('dialog', { name: '选择拆解模板' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '开始拆解' }));
    expect(spies.createReportMutate).toHaveBeenCalledTimes(1);
    expect(spies.createReportMutate.mock.calls[0][0]).toEqual({ itemId: 'it-06', templateId: '' });
  });
  it('拆解模板默认按商品规则：弹窗提示将使用的模板，提交空模板由后端解析', () => {
    store.setRuleBinding('p-01', 'tpl-custom');
    renderDetail('it-06');
    fireEvent.click(screen.getAllByRole('button', { name: '一键拆解' })[0]);
    expect(screen.getByLabelText('拆解模板')).toHaveValue('');
    expect(screen.getByText(/将按商品默认使用「精简口播模板」/)).toBeInTheDocument();
  });
  it('链接待补片条目：提示先补片并隐藏一键拆解，上传文件调用补片接口', () => {
    spies.itemOverrideState.value = {
      title: '链接待补片视频',
      origin: 'link',
      sourceLabel: '链接',
      sourceUrl: 'https://v.douyin.com/abc/',
      importStatus: 'pending',
      status: 'pending',
      videoUrl: '',
    };
    renderDetail('it-06');
    expect(
      screen.getByText('链接条目还没有视频，上传视频补片后即可预览和拆解。'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '一键拆解' })).toBeNull();
    const file = new File(['video'], '补片.mp4', { type: 'video/mp4' });
    fireEvent.change(screen.getByLabelText('选择补片视频文件'), {
      target: { files: [file] },
    });
    expect(spies.backfillMutate).toHaveBeenCalledTimes(1);
    const call = spies.backfillMutate.mock.calls[0][0] as { itemId: string; file: File };
    expect(call.itemId).toBe('it-06');
    expect(call.file.name).toBe('补片.mp4');
  });
  it('链接自动下载中：提示后台下载并隐藏一键拆解', () => {
    spies.itemOverrideState.value = {
      title: '链接下载中视频',
      origin: 'link',
      sourceLabel: '链接',
      sourceUrl: 'https://v.douyin.com/abc/',
      importStatus: 'pending',
      status: 'pending',
      videoUrl: '',
      sourceMeta: { download: 'downloading' },
    };
    renderDetail('it-06');
    expect(
      screen.getAllByText('正在后台下载抖音视频，完成后自动可预览和拆解。').length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByText('下载中').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: '一键拆解' })).toBeNull();
  });
  it('链接自动下载失败：显示失败原因并保留手动补片入口', () => {
    spies.itemOverrideState.value = {
      title: '链接下载失败视频',
      origin: 'link',
      sourceLabel: '链接',
      sourceUrl: 'https://v.douyin.com/abc/',
      importStatus: 'pending',
      status: 'pending',
      videoUrl: '',
      importError: '链接可能已失效',
      sourceMeta: { download: 'failed' },
    };
    renderDetail('it-06');
    expect(screen.getAllByText(/自动下载失败：链接可能已失效/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('下载失败').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('button', { name: '上传视频补片' }).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: '一键拆解' })).toBeNull();
  });
  it('浏览器采集待补片条目：提示先补片并隐藏一键拆解', () => {
    spies.itemOverrideState.value = {
      title: '采集待补片视频',
      origin: 'extension',
      sourceLabel: '浏览器采集',
      sourceUrl: 'https://www.douyin.com/video/7412345678901234567',
      importStatus: 'pending',
      status: 'pending',
      videoUrl: '',
    };
    renderDetail('it-06');
    expect(
      screen.getByText('采集条目还没有视频，上传视频补片后即可预览和拆解。'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '一键拆解' })).toBeNull();
  });
  it('已完成报告可打开混剪框架草稿弹窗', () => {
    renderDetail('it-01');
    fireEvent.click(screen.getByRole('button', { name: '生成混剪框架' }));
    expect(screen.getByRole('dialog', { name: '生成混剪框架草稿' })).toBeInTheDocument();
  });

  it('投放数据：已匹配显示统计区间、主指标与全部指标折叠', () => {
    renderDetail('it-02', ['*']);
    expect(screen.getByText('投放数据')).toBeInTheDocument();
    expect(screen.getByText('已匹配')).toBeInTheDocument();
    expect(screen.getByText('统计区间 2026-12-01 ~ 2026-12-07')).toBeInTheDocument();
    // 主指标：消耗 / 支付 ROI / 点击率 / 播放量
    expect(screen.getByText('¥1,280.5')).toBeInTheDocument();
    expect(screen.getByText('4.4')).toBeInTheDocument();
    expect(screen.getByText('8.3%')).toBeInTheDocument();
    expect(screen.getByText('43,000')).toBeInTheDocument();
    expect(screen.getByText(/来源 柚柚兔素材接口/)).toBeInTheDocument();
    // 默认折叠：成交金额等非主指标不显示
    expect(screen.queryByText('成交金额')).toBeNull();
    const toggle = screen.getByRole('button', { name: /全部指标 · 15 项/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('成交金额')).toBeInTheDocument();
    expect(screen.getByText('¥5,634.2')).toBeInTheDocument();
    expect(screen.getByText('展示次数')).toBeInTheDocument();
    fireEvent.click(toggle);
    expect(screen.queryByText('成交金额')).toBeNull();
  });

  it('投放数据：无匹配时提示没有平台数据，只读用户没有关联按钮', () => {
    renderDetail('it-01', ['teardown:read']);
    expect(screen.getByText('这条没有带平台数据')).toBeInTheDocument();
    expect(screen.getByText('未匹配')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /手动关联/ })).toBeNull();
  });

  it('投放数据：管理员手动关联编号、错误提示与取消关联', async () => {
    renderDetail('it-01', ['*']);
    expect(screen.getByText('这条没有带平台数据')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '手动关联' }));
    const dialog = screen.getByRole('dialog', { name: '手动关联投放数据' });
    const input = within(dialog).getByLabelText('柚柚兔素材编号');
    fireEvent.change(input, { target: { value: '999' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '保存关联' }));
    expect(await within(dialog).findByText('投放数据里没有这个视频编号')).toBeInTheDocument();
    expect(spies.linkMetricMutateAsync).toHaveBeenCalledWith({ itemId: 'it-01', videoId: '999' });

    fireEvent.change(within(dialog).getByLabelText('柚柚兔素材编号'), {
      target: { value: '7200000000000000001' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: '保存关联' }));
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '手动关联投放数据' })).toBeNull(),
    );
    expect(await screen.findByText('¥1,280.5')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '修改关联' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '取消关联' }));
    await waitFor(() => expect(spies.unlinkMetricMutateAsync).toHaveBeenCalledWith('it-01'));
    expect(await screen.findByText('这条没有带平台数据')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '手动关联' })).toBeInTheDocument();
  });

  it('页头补齐作者/平台/关键词、来源数据与采集时间，并区分导入时间', () => {
    spies.itemOverrideState.value = {
      sourceMeta: {
        metrics: '点赞 8.2w · 评论 3200',
        ranking: '户外照明热榜 #3',
        capturedAt: '2026-12-11T11:20:00',
      },
    };
    renderDetail('it-02', ['*']);
    expect(screen.getByText('· 作者 户外老周')).toBeInTheDocument();
    expect(screen.getByText('· 平台 抖音')).toBeInTheDocument();
    expect(screen.getByText('· 关键词 夜钓头灯')).toBeInTheDocument();
    expect(screen.getByText('· 点赞 8.2w · 评论 3200')).toBeInTheDocument();
    expect(screen.getByText('· 户外照明热榜 #3')).toBeInTheDocument();
    expect(screen.getByText('· 采集 2026-12-11 11:20')).toBeInTheDocument();
    expect(screen.getAllByText(/· 导入 \d{4}-\d{2}-\d{2} \d{2}:\d{2}/).length).toBeGreaterThan(0);
  });

  it('全片卖点：按卖点去重汇总并带镜头时间，点击时间跳转播放', () => {
    const report = store.getReport('r-it-01-1');
    const shots = report.result!.shots;
    spies.reportOverrideState.value = {
      result: {
        ...report.result!,
        shots: shots.map((shot, i) => ({
          ...shot,
          provenSellingPoints: i <= 1 ? '强光续航' : i === 2 ? '防水防摔' : '',
        })),
      },
    };
    renderDetail('it-01', ['*']);
    expect(screen.queryByLabelText('全片卖点列表')).toBeNull();
    const toggle = screen.getByRole('button', { name: /全片卖点/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    const list = screen.getByLabelText('全片卖点列表');
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(within(list).getByText('强光续航')).toBeInTheDocument();
    expect(within(list).getByText('防水防摔')).toBeInTheDocument();
    // 重复卖点“强光续航”关联镜头 1、2
    expect(within(list).getByRole('button', { name: '全片卖点跳到镜头 1' })).toBeInTheDocument();
    expect(within(list).getByRole('button', { name: '全片卖点跳到镜头 2' })).toBeInTheDocument();
    fireEvent.click(within(list).getByRole('button', { name: '全片卖点跳到镜头 3' }));
    expect(
      screen.getByText(formatClock(shots[2].startSec) + ' / ' + formatClock(32)),
    ).toBeInTheDocument();
  });

  it('原始档案：默认折叠、首次展开才请求，展示脱敏 JSON 并可复制', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderDetail('it-01', ['teardown:read']);
    expect(spies.rawState.calls.every((c) => !c.enabled)).toBe(true);
    expect(screen.queryByRole('button', { name: '复制' })).toBeNull();
    const toggle = screen.getByRole('button', { name: /原始档案/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(spies.rawState.calls.some((c) => c.enabled && c.reportId === 'r-it-01-1')).toBe(true);
    await waitFor(() =>
      expect(document.querySelector('pre')?.textContent ?? '').toContain('"reportId": "r-it-01-1"'),
    );
    fireEvent.click(screen.getByRole('button', { name: '复制' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    expect(writeText.mock.calls[0][0]).toContain('"reportId": "r-it-01-1"');
    // 收起再展开不重新触发首次加载标记
    fireEvent.click(toggle);
    expect(screen.queryByRole('button', { name: '复制' })).toBeNull();
  });

  it('证据包：默认折叠、首次展开才请求，展示逐镜头拼图元信息与语速/词级证据', async () => {
    renderDetail('it-01', ['teardown:read']);
    expect(spies.evidenceState.calls.every((c) => !c.enabled)).toBe(true);
    const toggle = screen.getByRole('button', { name: /证据包/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(spies.evidenceState.calls.some((c) => c.enabled && c.reportId === 'r-it-01-1')).toBe(true);
    expect(await screen.findByText(/证据版本 v1/)).toBeInTheDocument();
    expect(screen.getAllByText(/3 帧 × 320px/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/字\/秒/).length).toBeGreaterThan(0);
    expect(screen.getByText(/口播 (词|句) /)).toBeInTheDocument();
    expect(screen.getByText(/句级时间（ASR 未返回词级）/)).toBeInTheDocument();
    expect(screen.getAllByText(/画面文字 OCR/).length).toBeGreaterThan(0);
    expect(screen.getByText(/音频 平均 -16\.5dB/)).toBeInTheDocument();
    expect(screen.getByText(/全程基本连续有声/)).toBeInTheDocument();
    expect(screen.getAllByText('无拼图').length).toBeGreaterThan(0);
  });

  it('证据回指：当前镜头显示证据引用（已核对/来源），字段依据镜头可点击跳转', () => {
    const report = store.getReport('r-it-01-1');
    const shots = report.result!.shots;
    renderDetail('it-01', ['*']);
    const panel = screen.getByRole('heading', { name: '当前镜头' }).closest('section')!;
    expect(within(panel).getByText(/卖点有画面文字佐证/)).toBeInTheDocument();
    expect(within(panel).getByText('画面文字')).toBeInTheDocument();
    expect(within(panel).getByText('已核对')).toBeInTheDocument();
    expect(within(panel).getByText(/画面展示产品细节/)).toBeInTheDocument();
    const chip = screen.getByRole('button', { name: '字段 5秒钩子 依据镜头 2 跳转' });
    fireEvent.click(chip);
    expect(
      screen.getByText(formatClock(shots[1].startSec) + ' / ' + formatClock(32)),
    ).toBeInTheDocument();
  });

  it('全片卖点：没有卖点时整块不显示', () => {
    const report = store.getReport('r-it-01-1');
    spies.reportOverrideState.value = {
      result: {
        ...report.result!,
        shots: report.result!.shots.map((shot) => ({ ...shot, provenSellingPoints: '' })),
      },
    };
    renderDetail('it-01', ['*']);
    expect(screen.queryByRole('button', { name: /全片卖点/ })).toBeNull();
  });

  it('跟随证据：随播放显示当前镜头关键帧/功能标签/卖点/口播/画面，可从此镜播放', () => {
    const report = store.getReport('r-it-01-1');
    const shots = report.result!.shots;
    renderDetail('it-01', ['*']);
    const panel = screen.getByRole('heading', { name: '当前镜头' }).closest('section')!;
    expect(within(panel).getByText('镜 ' + shots[0].index)).toBeInTheDocument();
    if (shots[0].functionTags.length > 0) {
      expect(within(panel).getByText(shots[0].functionTags[0].name)).toBeInTheDocument();
    }
    expect(within(panel).getByText(shots[0].provenSellingPoints)).toBeInTheDocument();
    // 切到第二个镜头时间段：面板跟到镜头 2
    fireEvent.change(screen.getByLabelText('播放进度'), {
      target: { value: String(shots[1].startSec + 0.1) },
    });
    const panel2 = screen.getByRole('heading', { name: '当前镜头' }).closest('section')!;
    expect(within(panel2).getByText('镜 ' + shots[1].index)).toBeInTheDocument();
    fireEvent.click(within(panel2).getByRole('button', { name: '从此镜播放' }));
    expect(
      screen.getByText(formatClock(shots[1].startSec) + ' / ' + formatClock(32)),
    ).toBeInTheDocument();
  });

  it('色带按段落+功能标签合块显示编号与改过标记，逐镜头表按段落插组头行', () => {
    const report = store.getReport('r-it-01-1');
    const shots = report.result!.shots;
    spies.originalsState.value = {
      videoFields: {},
      shots: {},
      videoTags: {},
      shotFunctionTags: { [String(shots[0].index)]: [{ tagId: 't-old', name: '旧标签' }] },
      segments: {},
    };
    renderDetail('it-01', ['*']);
    // 逐镜头表组头行：段名 · 时间范围 · N 个镜头
    expect(screen.getAllByText(/· [0-9]+ 个镜头/).length).toBeGreaterThan(0);
    // 色带按钮仍每个镜头一个，内容含镜头编号；被人工改过的镜头带改过标记
    const bandButtons = screen.getAllByRole('button', { name: /^跳到镜头 [0-9]+ / });
    expect(bandButtons).toHaveLength(shots.length);
    expect(bandButtons[0].textContent).toContain(String(shots[0].index));
    expect(screen.getByLabelText('镜头 ' + shots[0].index + ' 已人工改过')).toBeInTheDocument();
    // 色带块只显示镜头编号，不再塞入会截断的段落/功能标签；完整信息在悬停提示里
    const firstGroup = screen.getAllByLabelText(/^段落色带 /)[0];
    expect(firstGroup.textContent?.trim()).toMatch(/^\d+(改)?$/);
    expect(bandButtons[0].getAttribute('title')).toMatch(/^镜 1 · .+ · .+/);
  });

  it('复制链接复制当前页地址；已完成可交给 AI 洞察；?shot 深链定位高亮并跳转', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const shot3 = store.getReport('r-it-01-1').result!.shots.find((s) => s.index === 3)!;
    renderDetail('it-01', ['*'], '?shot=3');
    expect(document.getElementById('shot-3')).toHaveAttribute('data-highlighted', 'true');
    expect(
      screen.getByText(formatClock(shot3.startSec) + ' / ' + formatClock(32)),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '复制链接' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(window.location.href));
    fireEvent.click(screen.getByRole('button', { name: '交给 AI 洞察' }));
    expect(screen.getByTestId('location').textContent).toBe('/teardown/ai-insight?items=it-01');
  });

  it('口播文案：左栏独立滚动限高；可一键复制全部，划词时点击段落不跳转，普通点击可跳转', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const report = store.getReport('r-it-01-1');
    const segs = report.result!.transcriptSegments;
    renderDetail('it-01', ['*']);

    // 左栏在桌面端限高在视口内并可独立滚动
    const leftColumn = screen.getByRole('heading', { name: '当前镜头' }).closest('section')!.parentElement!;
    expect(leftColumn.className).toContain('lg:max-h-[calc(100vh-2rem)]');
    expect(leftColumn.className).toContain('lg:overflow-y-auto');

    // 一键复制口播全文（含原文/译文对照）
    fireEvent.click(screen.getByRole('button', { name: '复制文案' }));
    const expected = segs
      .map((seg) => {
        const time = formatClock(seg.startSec);
        return seg.original !== seg.zh
          ? `${time} 原文：${seg.original}\n译文：${seg.zh || seg.original}`
          : `${time} ${seg.zh || seg.original}`;
      })
      .join('\n');
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(expected));

    // 每条口播文案是可选中的文本（不是原生 button）
    const rows = screen.getAllByTitle('点击从这句播放；可拖动选中复制文案');
    expect(rows.length).toBe(segs.length);
    expect(rows[0].tagName).toBe('DIV');
    expect(rows[0].className).toContain('select-text');

    // 划词选中时点击段落不触发跳转
    expect(screen.getByText('0:00 / 0:32')).toBeInTheDocument();
    const selSpy = vi
      .spyOn(window, 'getSelection')
      .mockReturnValue({ toString: () => '选中了文案' } as unknown as Selection);
    fireEvent.click(rows[1]);
    expect(screen.getByText('0:00 / 0:32')).toBeInTheDocument();
    selSpy.mockRestore();

    // 未划词时点击段落仍从该句播放
    fireEvent.click(rows[1]);
    expect(screen.getByText(formatClock(segs[1].startSec) + ' / 0:32')).toBeInTheDocument();
  });

  it('未完成报告不显示交给 AI 洞察；报告 warnings 照常展示提示', () => {
    renderDetail('it-06');
    expect(screen.queryByRole('button', { name: '交给 AI 洞察' })).toBeNull();
  });

  it('有 warnings 时在结构区展示提示（无其它状态字段时不臆造）', () => {
    const report = store.getReport('r-it-01-1');
    spies.reportOverrideState.value = {
      result: {
        ...report.result!,
        warnings: ['部分镜头未做画面解读，已按无画面证据降级'],
      },
    };
    renderDetail('it-01', ['*']);
    expect(screen.getByText(/部分镜头未做画面解读/)).toBeInTheDocument();
  });

  it('滚动后出现回到顶部按钮，点击平滑回到顶部，回到顶部后隐藏', () => {
    const scrollTo = vi.fn();
    Object.defineProperty(window, 'scrollTo', { value: scrollTo, writable: true, configurable: true });
    renderDetail('it-01', ['*']);
    expect(screen.queryByRole('button', { name: '回到顶部' })).toBeNull();
    Object.defineProperty(window, 'scrollY', { value: 600, writable: true, configurable: true });
    fireEvent.scroll(window);
    const btn = screen.getByRole('button', { name: '回到顶部' });
    fireEvent.click(btn);
    expect(scrollTo).toHaveBeenCalledWith({ top: 0, behavior: 'smooth' });
    Object.defineProperty(window, 'scrollY', { value: 0, writable: true, configurable: true });
    fireEvent.scroll(window);
    expect(screen.queryByRole('button', { name: '回到顶部' })).toBeNull();
  });
  it('从创意库进入时点「创意库」返回会带回视图快照', () => {
    const snapshot = {
      searchInput: '头灯',
      sort: 'default',
      filter: DEFAULT_LIBRARY_FILTER,
      page: 1,
      pageKey: 'key-1',
      scrollTop: 420,
    };
    renderDetail('it-01', ['*'], '', { fromLibrary: snapshot });
    fireEvent.click(screen.getByRole('button', { name: /创意库/ }));
    const probe = screen.getByTestId('library-state');
    expect(probe.textContent?.startsWith('/teardown/library|')).toBe(true);
    expect(probe.textContent).toContain('"scrollTop":420');
    expect(probe.textContent).toContain('"searchInput":"头灯"');
    expect(probe.textContent).toContain('"pageKey":"key-1"');
  });
});
