import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const spies = vi.hoisted(() => ({
  overview: { current: null as unknown },
  dimension: { current: null as unknown },
  item: { current: null as unknown },
  experiments: { current: [] as unknown },
  navigate: vi.fn(),
  overviewParams: { current: null as Record<string, unknown> | null },
  overviewRefetch: vi.fn(),
  dimRefetch: vi.fn(),
  itemRefetch: vi.fn(),
  experimentsRefetch: vi.fn(),
  create: { current: vi.fn() },
  update: { current: vi.fn() },
  remove: { current: vi.fn() },
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => spies.navigate };
});
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useReviewOverview: (params: Record<string, unknown>) => {
    spies.overviewParams.current = params;
    return {
      data: spies.overview.current,
      isLoading: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: spies.overviewRefetch,
    };
  },
  useReviewDimension: () => ({
    data: spies.dimension.current,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: spies.dimRefetch,
  }),
  useReviewItem: () => ({
    data: spies.item.current,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: spies.itemRefetch,
  }),
  useReviewExperiments: () => ({
    data: spies.experiments.current,
    isLoading: false,
    isError: false,
    error: null,
    isFetching: false,
    refetch: spies.experimentsRefetch,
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
  reportId: 'r-1',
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
    spies.navigate.mockReset();
    spies.overviewParams.current = null;
    spies.overviewRefetch.mockReset();
    spies.dimRefetch.mockReset();
    spies.itemRefetch.mockReset();
    spies.experimentsRefetch.mockReset();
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
    expect(screen.getByText(/关联成片数据：1 条 · 消耗 ¥1,000/)).toBeTruthy();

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

  it('亮点：lift 略低于 1 显示 0.0% 而不是 -0.0%', () => {
    spies.dimension.current = {
      ...DIMENSION,
      terms: [
        {
          term: '口播',
          n: 184,
          cost: 404575,
          lift: 0.9996,
          ciLow: 0.99,
          ciHigh: 1.01,
          significant: false,
          consistentSlices: 4,
          totalSlices: 5,
          items: [],
        },
      ],
    };
    renderPage();
    expect(screen.getByText('0.0%')).toBeInTheDocument();
    expect(screen.queryByText('-0.0%')).toBeNull();
  });

  it('日期晚于另一端时自动拉齐，避免发出必然 400 的区间', () => {
    renderPage();
    const start = screen.getByLabelText('开始日期') as HTMLInputElement;
    const end = screen.getByLabelText('结束日期') as HTMLInputElement;
    fireEvent.change(start, { target: { value: '2099-01-01' } });
    expect(start.value).toBe('2099-01-01');
    expect(end.value).toBe('2099-01-01');
    fireEvent.change(end, { target: { value: '2026-12-01' } });
    expect(start.value).toBe('2026-12-01');
    expect(end.value).toBe('2026-12-01');
    expect(spies.overviewParams.current).toMatchObject({
      startDate: '2026-12-01',
      endDate: '2026-12-01',
    });
  });

  it('最小消耗失焦才提交；空值回退到上次生效的值', () => {
    renderPage();
    const cost = screen.getByLabelText('最小消耗') as HTMLInputElement;
    expect(spies.overviewParams.current?.minCost).toBe(500);
    fireEvent.change(cost, { target: { value: '1000' } });
    // 输入过程中不发请求：等失焦才生效
    expect(spies.overviewParams.current?.minCost).toBe(500);
    fireEvent.blur(cost);
    expect(spies.overviewParams.current?.minCost).toBe(1000);
    fireEvent.change(cost, { target: { value: '' } });
    fireEvent.blur(cost);
    expect(cost.value).toBe('1000');
    expect(spies.overviewParams.current?.minCost).toBe(1000);
  });

  it('指标按播放留存优先排序；切换维度时能沿用就沿用当前指标', () => {
    spies.overview.current = {
      ...OVERVIEW,
      alignment: [
        {
          key: 'open',
          name: '手法·开头',
          metrics: [
            { key: 'rate_5s', label: '前 5 秒播放率' },
            { key: 'rate_3s', label: '前 3 秒播放率' },
          ],
        },
        {
          key: 'form',
          name: '创意形式',
          metrics: [
            { key: 'ctr', label: '点击率' },
            { key: 'cvr', label: '转化率' },
            { key: 'rate_3s', label: '前 3 秒播放率' },
            { key: 'roi', label: 'ROI' },
          ],
        },
        {
          key: 'end',
          name: '手法·结尾',
          metrics: [
            { key: 'roi', label: 'ROI' },
            { key: 'cvr', label: '转化率' },
          ],
        },
      ],
    };
    spies.dimension.current = { ...DIMENSION, terms: [] };
    renderPage();
    const metric = () => screen.getByLabelText('指标') as HTMLSelectElement;
    expect(metric().value).toBe('rate_3s');
    fireEvent.change(screen.getByLabelText('维度'), { target: { value: 'form' } });
    expect(metric().value).toBe('rate_3s');
    fireEvent.change(screen.getByLabelText('维度'), { target: { value: 'end' } });
    expect(metric().value).toBe('cvr');
  });

  it('区间变化后原选中的取值已不存在时，收起残留的成片面板', () => {
    const view = renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: /新鲜猎奇/ })[0]);
    expect(screen.getByText('新鲜猎奇 · 1 条')).toBeInTheDocument();
    spies.dimension.current = { ...DIMENSION, terms: [] };
    view.rerender(
      <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
        <ReviewPage />
      </AccessProvider>,
    );
    expect(screen.queryByText('新鲜猎奇 · 1 条')).toBeNull();
    expect(screen.queryByText('从左侧选一条成片看单片诊断。')).toBeNull();
  });

  it('刷新同时重拉概览、维度与实验台账', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /刷新/ }));
    expect(spies.overviewRefetch).toHaveBeenCalled();
    expect(spies.dimRefetch).toHaveBeenCalled();
    expect(spies.experimentsRefetch).toHaveBeenCalled();
  });

  it('段落时间线太窄的段不渲染文字（避免被裁成两截），title 仍可看', () => {
    spies.item.current = {
      ...ITEM,
      segments: [
        { label: '短段', stage: 'opening', startSec: 0, endSec: 2 },
        { label: '长段落', stage: 'middle', startSec: 2, endSec: 60 },
      ],
    };
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: /新鲜猎奇/ })[0]);
    fireEvent.click(screen.getByRole('button', { name: '1204 成片A' }));
    expect(screen.getByText('长段落')).toBeInTheDocument();
    expect(screen.queryByText('短段')).toBeNull();
    expect(screen.getByTitle('短段 0.0–2.0s')).toBeInTheDocument();
  });

  it('单片诊断能跳回拆解报告', () => {
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: /新鲜猎奇/ })[0]);
    fireEvent.click(screen.getByRole('button', { name: '1204 成片A' }));
    fireEvent.click(screen.getByRole('button', { name: '查看拆解报告' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/item-1?report=r-1');
  });

  it('页面带「怎么看这页数据」口径说明', () => {
    renderPage();
    expect(screen.getByText('怎么看这页数据？')).toBeInTheDocument();
    expect(screen.getByText(/「（无取值）」= 这批成片在这个维度上没有标注/)).toBeInTheDocument();
    expect(screen.getByText(/「池子」= 当前日期区间内/)).toBeInTheDocument();
  });

  it('新人也能看懂页面用途：标题下有说明、最低消耗有可见标签', () => {
    renderPage();
    expect(screen.getByText(/按维度对比成片表现/)).toBeInTheDocument();
    expect(screen.getByText('最低消耗 ¥')).toBeInTheDocument();
  });

  it('点取值后自动滚到成片列表，避免「点了没反应」', () => {
    const scrollIntoView = vi.fn();
    const proto = Element.prototype as unknown as { scrollIntoView?: typeof scrollIntoView };
    const original = proto.scrollIntoView;
    proto.scrollIntoView = scrollIntoView;
    try {
      renderPage();
      fireEvent.click(screen.getAllByRole('button', { name: /新鲜猎奇/ })[0]);
      expect(scrollIntoView).toHaveBeenCalled();
    } finally {
      proto.scrollIntoView = original;
    }
  });

  it('实验台账：「已有结果」之前显示关联成片数据，「已有结果」后显示结果', () => {
    const base = {
      id: 'exp-2',
      title: '测试实验',
      hypothesis: '',
      owner: '',
      createdAt: '2026-12-28T08:00:00Z',
      updatedAt: '2026-12-29T08:00:00Z',
      items: [{ id: 'item-1', name: '1204 成片A' }],
      result: { n: 1, cost: 1000, metrics: { rate_3s: 45.2 } },
    };
    spies.experiments.current = [
      { ...base, id: 'exp-a', status: 'suggested' },
      { ...base, id: 'exp-b', status: 'done' },
    ];
    renderPage();
    expect(screen.getByText(/关联成片数据：1 条 · 消耗 ¥1,000/)).toBeInTheDocument();
    expect(screen.getByText(/^结果：1 条 · 消耗 ¥1,000/)).toBeInTheDocument();
  });
});
