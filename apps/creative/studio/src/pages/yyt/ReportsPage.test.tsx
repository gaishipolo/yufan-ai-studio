import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { YytInvestmentOverview, YytPlatform } from '@app/entities/yyt/model/types';
import ReportsPage from './ReportsPage';

const spies = vi.hoisted(() => ({
  platforms: { current: [] as YytPlatform[] },
  accounts: { current: { items: [] as { id: string; name: string }[], total: 0 } },
  overview: { current: null as YytInvestmentOverview | null },
  investmentEnabled: { current: false },
}));

vi.mock('@app/entities/yyt/api/yyt.queries', () => ({
  useYytPlatforms: () => ({
    data: spies.platforms.current,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useYytAccounts: () => ({
    data: {
      items: spies.accounts.current.items,
      total: spies.accounts.current.total,
      page: 1,
      pageSize: 100,
    },
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useYytInvestment: (_params: unknown, enabled: boolean) => {
    spies.investmentEnabled.current = enabled;
    return {
      data: spies.overview.current,
      isPending: false,
      isError: false,
      error: null,
      isFetching: false,
      refetch: vi.fn(),
    };
  },
}));

const OVERVIEW: YytInvestmentOverview = {
  platform: 'qianchuan',
  platformLabel: '巨量千川',
  advertiserId: null,
  advertiserName: null,
  startDate: '2026-12-15',
  endDate: '2026-12-21',
  metrics: [
    { key: 'stat_cost', label: '消耗', unit: '元', now: 155350.39, lastWeek: 198790.91, rate: 0.78 },
    { key: 'pay_order_amount', label: '成交金额', unit: '元', now: 1234504.54, lastWeek: 1718212.14, rate: 0.71 },
    { key: 'pay_order_count', label: '成交订单数', unit: '单', now: 8649, lastWeek: 11711, rate: 0.73 },
    { key: 'roi', label: '订单 ROI', unit: '倍', now: 7.95, lastWeek: 8.64, rate: 0.92 },
  ],
  trend: [
    { date: '2026-12-15', statCost: 23629.85, payOrderAmount: 76958.56, payOrderCount: 563, roi: 3.26 },
    { date: '2026-12-16', statCost: 16824.88, payOrderAmount: 60000, payOrderCount: 400, roi: 3.57 },
  ],
  latestTime: '2026-12-22 10:18:39',
  hasData: true,
};

describe('ReportsPage', () => {
  beforeEach(() => {
    spies.platforms.current = [
      { id: 'qianchuan', label: '巨量千川', accountCount: 197, reportSupported: true, ok: true },
      { id: 'kuaishou', label: '快手磁力金牛', accountCount: 3, reportSupported: false, ok: true },
    ];
    spies.accounts.current = {
      items: [{ id: '1738588328315917', name: '凯美-雨范官方旗舰店' }],
      total: 197,
    };
    spies.overview.current = OVERVIEW;
    spies.investmentEnabled.current = false;
  });

  it('展示投放指标、分日趋势和分日明细', () => {
    render(<ReportsPage />);
    expect(screen.getByRole('heading', { name: '投放报表' })).toBeInTheDocument();
    expect(screen.getByText('消耗')).toBeInTheDocument();
    expect(screen.getByText('155,350.39')).toBeInTheDocument();
    expect(screen.getByText('1,234,504.54')).toBeInTheDocument();
    expect(screen.getByText(/数据更新 2026-12-22 10:18:39/)).toBeInTheDocument();
    expect(screen.getByText('每日消耗')).toBeInTheDocument();
    expect(screen.getByText('每日成交金额')).toBeInTheDocument();
    expect(screen.getByText('分日明细')).toBeInTheDocument();
    expect(screen.getByText(/已授权账户 197 个/)).toBeInTheDocument();
    expect(screen.getByText(/已列出前 1 个/)).toBeInTheDocument();
  });

  it('切到未接入报表的平台时展示说明与已授权账户，不请求报表', () => {
    render(<ReportsPage />);
    fireEvent.change(screen.getByLabelText('投放平台'), { target: { value: 'kuaishou' } });
    expect(screen.getByText(/快手磁力金牛 的投放报表暂未接入/)).toBeInTheDocument();
    expect(screen.getByText('已授权账户')).toBeInTheDocument();
    expect(screen.queryByText('分日趋势')).not.toBeInTheDocument();
    expect(spies.investmentEnabled.current).toBe(false);
  });

  it('没有可用平台时展示空态', () => {
    spies.platforms.current = [];
    render(<ReportsPage />);
    expect(screen.getByText('暂无可用平台')).toBeInTheDocument();
  });
});
