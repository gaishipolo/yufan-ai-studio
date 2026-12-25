import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  AgentCiteCard,
  AgentInsight,
  AgentMessage,
  AgentThread,
  AgentThreadSummary,
  CreativeItemView,
  InsightOverview,
  InsightStats,
} from '@app/entities/teardown/model/types';
import InsightPage from './InsightPage';

const spies = vi.hoisted(() => ({
  mutate: vi.fn(),
  refetch: vi.fn(),
  overview: { current: null as InsightOverview | null },
  isPending: { current: false },
  filter: { current: null as unknown },
  agentThreads: { current: [] as AgentThreadSummary[] },
  agentSaved: { current: [] as AgentInsight[] },
  agentThreadMap: { current: {} as Record<string, AgentThread> },
  createAgentMutate: vi.fn(),
  askAgentMutate: vi.fn(),
  deleteAgentMutate: vi.fn(),
  createAgentPending: { current: false },
  askAgentPending: { current: false },
  creativeItems: { current: [] as CreativeItemView[] },
}));

vi.mock('@/entities/model/api/model.queries', () => ({
  useModels: () => [],
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useInsightOverview: (filter?: unknown) => {
    spies.filter.current = filter;
    return {
      data: spies.overview.current,
      isLoading: false,
      isError: false,
      error: null,
      refetch: spies.refetch,
    };
  },
  useGenerateInsight: () => ({ mutate: spies.mutate, isPending: spies.isPending.current }),
  teardownKeys: {
    insightAgentSaved: ['teardown', 'insight-agent', 'saved'],
    insightAgentThreads: ['teardown', 'insight-agent', 'threads'],
  },
  useAgentThreads: () => ({ data: spies.agentThreads.current }),
  useAgentSavedInsights: () => ({ data: spies.agentSaved.current }),
  useAgentThread: (id?: string) => ({
    data: id ? spies.agentThreadMap.current[id] ?? null : null,
    isLoading: false,
    refetch: vi.fn(),
  }),
  useCreateAgentThread: () => ({
    mutate: spies.createAgentMutate,
    isPending: spies.createAgentPending.current,
  }),
  useAskAgentThread: () => ({
    mutate: spies.askAgentMutate,
    isPending: spies.askAgentPending.current,
  }),
  useDeleteAgentThread: () => ({ mutate: spies.deleteAgentMutate, isPending: false }),
  useProducts: () => ({ data: [{ id: 'p-1', name: '夜钓灯', note: '' }] }),
  useCreativeItems: () => ({ data: spies.creativeItems.current }),
  useCompetitors: () => ({ data: [{ id: 'c-1', name: '竞品甲', status: 'active' }] }),
  useReportScripts: () => ({ data: [], isLoading: false, isError: false }),
  useCreateScript: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUpdateScript: () => ({ mutateAsync: vi.fn(), isPending: false }),
  // TeardownShell 的弹窗所依赖的 hooks
  useYoumiStatus: () => ({ data: { status: 'connected' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBackfillCreative: () => ({ mutate: vi.fn(), isPending: false }),
  useLanAddress: (path: string) => ({ data: { url: 'http://localhost:5173' + path, candidates: [] } }),
}));

const BASE_STATS: InsightStats = {
  totalVideos: 2,
  totalShots: 12,
  totalSegments: 18,
  stageCounts: [
    { stage: 'opening', label: '开头', count: 4 },
    { stage: 'middle', label: '中段', count: 9 },
    { stage: 'ending', label: '结尾', count: 3 },
    { stage: 'unmarked', label: '未标阶段', count: 2 },
  ],
  segments: [
    { tagId: 't-04', label: '引出产品', stage: 'opening', count: 2 },
    { tagId: 't-05', label: '价格福利', stage: 'middle', count: 1 },
  ],
  videoTags: [{ groupId: 'g-form', groupName: '创意形式', tags: [{ tagId: 't-01', name: '口播', count: 2 }] }],
  functionTags: [{ tagId: 't-34', name: '产品展示', count: 5 }],
  structures: [{ formula: '引出产品（开头） → 价格福利（中段）', count: 1, titles: ['夜钓实测'] }],
  videos: [
    { itemId: 'it-1', reportId: 'r-1', title: '夜钓实测', durationSec: 17 },
    { itemId: 'it-2', reportId: 'r-2', title: '露营开箱', durationSec: 65 },
  ],
};

const SUMMARY: NonNullable<InsightOverview['summary']> = {
  summary: '这批视频普遍用痛点开场，再给实测证据。',
  patterns: [
    { title: '痛点开场', detail: '前三秒直接抛出夜间看不清的问题', evidence: ['夜钓实测'] },
  ],
  learnings: ['先给结果再解释', '用真实场景做证明'],
  model: 'fake/text-model',
  createdAt: '2026-12-15T10:00:00Z',
};

function setOverview(summary: InsightOverview['summary'] = null, stats: InsightStats = BASE_STATS) {
  spies.overview.current = { stats, summary, fingerprint: 'fp-1' };
}

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="location">{loc.pathname + loc.search}</div>;
}

function renderPage(permissions: string[] = ['*'], initialEntry = '/teardown/ai-insight') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AccessProvider subject={{ ...GUEST_SUBJECT, permissions }}>
        <MemoryRouter initialEntries={[initialEntry]}>
          <Routes>
            <Route path="/teardown/ai-insight" element={<InsightPage />} />
            <Route path="/teardown/items/:itemId" element={<LocationProbe />} />
          </Routes>
        </MemoryRouter>
      </AccessProvider>
    </QueryClientProvider>,
  );
}

