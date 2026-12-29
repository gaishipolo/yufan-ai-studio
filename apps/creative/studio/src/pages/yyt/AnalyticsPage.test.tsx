import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  YytAnalyticsDetail,
  YytAnalyticsFacets,
  YytAnalyticsPivot,
  YytSyncStatus,
} from '@app/entities/yyt/model/types';
import AnalyticsPage from './AnalyticsPage';

const apiSpies = vi.hoisted(() => ({
  analyticsVideoTrend: vi.fn(),
}));

const spies = vi.hoisted(() => ({
  facets: { current: null as YytAnalyticsFacets | null },
  pivot: { current: null as YytAnalyticsPivot | null },
  detail: { current: null as YytAnalyticsDetail | null },
  sync: { current: null as YytSyncStatus | null },
  pivotParams: { current: null as Record<string, unknown> | null },
  detailParams: { current: null as Record<string, unknown> | null },
  detailEnabled: { current: false },
}));

vi.mock('@app/entities/yyt/api/yyt.api', () => ({
  yytApi: {
    analyticsVideoTrend: apiSpies.analyticsVideoTrend,
    analyticsVideo: vi.fn(),
    analyticsCover: vi.fn(),
  },
}));

vi.mock('@app/entities/yyt/api/yyt.queries', () => ({
  useYytAnalyticsFacets: () => ({
    data: spies.facets.current,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useYytSyncStatus: () => ({
    data: spies.sync.current,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useYytAnalyticsPivot: (params: Record<string, unknown>, enabled: boolean) => {
    spies.pivotParams.current = { ...params, enabled };
    return {
      data: spies.pivot.current,
      isPending: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: vi.fn(),
    };
  },
  useYytAnalyticsDetail: (params: Record<string, unknown>, enabled: boolean) => {
    spies.detailParams.current = params;
    spies.detailEnabled.current = enabled;
    return {
      data: enabled ? spies.detail.current : null,
      isPending: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: vi.fn(),
    };
  },
}));

const FACETS: YytAnalyticsFacets = {
  teams: [
    { key: '63', label: '内容团队' },
    { key: '64', label: '运营组' },
  ],
  groups: [{ key: '159', label: 'F 女子组' }],
  authors: [{ key: '31741', label: '温诗咛' }],
  cate1: ['成片'],
  cate2: ['官方号', '美体号'],
  cate3: ['新品', '2614（茉香女神）'],
  statuses: ['投放中'],
  tags: [{ id: '2142', name: '新品', groupId: '1496', groupName: '展款' }],
  dataStartDate: '2026-11-29',
  dataEndDate: '2026-12-28',
};

const PIVOT: YytAnalyticsPivot = {
  startDate: '2026-12-19',
  endDate: '2026-12-20',
  rowDim: 'team',
  colDim: 'date',
  metrics: ['stat_cost', 'roi'],
  columns: [
    { key: '2026-12-19', label: '2026-12-19' },
    { key: '2026-12-20', label: '2026-12-20' },
  ],
  rows: [
    {
      key: '63',
      label: '内容团队',
      metrics: { stat_cost: 300, roi: 3 },
      cells: [
        { columnKey: '2026-12-19', metrics: { stat_cost: 100, roi: 5 } },
        { columnKey: '2026-12-20', metrics: { stat_cost: 200, roi: 2 } },
      ],
    },
    {
      key: '64',
      label: '运营组',
      metrics: { stat_cost: 400, roi: 3 },
      cells: [{ columnKey: '2026-12-20', metrics: { stat_cost: 400, roi: 3 } }],
    },
  ],
  grandTotal: { stat_cost: 700, roi: 3 },
  columnTotals: [
    { columnKey: '2026-12-19', metrics: { stat_cost: 100, roi: 5 } },
    { columnKey: '2026-12-20', metrics: { stat_cost: 600, roi: 2.67 } },
  ],
  hasData: true,
};

const DETAIL: YytAnalyticsDetail = {
  startDate: '2026-12-19',
  endDate: '2026-12-20',
  page: 1,
  pageSize: 10,
  total: 1,
  items: [
    {
      statDate: '2026-12-20',
      videoId: '1001',
      videoName: 'A视频',
      coverPath: 'public/c.jpg',
      videoPath: 'public/v.mp4',
      linkUrl: 'https://yufan.douyoyo.com/videoDetails?key=1001',
      teamName: '内容团队',
      groupName: 'F 女子组',
      authorName: '温诗咛',
      cate1: '成片',
      cate2: '官方号',
      cate3: '新品',
      tags: [{ id: '2142', name: '新品', groupId: '1496', groupName: '展款' }],
      launchStatusText: '投放中',
      materialIds: ['7718442352977559590'],
      metrics: {
        stat_cost: 200,
        pay_order_count: 4,
        pay_order_amount: 400,
        roi: 2,
        ctr: 5,
        play_duration_3s_rate: 57,
        total_refund_order_gmv_for_roi2_1h_all: 1210,
        total_refund_order_gmv_for_roi2_1h_rate: 17.62,
        add_delivery_show_cnt_for_roi2_assist: 14017,
      },
    },
  ],
};

const SYNC: YytSyncStatus = {
  dataStartDate: '2026-11-29',
  dataEndDate: '2026-12-28',
  dayCount: 30,
  videoCount: 5000,
  lastRun: {
    id: 'run-1',
    statDate: '2026-12-28',
    trigger: 'schedule',
    status: 'succeeded',
    rows: 900,
    pages: 9,
    error: '',
    startedAt: '2026-12-29T00:30:00Z',
    finishedAt: '2026-12-29T00:32:00Z',
  },
  recentRuns: [],
  scheduleHour: 7,
  scheduleMinute: 30,
  rerollDays: 7,
  bootstrapDays: 30,
};

describe('AnalyticsPage', () => {
  beforeEach(() => {
    apiSpies.analyticsVideoTrend.mockReset();
    apiSpies.analyticsVideoTrend.mockResolvedValue({
      videoId: '1001',
      startDate: '2026-12-19',
      endDate: '2026-12-20',
      points: [],
    });
    spies.facets.current = FACETS;
    spies.pivot.current = PIVOT;
    spies.detail.current = DETAIL;
    spies.sync.current = SYNC;
    spies.pivotParams.current = null;
    spies.detailParams.current = null;
    spies.detailEnabled.current = false;
  });

  it('renders the pivot, drills into a cell and expands row details', () => {
    render(<AnalyticsPage />);
    fireEvent.change(screen.getByLabelText('行维度'), { target: { value: 'team' } });
    fireEvent.change(screen.getByLabelText('列维度'), { target: { value: 'date' } });
    expect(screen.getAllByText('内容团队').length).toBeGreaterThan(0);
    expect(screen.getAllByText('运营组').length).toBeGreaterThan(0);
    expect(screen.getByText('700')).toBeTruthy();
    expect(
      screen.getByText(/数据 2026-11-29 ~ 2026-12-28 · 最近同步/),
    ).toBeTruthy();

    // 切「透视数值指标」后，单元格/合计显示的指标随之切换（默认消耗 → ROI）
    expect(screen.getAllByRole('button', { name: '100' }).length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText('透视数值指标'), { target: { value: 'roi' } });
    expect(screen.queryByRole('button', { name: '100' })).toBeNull();
    expect(screen.getAllByRole('button', { name: '5' }).length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText('透视数值指标'), { target: { value: 'stat_cost' } });

    fireEvent.click(screen.getByRole('button', { name: '200' }));
    expect(spies.detailEnabled.current).toBe(true);
    expect(spies.detailParams.current).toMatchObject({
      rowDim: 'team',
      rowValue: '63',
      colDim: 'date',
      colValue: '2026-12-20',
    });
    // 下钻后原地把透视表换成明细表，不再在下方多出一张表
    expect(screen.queryByText('交叉透视')).toBeNull();
    expect(screen.getByText('A视频')).toBeTruthy();
    // 明细行不再原地展开，改为打开与表现分析同款的右侧抽屉
    fireEvent.click(screen.getByRole('button', { name: /A视频/ }));
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.getByText('1h 退款金额')).toBeTruthy();
    expect(screen.getByText('17.62%')).toBeTruthy();
    expect(screen.getByText('14,017')).toBeTruthy();
    expect(screen.getByRole('button', { name: '拉取视频' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(screen.queryByRole('dialog')).toBeNull();

    // 返回上一级：回到透视表
    fireEvent.click(screen.getByRole('button', { name: /返回/ }));
    expect(screen.getByText('交叉透视')).toBeTruthy();
    expect(screen.queryByText('A视频')).toBeNull();
    expect(spies.detailEnabled.current).toBe(false);
  });

  it('drills down from flat table rows and metric values', () => {
    spies.pivot.current = {
      startDate: '2026-12-27',
      endDate: '2026-12-27',
      rowDim: 'date',
      colDim: '',
      metrics: ['stat_cost', 'pay_order_count'],
      columns: [{ key: '', label: '' }],
      rows: [
        {
          key: '2026-12-27',
          label: '2026-12-27',
          metrics: { stat_cost: 1000, pay_order_count: 20 },
          cells: [{ columnKey: '', metrics: { stat_cost: 1000, pay_order_count: 20 } }],
        },
      ],
      grandTotal: { stat_cost: 1000, pay_order_count: 20 },
      columnTotals: [{ columnKey: '', metrics: { stat_cost: 1000, pay_order_count: 20 } }],
      hasData: true,
    };
    render(<AnalyticsPage />);
    fireEvent.click(screen.getByRole('button', { name: '20' }));
    expect(spies.detailEnabled.current).toBe(true);
    expect(spies.detailParams.current).toMatchObject({
      rowDim: 'date',
      rowValue: '2026-12-27',
      sortMetric: 'pay_order_count',
    });
    // 明细已替换当前表格，透视表的行名不可再点
    expect(screen.queryByRole('button', { name: '1,000' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /返回/ }));
    expect(spies.detailEnabled.current).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: '2026-12-27' }));
    expect(spies.detailParams.current).toMatchObject({
      rowDim: 'date',
      rowValue: '2026-12-27',
      sortMetric: 'stat_cost',
    });
  });

  it('filters by first and second level category chips and labels dimensions consistently', () => {
    render(<AnalyticsPage />);
    const firstGroup = screen.getByRole('group', { name: '一级分类' });
    const secondGroup = screen.getByRole('group', { name: '二级分类' });
    expect(spies.pivotParams.current).toMatchObject({ cate2: undefined, cate3: undefined });

    const firstChip = within(firstGroup).getByRole('button', { name: '美体号' });
    fireEvent.click(firstChip);
    expect(firstChip).toHaveAttribute('aria-pressed', 'true');
    expect(spies.pivotParams.current).toMatchObject({ cate2: '美体号' });

    const secondChip = within(secondGroup).getByRole('button', { name: '2614（茉香女神）' });
    fireEvent.click(secondChip);
    expect(secondChip).toHaveAttribute('aria-pressed', 'true');
    expect(spies.pivotParams.current).toMatchObject({
      cate2: '美体号',
      cate3: '2614（茉香女神）',
    });

    // 再点已选中的二级分类取消选择
    fireEvent.click(secondChip);
    expect(spies.pivotParams.current).toMatchObject({ cate2: '美体号' });
    expect(spies.pivotParams.current?.cate3).toBeUndefined();

    // 点「全部」清空一级分类
    fireEvent.click(within(firstGroup).getByRole('button', { name: '全部' }));
    expect(spies.pivotParams.current?.cate2).toBeUndefined();

    const rowDimSelect = screen.getByLabelText('行维度');
    expect(within(rowDimSelect).getByRole('option', { name: '素材类型' })).toBeTruthy();
    expect(within(rowDimSelect).getByRole('option', { name: '一级分类' })).toBeTruthy();
    expect(within(rowDimSelect).getByRole('option', { name: '二级分类' })).toBeTruthy();
    expect(within(rowDimSelect).queryByRole('option', { name: '三级分类' })).toBeNull();
  });

  it('searches category options and resets search and selection together', () => {
    render(<AnalyticsPage />);
    const firstGroup = screen.getByRole('group', { name: '一级分类' });
    const search = within(firstGroup).getByLabelText('搜索一级分类');
    fireEvent.change(search, { target: { value: '官方' } });
    expect(within(firstGroup).queryByRole('button', { name: '美体号' })).toBeNull();
    const official = within(firstGroup).getByRole('button', { name: '官方号' });
    fireEvent.click(official);
    expect(spies.pivotParams.current).toMatchObject({ cate2: '官方号' });

    fireEvent.click(within(firstGroup).getByRole('button', { name: '重置一级分类' }));
    expect(search).toHaveValue('');
    expect(spies.pivotParams.current?.cate2).toBeUndefined();
    expect(within(firstGroup).getByRole('button', { name: '美体号' })).toBeTruthy();
  });

  it('shows empty state when there is no daily data', () => {
    spies.pivot.current = {
      ...PIVOT,
      rows: [],
      columns: [],
      columnTotals: [],
      hasData: false,
    };
    render(<AnalyticsPage />);
    expect(screen.getByText('暂无日明细数据')).toBeTruthy();
  });
});
