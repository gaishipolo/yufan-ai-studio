import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  YytInvestmentOverview,
  YytMaterialsPage,
  YytOrgOptions,
  YytPlatform,
  YytTagGroup,
} from '@app/entities/yyt/model/types';
import ReportsPage from './ReportsPage';

const spies = vi.hoisted(() => ({
  platforms: { current: [] as YytPlatform[] },
  accounts: { current: { items: [] as { id: string; name: string }[], total: 0 } },
  overview: { current: null as YytInvestmentOverview | null },
  investmentEnabled: { current: false },
  org: { current: { teams: [], groups: [], users: [] } as YytOrgOptions },
  tags: { current: [] as YytTagGroup[] },
  materials: { current: null as YytMaterialsPage | null },
  lastMaterialsParams: { current: null as Record<string, unknown> | null },
}));

const batchSpy = vi.hoisted(() => ({
  calls: [] as { body: unknown; onSuccess?: (result: unknown) => void }[],
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useYytBatchTeardown: () => ({
    isPending: false,
    isError: false,
    error: null,
    mutate: (body: unknown, opts?: { onSuccess?: (result: unknown) => void }) => {
      batchSpy.calls.push({ body, onSuccess: opts?.onSuccess });
      opts?.onSuccess?.({
        created: 1,
        retried: 0,
        skipped: 0,
        failed: 0,
        items: [{ videoId: '20694797', itemId: 'it-1', status: 'created', message: '已发起拆解' }],
      });
    },
  }),
}));

vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));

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
  useYytOrgOptions: () => ({
    data: spies.org.current,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useYytTags: () => ({
    data: spies.tags.current,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useYytMaterials: (params: Record<string, unknown>) => {
    spies.lastMaterialsParams.current = params;
    return {
      data: spies.materials.current,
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

const MATERIALS: YytMaterialsPage = {
  startDate: '2026-12-15',
  endDate: '2026-12-21',
  authorType: 1,
  authorId: '67',
  sort: 'stat_cost',
  page: 1,
  pageSize: 20,
  total: 1,
  totalPages: 1,
  hasData: true,
  rows: [
    {
      videoId: '20694797',
      fileName: '1212测试成片',
      coverPath: '',
      videoPath: 'public/2026/12/12/703bed_transcode.mp4',
      linkUrl: 'https://yufan.douyoyo.com/videoDetails?key=20694797',
      category: '成片 / 官方号 / 新品',
      tags: ['新品'],
      teamName: '内容团队',
      groupName: 'D官方号',
      authorName: '谢燕霞',
      materialIds: ['7718441395066372147'],
      statCost: 6234.84,
      payOrderAmount: 42529,
      payOrderCount: 391,
      roi: 6.82,
      showCount: 161238,
      clickCount: 5420,
      clickRate: 3.36,
      convertCount: 391,
      convertRate: 7.21,
      convertCost: 15.95,
      payOrderCost: 108.77,
      totalPlay: 153549,
      playOverRate: 0.12,
      likeCount: 294,
      commentCount: 9,
      launchStatus: 1,
      launchStatusText: '投放中',
      auditReason: '',
      createTime: '2026-12-12 16:38:46',
    },
  ],
};

describe('ReportsPage', () => {
  beforeEach(() => {
    batchSpy.calls.length = 0;
    try {
      window.localStorage.clear();
    } catch {
      /* 测试环境无存储时忽略 */
    }
    spies.org.current = {
      teams: [{ id: '67', name: '管理组' }],
      groups: [{ id: '177', name: '管理组' }],
      users: [],
    };
    spies.tags.current = [
      {
        id: '1496',
        name: '展款',
        tags: [
          { id: '2142', name: '新品' },
          { id: '145168', name: '原创' },
        ],
      },
    ];
    spies.materials.current = MATERIALS;
    spies.lastMaterialsParams.current = null;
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

  it('素材明细按团队下钻展示列表，点击详情弹出完整指标', () => {
    render(<ReportsPage />);
    expect(screen.getByText('素材明细')).toBeInTheDocument();
    expect(screen.getByText(/共 1 条素材/)).toBeInTheDocument();
    expect(screen.getByText('1212测试成片')).toBeInTheDocument();
    expect(screen.getByText('6,234.84')).toBeInTheDocument();
    expect(screen.getByText('投放中')).toBeInTheDocument();
    expect(spies.lastMaterialsParams.current).toMatchObject({
      authorType: 1,
      authorId: '67',
    });
    expect(typeof spies.lastMaterialsParams.current?.startDate).toBe('string');

    fireEvent.click(screen.getByRole('button', { name: /查看 1212测试成片 详情/ }));
    expect(screen.getByText(/千川素材 ID：7718441395066372147/)).toBeInTheDocument();
    expect(screen.getAllByText('成片 / 官方号 / 新品').length).toBeGreaterThan(0);
    expect(screen.getByText('点击率')).toBeInTheDocument();
    expect(screen.getByText('完播率')).toBeInTheDocument();
    expect(screen.getByText(/在柚柚兔查看/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '播放视频' })).toBeInTheDocument();
  });

  it('切换素材下钻维度为小组后按小组筛选', () => {
    render(<ReportsPage />);
    fireEvent.click(screen.getByRole('radio', { name: '小组' }));
    expect(spies.lastMaterialsParams.current).toMatchObject({
      authorType: 2,
      authorId: '177',
    });
  });

  it('选择标签组后可按公共标签多选筛选素材', () => {
    render(<ReportsPage />);
    expect(spies.lastMaterialsParams.current?.publicTag).toBeUndefined();
    fireEvent.change(screen.getByLabelText('标签组'), { target: { value: '1496' } });
    fireEvent.click(screen.getByRole('button', { name: '标签筛选' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '新品' }));
    expect(spies.lastMaterialsParams.current).toMatchObject({ publicTag: '2142' });
    fireEvent.click(screen.getByRole('checkbox', { name: '原创' }));
    expect(spies.lastMaterialsParams.current).toMatchObject({ publicTag: '2142,145168' });
  });

  it('勾选素材后「拆解选中」带当前筛选口径发起批量拆解并展示结果', () => {
    render(<ReportsPage />);
    const button = screen.getByRole('button', { name: /拆解选中/ });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: '选择 1212测试成片' }));
    expect(button).toBeEnabled();
    expect(button).toHaveTextContent('拆解选中（1）');
    fireEvent.click(button);
    expect(batchSpy.calls).toHaveLength(1);
    const body = batchSpy.calls[0].body as {
      items: { videoId: string; fileName: string }[];
      startDate: string;
      endDate: string;
      authorType: number;
      authorId: string;
      authorName: string;
    };
    expect(body.items.map((row) => row.videoId)).toEqual(['20694797']);
    expect(body.items[0].fileName).toBe('1212测试成片');
    expect(body.authorType).toBe(1);
    expect(body.authorId).toBe('67');
    expect(body.authorName).toBe('管理组');
    expect(body.startDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(body.endDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(screen.getByText(/新建 1 条/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '去创意拆解查看' })).toHaveAttribute(
      'href',
      '/teardown/library',
    );
    // 提交成功后清空勾选
    expect(screen.getByRole('button', { name: '拆解选中' })).toBeDisabled();
  });

  it('表头全选当前页会把本页素材都勾上，取消后清空', () => {
    render(<ReportsPage />);
    const all = screen.getByRole('checkbox', { name: '全选当前页' });
    fireEvent.click(all);
    expect(screen.getByRole('button', { name: '拆解选中（1）' })).toBeEnabled();
    fireEvent.click(all);
    expect(screen.getByRole('checkbox', { name: '选择 1212测试成片' })).not.toBeChecked();
    expect(screen.getByRole('button', { name: /拆解选中/ })).toBeDisabled();
  });
});