const AGENT_CARD: AgentCiteCard = {
  key: '[[r-1#1]]',
  marker: '[[r-1#1]]',
  reportId: 'r-1',
  itemId: 'it-1',
  title: '夜钓实测',
  ownershipKind: 'self',
  fromShot: 1,
  toShot: 1,
  startSec: 0,
  endSec: 3,
  transcript: '开头台词',
  provenSellingPoints: '夜钓看得清',
  onScreenText: '限时',
  reason: '开头先抛痛点',
};

const AGENT_MESSAGE: AgentMessage = {
  id: 'm-1',
  threadId: 't-1',
  turnIndex: 1,
  question: '这批视频有什么共性？',
  answer: '共性：开头先抛痛点 [[r-1#1]]。',
  status: 'succeeded',
  errorMessage: '',
  model: 'fake/model',
  cards: [AGENT_CARD],
  badCites: ['[[bad#9]]'],
  warnings: ['已剔除无效引用：[[bad#9]]'],
  steps: [{ name: 'list_videos', label: '列视频', argsBrief: '', state: 'done' }],
  llmCalls: 2,
  usage: { promptTokens: 10, completionTokens: 20, totalTokens: 30 },
  durationMs: 12,
  createdAt: '2026-12-16T09:00:00Z',
  finishedAt: '2026-12-16T09:01:00Z',
};

const AGENT_THREAD: AgentThread = {
  id: 't-1',
  title: '夜钓开场问题',
  scopeProductId: '',
  scopeCompetitorId: '',
  scopeOwnershipKind: '',
  createdAt: '2026-12-16T09:00:00Z',
  updatedAt: '2026-12-16T09:01:00Z',
  messages: [AGENT_MESSAGE],
};

const AGENT_THREAD_SUMMARY: AgentThreadSummary = {
  id: 't-1',
  title: '夜钓开场问题',
  scopeProductId: '',
  scopeCompetitorId: '',
  scopeOwnershipKind: '',
  turnCount: 1,
  running: false,
  createdAt: '2026-12-16T09:00:00Z',
  updatedAt: '2026-12-16T09:01:00Z',
};

const AGENT_SAVED: AgentInsight = {
  id: 's-1',
  threadId: 't-1',
  messageId: 'm-1',
  title: '夜钓共性',
  content: AGENT_MESSAGE.answer,
  cards: [AGENT_CARD],
  scopeProductId: '',
  scopeCompetitorId: '',
  scopeOwnershipKind: '',
  model: 'fake/model',
  createdAt: '2026-12-16T09:02:00Z',
};

