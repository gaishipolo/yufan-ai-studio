import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const spies = vi.hoisted(() => ({
  overview: { current: null as unknown },
  dimension: { current: null as unknown },
  item: { current: null as unknown },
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
}));

import ReviewPage from './ReviewPage';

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
  });

  it('渲染结论条与维度行，点开后能看单片诊断', () => {
    render(<ReviewPage />);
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
    render(<ReviewPage />);
    expect(screen.getByText(/没有任何|没有统计上显著/)).toBeTruthy();
  });
});
