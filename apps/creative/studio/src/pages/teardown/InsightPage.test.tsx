import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { InsightOverview, InsightStats } from '@app/entities/teardown/model/types';
import InsightPage from './InsightPage';

const spies = vi.hoisted(() => ({
  mutate: vi.fn(),
  refetch: vi.fn(),
  overview: { current: null as InsightOverview | null },
  isPending: { current: false },
  filter: { current: null as unknown },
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
  useProducts: () => ({ data: [{ id: 'p-1', name: '夜钓灯', note: '' }] }),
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

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions }}>
      <MemoryRouter>
        <InsightPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

describe('AI 洞察页面', () => {
  beforeEach(() => {
    spies.mutate.mockReset();
    spies.refetch.mockReset();
    spies.isPending.current = false;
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

  it('勾选打法与建议后带入同款脚本弹窗', () => {
    setOverview(SUMMARY);
    renderPage();
    expect(screen.getByRole('checkbox', { name: '痛点开场' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: '先给结果再解释' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: '用真实场景做证明' })).toBeChecked();
    expect(screen.getByRole('button', { name: '生成同款脚本（3）' })).toBeInTheDocument();
    expect(screen.getByLabelText('参考视频')).toHaveValue('r-1');

    fireEvent.click(screen.getByRole('checkbox', { name: '先给结果再解释' }));
    fireEvent.click(screen.getByRole('button', { name: '生成同款脚本（2）' }));

    const dialog = screen.getByRole('dialog', { name: '生成同款脚本' });
    expect(within(dialog).getByText('已带入 AI 洞察（2 条）')).toBeInTheDocument();
    expect(within(dialog).getByText(/痛点开场：前三秒直接抛出夜间看不清的问题/)).toBeInTheDocument();
    expect(within(dialog).getByText('用真实场景做证明')).toBeInTheDocument();
    expect(within(dialog).queryByText('先给结果再解释')).toBeNull();
  });

  it('只读账号看到已有结论时也没有勾选框与脚本入口', () => {
    setOverview(SUMMARY);
    renderPage(['teardown:read']);
    expect(screen.getByText('这批视频普遍用痛点开场，再给实测证据。')).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /生成同款脚本/ })).toBeNull();
  });
});