describe('AI 洞察页面', () => {
  beforeEach(() => {
    spies.mutate.mockReset();
    spies.refetch.mockReset();
    spies.isPending.current = false;
    spies.agentThreads.current = [];
    spies.agentSaved.current = [];
    spies.agentThreadMap.current = {};
    spies.createAgentMutate.mockReset();
    spies.askAgentMutate.mockReset();
    spies.deleteAgentMutate.mockReset();
    spies.createAgentPending.current = false;
    spies.askAgentPending.current = false;
    spies.creativeItems.current = [];
    setOverview();
  });

  it('渲染真实统计与已缓存的 AI 归纳，结论带出处', () => {
    setOverview(SUMMARY);
    renderPage();
    expect(screen.getByRole('heading', { name: 'AI 洞察' })).toBeInTheDocument();
    expect(screen.getByText('已拆解视频')).toBeInTheDocument();
    expect(screen.getByText('镜头总数')).toBeInTheDocument();
    expect(screen.getByText('结构段落')).toBeInTheDocument();
    expect(screen.getByText('阶段分布')).toBeInTheDocument();
    expect(screen.getByText('引出产品')).toBeInTheDocument();
    expect(screen.getByText('口播 ×2')).toBeInTheDocument();
    expect(screen.getByText('产品展示 ×5')).toBeInTheDocument();
    expect(screen.getByText('引出产品（开头） → 价格福利（中段）')).toBeInTheDocument();
    expect(screen.getByText('1:05')).toBeInTheDocument();
    expect(screen.getAllByText('夜钓实测').length).toBeGreaterThan(0);

    expect(screen.getByText('这批视频普遍用痛点开场，再给实测证据。')).toBeInTheDocument();
    expect(screen.getByText('痛点开场')).toBeInTheDocument();
    expect(screen.getByText('前三秒直接抛出夜间看不清的问题')).toBeInTheDocument();
    expect(screen.getByText('出处')).toBeInTheDocument();
    expect(screen.getByText('先给结果再解释')).toBeInTheDocument();
    // 已有结论时不再显示生成按钮
    expect(screen.queryByRole('button', { name: /生成 AI 洞察/ })).toBeNull();
  });

  it('无结论且无拆解权限：只展示只读提示，不显示生成入口', () => {
    renderPage(['teardown:read']);
    expect(screen.getByText(/需要拆解权限才能生成 AI 洞察/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /生成 AI 洞察/ })).toBeNull();
  });

  it('有拆解权限：点击生成按钮调用模型接口，失败时就地提示', () => {
    spies.mutate.mockImplementation(
      (_vars: unknown, options?: { onError?: (err: Error) => void }) => {
        options?.onError?.(new Error('模型额度不足'));
      },
    );
    renderPage();
    const button = screen.getByRole('button', { name: /生成 AI 洞察/ });
    fireEvent.click(button);
    expect(spies.mutate).toHaveBeenCalledTimes(1);
    expect(screen.getByText('模型额度不足')).toBeInTheDocument();
  });

  it('没有已拆解视频时展示空态并可去创意库', () => {
    setOverview(null, {
      ...BASE_STATS,
      totalVideos: 0,
      totalShots: 0,
      totalSegments: 0,
      stageCounts: [],
      segments: [],
      videoTags: [],
      functionTags: [],
      structures: [],
      videos: [],
    });
    renderPage();
    expect(screen.getByText('还没有可用于洞察的已拆解视频')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '去创意库' })).toBeInTheDocument();
  });

  it('筛选变化会带参数重新查询；筛选无结果时展示空态并可回到全部', () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('按产品筛选'), { target: { value: 'p-1' } });
    expect(spies.filter.current).toMatchObject({ productId: 'p-1' });
    fireEvent.change(screen.getByLabelText('按竞品筛选'), { target: { value: 'c-1' } });
    fireEvent.change(screen.getByLabelText('按归属筛选'), { target: { value: 'competitor' } });
    expect(spies.filter.current).toEqual({
      productId: 'p-1',
      competitorId: 'c-1',
      ownershipKind: 'competitor',
    });

    // 模拟该筛选下没有已拆解视频，再触发一次筛选变化让页面按新数据重渲染
    spies.overview.current = {
      stats: {
        ...BASE_STATS,
        totalVideos: 0,
        totalShots: 0,
        totalSegments: 0,
        stageCounts: [],
        segments: [],
        videoTags: [],
        functionTags: [],
        structures: [],
        videos: [],
      },
      summary: null,
      fingerprint: 'fp-empty',
    };
    fireEvent.change(screen.getByLabelText('按归属筛选'), { target: { value: 'self' } });
    expect(screen.getByText('该筛选条件下没有已拆解视频')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '清空筛选' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '查看全部洞察' }));
    expect(spies.filter.current).toEqual({});
    expect(screen.getByText('还没有可用于洞察的已拆解视频')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '清空筛选' })).toBeNull();
  });

  it('洞察页不再提供同款脚本入口与打法勾选框', () => {
    setOverview(SUMMARY);
    renderPage();
    expect(screen.getByText('痛点开场')).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /生成同款脚本/ })).toBeNull();
    expect(screen.queryByLabelText('参考视频')).toBeNull();
  });

  it('打开历史对话展示回答与出处，点正文引用回到原片镜头', async () => {
    spies.agentThreads.current = [AGENT_THREAD_SUMMARY];
    spies.agentThreadMap.current = { 't-1': AGENT_THREAD };
    spies.agentSaved.current = [AGENT_SAVED];
    renderPage();
    expect(screen.getByText('问 AI 洞察助手')).toBeInTheDocument();
    expect(screen.getByText('夜钓共性')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(await screen.findByText(/共性：开头先抛痛点/)).toBeInTheDocument();
    expect(screen.getByText('台词：开头台词')).toBeInTheDocument();
    expect(screen.getByText('卖点：夜钓看得清')).toBeInTheDocument();
    expect(screen.getByText('查了：列视频')).toBeInTheDocument();
    expect(screen.getByText('已剔除无效引用：[[bad#9]]')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '出处 1：夜钓实测' }));
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe(
        '/teardown/items/it-1?report=r-1&t=0',
      ),
    );
  });

  it('点出处卡片也能回到对应镜头时间', async () => {
    spies.agentThreads.current = [AGENT_THREAD_SUMMARY];
    spies.agentThreadMap.current = { 't-1': AGENT_THREAD };
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(await screen.findByText('台词：开头台词')).toBeInTheDocument();
    fireEvent.click(screen.getByText('台词：开头台词'));
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe(
        '/teardown/items/it-1?report=r-1&t=0',
      ),
    );
  });

  it('提问按当前筛选开启新对话；同范围已有对话则追加；范围变化开新对话', () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('按产品筛选'), { target: { value: 'p-1' } });
    const input = screen.getByLabelText('向 AI 洞察助手提问');
    fireEvent.change(input, { target: { value: '这批视频有什么共性？' } });
    fireEvent.click(screen.getByRole('button', { name: '提问' }));
    expect(spies.askAgentMutate).not.toHaveBeenCalled();
    expect(spies.createAgentMutate).toHaveBeenCalledTimes(1);
    expect(spies.createAgentMutate.mock.calls[0][0]).toEqual({
      productId: 'p-1',
      competitorId: undefined,
      ownershipKind: undefined,
      question: '这批视频有什么共性？',
    });
  });

  it('同范围已有对话时直接追问；范围不一致时提示并新建', () => {
    const matching: AgentThread = { ...AGENT_THREAD, scopeProductId: 'p-1' };
    spies.agentThreads.current = [{ ...AGENT_THREAD_SUMMARY, scopeProductId: 'p-1' }];
    spies.agentThreadMap.current = { 't-1': matching };
    const view = renderPage();
    fireEvent.change(screen.getByLabelText('按产品筛选'), { target: { value: 'p-1' } });
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    fireEvent.change(screen.getByLabelText('向 AI 洞察助手提问'), { target: { value: '继续问' } });
    fireEvent.click(screen.getByRole('button', { name: '提问' }));
    expect(spies.askAgentMutate).toHaveBeenCalledWith(
      { threadId: 't-1', question: '继续问' },
      expect.any(Object),
    );
    expect(spies.createAgentMutate).not.toHaveBeenCalled();
    view.unmount();

    spies.createAgentMutate.mockReset();
    spies.askAgentMutate.mockReset();
    const mismatched: AgentThread = { ...AGENT_THREAD, id: 't-2', scopeProductId: 'p-other' };
    spies.agentThreads.current = [
      { ...AGENT_THREAD_SUMMARY, id: 't-2', title: '其他范围对话', scopeProductId: 'p-other' },
    ];
    spies.agentThreadMap.current = { 't-2': mismatched };
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /其他范围对话/ }));
    // 点击历史对话会恢复它当时的范围，不再提示范围变化
    expect(screen.getByText('产品：p-other')).toBeInTheDocument();
    expect(screen.queryByText('对话范围已变化，发送会开启新对话')).toBeNull();
    fireEvent.change(screen.getByLabelText('按产品筛选'), { target: { value: 'p-1' } });
    expect(screen.getByText('对话范围已变化，发送会开启新对话')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('向 AI 洞察助手提问'), { target: { value: '新问题' } });
    fireEvent.click(screen.getByRole('button', { name: '提问' }));
    expect(spies.createAgentMutate).toHaveBeenCalledTimes(1);
    expect(spies.createAgentMutate.mock.calls[0][0]).toMatchObject({ productId: 'p-1', question: '新问题' });
    expect(spies.askAgentMutate).not.toHaveBeenCalled();
  });

  it('回答中禁用输入并展示查询中状态', () => {
    const running: AgentMessage = { ...AGENT_MESSAGE, status: 'running', answer: '', cards: [] };
    spies.agentThreads.current = [{ ...AGENT_THREAD_SUMMARY, running: true }];
    spies.agentThreadMap.current = {
      't-1': { ...AGENT_THREAD, messages: [running] },
    };
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(screen.getByText('正在查当前范围内的拆解…')).toBeInTheDocument();
    expect(screen.getByLabelText('向 AI 洞察助手提问')).toBeDisabled();
    expect(screen.getByRole('button', { name: /正在回答…/ })).toBeDisabled();
  });

  it('只读账号可看已有对话与已存洞察，但不能提问', () => {
    spies.agentThreads.current = [AGENT_THREAD_SUMMARY];
    spies.agentThreadMap.current = { 't-1': AGENT_THREAD };
    spies.agentSaved.current = [AGENT_SAVED];
    renderPage(['teardown:read']);
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(screen.getByText(/共性：开头先抛痛点/)).toBeInTheDocument();
    expect(screen.getByText('夜钓共性')).toBeInTheDocument();
    expect(screen.queryByLabelText('向 AI 洞察助手提问')).toBeNull();
    expect(screen.getByText(/需要拆解权限才能提问/)).toBeInTheDocument();
  });

  it('勾选素材范围：范围条展示、提问带 itemIds', () => {
    spies.creativeItems.current = [
      { id: 'it-1', title: '夜钓实测' } as CreativeItemView,
      { id: 'it-2', title: '露营开箱' } as CreativeItemView,
    ];
    renderPage(['*'], '/teardown/ai-insight?items=it-1,it-2');
    expect(screen.getByText('已选 2 条素材')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('向 AI 洞察助手提问'), {
      target: { value: '这几条开头有什么共性？' },
    });
    fireEvent.click(screen.getByRole('button', { name: '提问' }));
    expect(spies.createAgentMutate).toHaveBeenCalledTimes(1);
    expect(spies.createAgentMutate.mock.calls[0][0]).toEqual({
      itemIds: ['it-1', 'it-2'],
      question: '这几条开头有什么共性？',
    });
  });

  it('历史对话点击后恢复勾选范围', () => {
    spies.creativeItems.current = [
      { id: 'it-1', title: '夜钓实测' } as CreativeItemView,
      { id: 'it-2', title: '露营开箱' } as CreativeItemView,
    ];
    spies.agentThreads.current = [{ ...AGENT_THREAD_SUMMARY, scopeItemIds: ['it-2'] }];
    spies.agentThreadMap.current = { 't-1': { ...AGENT_THREAD, scopeItemIds: ['it-2'] } };
    renderPage();
    expect(screen.getByText('全部已拆解视频')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(screen.getByText('已选 1 条素材')).toBeInTheDocument();
  });

  it('找到的创意卡片夹：展示对话引用与全部拆解，可收起展开并进入视频页', async () => {
    spies.agentThreads.current = [AGENT_THREAD_SUMMARY];
    spies.agentThreadMap.current = { 't-1': AGENT_THREAD };
    spies.creativeItems.current = [
      {
        id: 'it-2',
        title: '露营开箱',
        status: 'completed',
        latestReportId: 'r-2',
        structureFormula: '痛点→卖点',
        productId: null,
        competitorId: null,
        ownershipKind: '',
      } as unknown as CreativeItemView,
    ];
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(
      await screen.findByRole('button', { name: '找到的创意：夜钓实测 · 0–3s' }),
    ).toBeInTheDocument();
    // 收起 / 展开
    fireEvent.click(screen.getByRole('button', { name: /收起/ }));
    expect(screen.queryByRole('button', { name: /全部拆解/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /展开/ }));
    // 切到全部拆解：展示当前范围内已拆解视频
    fireEvent.click(screen.getByRole('button', { name: /全部拆解 · 1/ }));
    const videoCard = screen.getByRole('button', { name: '拆解视频：露营开箱' });
    expect(videoCard).toBeInTheDocument();
    fireEvent.click(videoCard);
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe('/teardown/items/it-2?report=r-2'),
    );
  });

  it('等待回答时可点「停」中止前端等待，恢复输入后可继续等待', () => {
    const running: AgentMessage = { ...AGENT_MESSAGE, status: 'running', answer: '', cards: [] };
    spies.agentThreads.current = [{ ...AGENT_THREAD_SUMMARY, running: true }];
    spies.agentThreadMap.current = { 't-1': { ...AGENT_THREAD, messages: [running] } };
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /夜钓开场问题/ }));
    expect(screen.getByLabelText('向 AI 洞察助手提问')).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: '停' }));
    expect(screen.getByLabelText('向 AI 洞察助手提问')).toBeEnabled();
    expect(screen.getByText(/已停止等待/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '继续等待' }));
    expect(screen.queryByText(/已停止等待/)).toBeNull();
    expect(screen.getByLabelText('向 AI 洞察助手提问')).toBeDisabled();
  });

  it('删除对话需确认：确认后调用删除接口并关闭弹窗；只读账号无删除入口', () => {
    spies.agentThreads.current = [AGENT_THREAD_SUMMARY];
    spies.agentThreadMap.current = { 't-1': AGENT_THREAD };
    spies.deleteAgentMutate.mockImplementation(
      (_id: string, opts?: { onSuccess?: () => void }) => {
        opts?.onSuccess?.();
      },
    );
    const view = renderPage();
    fireEvent.click(screen.getByRole('button', { name: '删除对话 1' }));
    const dialog = screen.getByRole('dialog', { name: '删除这个对话？' });
    expect(within(dialog).getByText('夜钓开场问题')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: '删除' }));
    expect(spies.deleteAgentMutate).toHaveBeenCalledWith(
      't-1',
      expect.objectContaining({ onSuccess: expect.any(Function), onError: expect.any(Function) }),
    );
    expect(screen.queryByRole('dialog', { name: '删除这个对话？' })).toBeNull();
    view.unmount();

    renderPage(['teardown:read']);
    expect(screen.queryByRole('button', { name: /删除对话/ })).toBeNull();
  });

  it('移除素材后范围条更新，全部移除回退到筛选范围', () => {
    spies.creativeItems.current = [{ id: 'it-2', title: '露营开箱' } as CreativeItemView];
    renderPage(['*'], '/teardown/ai-insight?items=it-2');
    expect(screen.getByText('已选 1 条素材')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '移除素材 露营开箱' }));
    expect(screen.queryByText('已选 1 条素材')).toBeNull();
    expect(screen.getByText('全部已拆解视频')).toBeInTheDocument();
  });
});
