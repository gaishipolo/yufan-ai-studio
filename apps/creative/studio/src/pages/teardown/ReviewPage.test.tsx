import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const spies = vi.hoisted(() => ({
  overview: { current: null as unknown },
  dimension: { current: null as unknown },
  item: { current: null as unknown },
  experiments: { current: [] as unknown },
  create: { current: vi.fn() },
  update: { current: vi.fn() },
  remove: { current: vi.fn() },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useReviewOverview: () => ({
    data: spies.overview.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReviewDimension: () => ({
    data: spies.dimension.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReviewItem: () => ({
    data: spies.item.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReviewExperiments: () => ({
    data: spies.experiments.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCreateReviewExperiment: () => ({
    mutateAsync: spies.create.current,
    isPending: false,
  }),
  useUpdateReviewExperiment: () => ({
    mutateAsync: spies.update.current,
    isPending: false,
  }),
  useDeleteReviewExperiment: () => ({
    mutateAsync: spies.remove.current,
    isPending: false,
  }),
}));

import ReviewPage from './ReviewPage';

function renderPage() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <ReviewPage />
    </AccessProvider>,
  );
}

const OVERVIEW = {
  pool: { startDate: '2026-12-01', endDate: '2026-12-27', minCost: 500, n: 194, cost: 408230 },
  findings: [
    {
      term: '新鲜猎奇',
      dimension: 'open',
      dimensionName: '手法·开头',
      metric: 'rate_3s',
      metricName: '前 3 秒播放率',
      n: 48,
      cost: 100723,
      lift: 1.161,
      ciLow: 1.053,
      ciHigh: 1.265,
      significant: true,
      consistentSlices: 4,
      totalSlices: 4,
      items: [{ id: 'item-1', name: '1204 成片A' }],
    },
  ],
  alignment: [
    { key: 'open', name: '手法·开头', metrics: [{ key: 'rate_3s', label: '前 3 秒播放率' }] },
  ],
};

const DIMENSION = {
  dimension: 'open',
  dimensionName: '手法·开头',
  metric: 'rate_3s',
  metricName: '前 3 秒播放率',
  startDate: '2026-12-01',
  endDate: '2026-12-27',
  minCost: 500,
  poolN: 194,
  poolCost: 408230,
  base: 41.76,
  terms: [
    {
      term: '新鲜猎奇',
      n: 48,
      cost: 100723,
      lift: 1.161,
      ciLow: 1.053,
      ciHigh: 1.265,
      significant: true,
      consistentSlices: 4,
      totalSlices: 4,
      items: [{ id: 'item-1', name: '1204 成片A' }],
    },
  ],
};

const ITEM = {
  itemId: 'item-1',
  videoName: '1204 成片A',
  cate2: '官方号',
  cate3: '2611（紫霞仙子）',
  authorName: '丁丽楠',
  durationSec: 78,
  shotCount: 24,
  launchStatusText: '投放中',
  cost: 1000,
  roi: 5.1,
  hook5s: '两位主播手持内衣展示',
  formTags: ['口播'],
  openTags: ['新鲜猎奇'],
  tags: [['口播', '丁慧']],
  funnel: [
    { key: 'show', label: '展示', value: 1000, keepRate: null },
    { key: 'rate_3s', label: '前 3 秒', value: 500, keepRate: 0.5 },
  ],
  segments: [{ label: '引出产品', stage: 'opening', startSec: 0, endSec: 5 }],
  daily: [{ statDate: '2026-12-01', cost: 100, pay: 500, roi: 5, plays: 100, rate3s: 40 }],
};

describe('内容复盘页', () => {
  beforeEach(() => {
    spies.overview.current = OVERVIEW;
    spies.dimension.current = DIMENSION;
    spies.item.current = ITEM;
    spies.experiments.current = [];
    spies.create.current = vi.fn().mockResolvedValue({});
    spies.update.current = vi.fn().mockResolvedValue({});
    spies.remove.current = vi.fn().mockResolvedValue({ ok: true });
  });

  it('渲染结论条与维度行，点开后能看单片诊断', () => {
    renderPage();
    expect(screen.getByText('内容复盘')).toBeTruthy();
    // 结论条 + 维度行都带「新鲜猎奇」
    expect(screen.getAllByText('新鲜猎奇').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('+16.1%').length).toBeGreaterThanOrEqual(1);
    // 点结论卡 → 带出成片列表
    fireEvent.click(screen.getAllByRole('button', { name: /新鲜猎奇/ })[0]);
    const itemButton = screen.getByRole('button', { name: '1204 成片A' });
    fireEvent.click(itemButton);
    expect(screen.getByText('两位主播手持内衣展示')).toBeTruthy();
    expect(screen.getByText('漏斗')).toBeTruthy();
    expect(screen.getByText('段落结构')).toBeTruthy();
  });

  it('没有显著结论时给出提示，不渲染空卡片', () => {
    spies.overview.current = { ...OVERVIEW, findings: [] };
    spies.dimension.current = { ...DIMENSION, terms: [] };
    renderPage();
    expect(screen.getByText(/没有任何|没有统计上显著/)).toBeTruthy();
  });

  it('实验台账：展示已有实验，新建建议时带入当前结论的依据', async () => {
    spies.experiments.current = [
      {
        id: 'exp-1',
        title: '开头改用新鲜猎奇',
        hypothesis: '前 3 秒换钩子',
        status: 'adopted',
        owner: '丁丽楠',
        sourceDimension: 'open',
        sourceDimensionName: '手法·开头',
        sourceTerm: '新鲜猎奇',
        sourceMetric: 'rate_3s',
        sourceMetricName: '前 3 秒播放率',
        sourceLift: 1.161,
        adoptedAt: '2026-12-29T08:00:00Z',
        resultNote: '',
        createdAt: '2026-12-28T08:00:00Z',
        updatedAt: '2026-12-29T08:00:00Z',
        items: [{ id: 'item-1', name: '1204 成片A' }],
        result: { n: 1, cost: 1000, metrics: { rate_3s: 45.2, roi: 5.1 } },
      },
    ];
    renderPage();
    expect(screen.getByText('内容实验台账')).toBeTruthy();
    expect(screen.getByText('开头改用新鲜猎奇')).toBeTruthy();
    expect(screen.getByText('已采纳')).toBeTruthy();
    expect(screen.getByText(/结果：1 条 · 消耗 ¥1,000/)).toBeTruthy();

    fireEvent.click(screen.getAllByRole('button', { name: /新鲜猎奇/ })[0]);
    fireEvent.click(screen.getByRole('button', { name: /新建建议/ }));
    expect(screen.getByText(/依据：手法·开头.*（lift/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/建议标题/), {
      target: { value: '试试新鲜猎奇钩子' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() => expect(spies.create.current).toHaveBeenCalled());
    expect(spies.create.current.mock.calls[0][0]).toMatchObject({
      title: '试试新鲜猎奇钩子',
      sourceDimension: 'open',
      sourceTerm: '新鲜猎奇',
      sourceMetric: 'rate_3s',
      sourceLift: 1.161,
    });
  });

  it('只读成员看不到实验台账的写操作', () => {
    spies.experiments.current = [
      {
        id: 'exp-1',
        title: '开头改用新鲜猎奇',
        hypothesis: '前 3 秒换钩子',
        status: 'suggested',
        owner: '丁丽楠',
        createdAt: '2026-12-28T08:00:00Z',
        updatedAt: '2026-12-28T08:00:00Z',
        items: [],
      },
    ];
    render(
      <AccessProvider
        subject={{ ...GUEST_SUBJECT, permissions: ['teardown:read', 'page:yyt-review'] }}
      >
        <ReviewPage />
      </AccessProvider>,
    );
    expect(screen.getByText('内容实验台账')).toBeTruthy();
    expect(screen.getByText('开头改用新鲜猎奇')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /新建建议/ })).toBeNull();
    expect(screen.queryByRole('button', { name: '编辑' })).toBeNull();
    expect(screen.queryByRole('button', { name: '删除' })).toBeNull();
    expect(screen.queryByRole('button', { name: '采纳' })).toBeNull();
  });
});
