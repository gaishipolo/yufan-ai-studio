import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccessProvider } from '@/shared/access/AccessProvider';
import type {
  UsageBreakdownItemOut,
  UsageCostOut,
  UsageOverviewOut,
  UsageRecordOut,
  UsageTemplateAuthorsOut,
  UsageTemplateUserOut,
} from '@app/entities/usage/model/types';
import type {
  UsageCostParams,
  UsageOverviewParams,
  UsageRecordsParams,
  UsageTemplatesParams,
} from '@app/entities/usage/api/usage.api';
import UsagePage from './UsagePage';

const mock = vi.hoisted(() => ({
  overviewParams: {} as UsageOverviewParams,
  recordsParams: {} as UsageRecordsParams,
  costParams: {} as UsageCostParams,
  templatesParams: {} as UsageTemplatesParams,
  overviewEnabled: true,
  recordsEnabled: true,
  costEnabled: false,
  templatesEnabled: false,
  overview: {} as unknown,
  records: {} as unknown,
  cost: {} as unknown,
  templates: {} as unknown,
}));

vi.mock('@app/entities/usage/api/usage.queries', () => ({
  useUsageOverview: (params: UsageOverviewParams, enabled = true) => {
    mock.overviewParams = params;
    mock.overviewEnabled = enabled;
    return mock.overview;
  },
  useUsageRecords: (params: UsageRecordsParams, enabled = true) => {
    mock.recordsParams = params;
    mock.recordsEnabled = enabled;
    return mock.records;
  },
  useUsageCost: (params: UsageCostParams, enabled = true) => {
    mock.costParams = params;
    mock.costEnabled = enabled;
    return mock.cost;
  },
  useUsageTemplates: (params: UsageTemplatesParams, enabled = true) => {
    mock.templatesParams = params;
    mock.templatesEnabled = enabled;
    return mock.templates;
  },
}));

function overviewResult(overrides: Partial<UsageOverviewOut> = {}): UsageOverviewOut {
  return {
    summary: {
      start: '2026-11-01T00:00:00Z',
      end: '2026-11-30T23:59:59Z',
      granularity: 'day',
      scope: 'mine',
      total: 10,
      succeeded: 7,
      failed: 2,
      pending: 1,
      successRate: 0.7,
      quantity: 12,
      durationSec: 95,
      avgDurationSec: 13.5,
      sources: [{source: 'video', total: 6, succeeded: 4, failed: 1, pending: 1, quantity: 4, durationSec: 60}],
    },
    trend: [
      {bucket: '2026-11-01', total: 4, succeeded: 3, failed: 1, pending: 0, quantity: 3, durationSec: 40},
      {bucket: '2026-11-02', total: 6, succeeded: 4, failed: 1, pending: 1, quantity: 9, durationSec: 55},
    ],
    breakdown: [
      {dimension: 'model', key: 'seedance', label: 'Seedance 2.5', total: 6, quantity: 4, durationSec: 60, share: 0.6},
      {dimension: 'kind', key: 't2v', label: '文生视频', total: 10, quantity: 12, durationSec: 95, share: 1},
      {dimension: 'owner', key: 'u_1', label: '我', total: 10, quantity: 12, durationSec: 95, share: 1},
      {dimension: 'status', key: 'succeeded', label: '已产出', total: 7, quantity: 12, durationSec: 95, share: 0.7},
    ],
    templateUsers: [
      {
        templateKey: 'tpl-a',
        templateName: '模板 A',
        ownerId: 'u_1',
        ownerName: '我',
        total: 6,
        succeeded: 4,
        quantity: 4,
      },
      {
        templateKey: 'tpl-a',
        templateName: '模板 A',
        ownerId: 'u_2',
        ownerName: '同事',
        total: 3,
        succeeded: 2,
        quantity: 2,
      },
      {
        templateKey: 'tpl-b',
        templateName: '模板 B',
        ownerId: 'u_1',
        ownerName: '我',
        total: 1,
        succeeded: 1,
        quantity: 1,
      },
    ],
    sources: ['video'],
    ...overrides,
  };
}

function costResult(overrides: Partial<UsageCostOut> = {}): UsageCostOut {
  return {
    summary: { totalFen: 1234, actualFen: 1000, convertedFen: 234, coveredTasks: 3, uncoveredTasks: 1 },
    trend: [{ bucket: '2026-11-20', amountFen: 1234, actualFen: 1000, convertedFen: 234 }],
    byUser: [{ key: 'u_1', label: '我', amountFen: 1234, actualFen: 1000, convertedFen: 234, tasks: 3 }],
    byTemplate: [
      { key: 'tpl-a', label: '模板 A', amountFen: 1234, actualFen: 1000, convertedFen: 234, tasks: 3 },
    ],
    ...overrides,
  };
}

function templatesResult(overrides: Partial<UsageTemplateAuthorsOut> = {}): UsageTemplateAuthorsOut {
  return {
    start: '2026-11-01T00:00:00Z',
    end: '2026-11-30T23:59:59Z',
    scope: 'all',
    clamped: false,
    templateCount: 2,
    authorCount: 2,
    total: 5,
    succeeded: 3,
    failed: 1,
    pending: 1,
    successRate: 0.6,
    authors: [
      {
        ownerId: 'u_1',
        ownerName: '我',
        templateCount: 1,
        templates: [
          {
            templateKey: 'tpl-a',
            templateName: '模板 A',
            status: 'published',
            currentVersion: 1,
            firstPublishedAt: '2026-11-10T02:00:00Z',
            total: 4,
            succeeded: 2,
            failed: 1,
            pending: 1,
            successRate: 0.5,
            sources: [
              { source: 'video', total: 3, succeeded: 1, failed: 1, pending: 1, successRate: 1 / 3, quantity: 1, durationSec: 12 },
              { source: 'image', total: 1, succeeded: 1, failed: 0, pending: 0, successRate: 1, quantity: 3, durationSec: 0 },
            ],
          },
        ],
      },
      {
        ownerId: 'u_2',
        ownerName: '同事',
        templateCount: 1,
        templates: [
          {
            templateKey: 'tpl-b',
            templateName: '模板 B',
            status: 'published',
            currentVersion: 1,
            firstPublishedAt: '2026-11-12T02:00:00Z',
            total: 1,
            succeeded: 1,
            failed: 0,
            pending: 0,
            successRate: 1,
            sources: [
              { source: 'video', total: 1, succeeded: 1, failed: 0, pending: 0, successRate: 1, quantity: 1, durationSec: 8 },
            ],
          },
        ],
      },
    ],
    sources: ['video', 'image'],
    ...overrides,
  };
}

const record: UsageRecordOut = {
  id: 'task1',
  source: 'video',
  title: '测试视频',
  status: 'completed',
  modelId: 'seedance-2.5',
  modelName: 'Seedance 2.5',
  quantity: 1,
  durationSec: 12,
  createdAt: '2026-11-20T02:00:00Z',
  ownerId: 'u_1',
  ownerName: '我',
  detailUrl: '/tasks?source=video&keyword=task1',
  templateKey: null,
  templateName: null,
  cost: {
    amountFen: null,
    state: 'unknown',
    kind: null,
    converted: false,
    refundedFen: 0,
    occurredAt: null,
  },
};

function recordWith(overrides: Partial<UsageRecordOut>): UsageRecordOut {
  return {...record, ...overrides};
}

function App({
  permissions = ['usage:read'],
  entry = '/usage',
}: {
  permissions?: string[];
  entry?: string;
}) {
  return (
    <MemoryRouter initialEntries={[entry]}>
      <AccessProvider subject={{id: 'u_1', name: '我', roles: [], permissions}}>
        <UsagePage />
      </AccessProvider>
    </MemoryRouter>
  );
}

beforeEach(() => {
  mock.overviewEnabled = true;
  mock.recordsEnabled = true;
  mock.costEnabled = false;
  mock.templatesEnabled = false;
  mock.templates = {
    data: templatesResult(),
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
  mock.overview = {
    data: overviewResult(),
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
  mock.records = {
    data: {items: [record], total: 1, page: 1, pageSize: 20},
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
  mock.cost = {
    data: costResult(),
    isPending: false,
    isFetching: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
});

describe('用量看板页面', () => {
  it('概览展示汇总、趋势与构成', () => {
    render(<App />);
    /* 主卡标签是 <p>：图例里也有一个「已产出」，按标签选才不会撞上两个匹配 */
    expect(screen.getByText('已产出', { selector: 'p' })).toBeInTheDocument();
    expect(screen.getByText('成功率')).toBeInTheDocument();
    expect(screen.getByText('70.0%')).toBeInTheDocument();
    expect(screen.getByText('Seedance 2.5')).toBeInTheDocument();
    expect(screen.getByText('模板 × 使用人')).toBeInTheDocument();
    expect(screen.getByText('模板 A')).toBeInTheDocument();
    expect(screen.getByText('同事')).toBeInTheDocument();
  });

  it('没接数据来源时给出提示，而不是假装用量为零', () => {
    mock.overview = {
      data: overviewResult({sources: []}),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App />);
    // 提示用的是 `status` 而不是 `alert`：它不打断读屏当前朗读
    expect(screen.getByRole('status')).toHaveTextContent('暂无可用的数据来源');
  });

  it('明细页签只请求明细，不重复请求概览', () => {
    render(<App />);
    expect(mock.recordsEnabled).toBe(false);

    fireEvent.click(screen.getByRole('button', {name: '明细'}));
    expect(mock.recordsEnabled).toBe(true);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByText('测试视频')).toBeInTheDocument();
  });

  it('没有 usage:read:all 时「全部成员」不可选', () => {
    render(<App />);
    const option = screen.getByRole('radio', {name: '全部成员'});
    expect(option).toBeDisabled();
    expect(option).toHaveAttribute('title', '需要「查看全部用量」权限');
  });

  it('有 usage:read:all 时「全部成员」可选，并按全部范围请求', () => {
    render(<App permissions={['usage:read', 'usage:read:all']} />);
    const option = screen.getByRole('radio', {name: '全部成员'});
    expect(option).not.toBeDisabled();

    fireEvent.click(option);
    expect(mock.overviewParams.scope).toBe('all');
  });

  it('URL 里带着 scope=all 但没有权限时降级成 mine', () => {
    render(<App entry="/usage?scope=all" />);
    // 后端也会降级；界面不能显示「全部成员」却只给别人的空数据
    expect(mock.overviewParams.scope).toBe('mine');
  });

  it('换区间会带上新的起止日期，并回到第 1 页', () => {
    render(<App entry="/usage?page=3" />);
    expect(mock.recordsParams.page).toBe(3);

    fireEvent.click(screen.getByRole('radio', {name: '近 7 天'}));
    expect(mock.overviewParams.start).not.toBe(mock.overviewParams.end);
    expect(mock.recordsParams.page).toBe(1);
  });

  it('粒度只影响趋势，明细不关心', () => {
    render(<App />);
    fireEvent.click(screen.getByRole('radio', {name: '按周'}));
    expect(mock.overviewParams.granularity).toBe('week');
    expect(mock.recordsParams).not.toHaveProperty('granularity');
  });
});

describe('用量看板 · 花费页签', () => {
  it('花费页签只请求花费接口，并显示实付与未覆盖', () => {
    render(<App />);
    /* 没点到花费页签时不发这次计费聚合 —— 只看用量的人不该白等。 */
    expect(mock.costEnabled).toBe(false);

    fireEvent.click(screen.getByRole('button', {name: '花费'}));

    expect(mock.costEnabled).toBe(true);
    expect(mock.overviewEnabled).toBe(false);
    expect(mock.recordsEnabled).toBe(false);
    expect(screen.getAllByText('¥12.34').length).toBeGreaterThan(0);
    expect(screen.getByText(/未覆盖 1/)).toBeInTheDocument();
  });

  it('花费趋势也能按周看', () => {
    render(<App entry="/usage?tab=cost" />);
    fireEvent.click(screen.getByRole('radio', {name: '按周'}));
    expect(mock.costParams.granularity).toBe('week');
  });

  it('花费的「今天」按上海日历，概览仍按 UTC', () => {
    /* UTC 2026-12-04 17:00 = 上海 12 月 5 日凌晨 1 点，UTC 日期还停在 4 号。
       花费按扣费时的上海日历归日（后端 `shanghai_today`），最后一桶必须是 5 号；
       换成 UTC 日期就会停在 4 号，上海 0–8 点之间的花费整段掉出「近 7 天」。 */
    vi.useFakeTimers({toFake: ['Date']});
    vi.setSystemTime(new Date('2026-12-04T17:00:00Z'));
    try {
      render(<App entry="/usage?tab=cost" />);

      expect(mock.costParams).toMatchObject({start: '2026-11-06', end: '2026-12-05'});
      /* 计数图表不动：概览与明细仍按 UTC 取日期（近 30 天 = 11-05 → 12-04）。 */
      expect(mock.overviewParams).toMatchObject({start: '2026-11-05', end: '2026-12-04'});
    } finally {
      vi.useRealTimers();
    }
  });

  it('表头日期跟着页签换日历：花费用上海日，且不再写 UTC', () => {
    /* 表头原先固定写「{计数区间} UTC」。花费页签取的是上海日区间，同一屏上
       日期和「UTC」对不上：上海 0–8 点会差一天，用户照表头去核对就核对错。 */
    vi.useFakeTimers({toFake: ['Date']});
    vi.setSystemTime(new Date('2026-12-04T17:00:00Z'));
    try {
      render(<App entry="/usage?tab=cost" />);

      expect(screen.getByText(/2026-11-06 → 2026-12-05（上海日）/).textContent).toBe(
        '2026-11-06 → 2026-12-05（上海日）',
      );
      expect(screen.queryByText(/UTC/)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('概览页签的表头仍是 UTC 区间', () => {
    /* 计数图表的桶按 UTC 归日，概览与明细这一侧的表头必须继续标 UTC。 */
    vi.useFakeTimers({toFake: ['Date']});
    vi.setSystemTime(new Date('2026-12-04T17:00:00Z'));
    try {
      render(<App />);

      expect(screen.getByText(/2026-11-05 → 2026-12-04 UTC/).textContent).toBe(
        '2026-11-05 → 2026-12-04 UTC',
      );
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('用量看板 · 自定义日期区间', () => {
  it('区间里多一个「自定义」，选中后出现起止两个日期框', () => {
    render(<App />);
    expect(screen.getByRole('radio', { name: '自定义' })).toBeInTheDocument();
    /* 没选自定义时不该摆两个空框占地方 */
    expect(screen.queryByLabelText('起始日期')).toBeNull();

    fireEvent.click(screen.getByRole('radio', { name: '自定义' }));
    expect(screen.getByLabelText('起始日期')).toBeInTheDocument();
    expect(screen.getByLabelText('结束日期')).toBeInTheDocument();
  });

  it('URL 里带起止日期时按自定义取数', () => {
    render(<App entry="/usage?range=custom&start=2026-11-10&end=2026-11-20" />);
    expect(mock.overviewParams).toMatchObject({ start: '2026-11-10', end: '2026-11-20' });
    expect(mock.recordsParams).toMatchObject({ start: '2026-11-10', end: '2026-11-20' });
  });

  it('改日期框后取数区间跟着变', () => {
    render(<App entry="/usage?range=custom&start=2026-11-10&end=2026-11-20" />);

    fireEvent.change(screen.getByLabelText('起始日期'), { target: { value: '2026-11-05' } });
    expect(mock.overviewParams.start).toBe('2026-11-05');
    expect(mock.overviewParams.end).toBe('2026-11-20');
  });

  it('换回预设时把自定义的起止清掉', () => {
    render(<App entry="/usage?range=custom&start=2026-11-10&end=2026-11-20" />);

    fireEvent.click(screen.getByRole('radio', { name: '近 7 天' }));
    /* URL 里留着旧日期会盖住预设区间：页头显示的那段与实际取的那段就对不上。 */
    expect(mock.overviewParams.start).not.toBe('2026-11-10');
    expect(mock.overviewParams.end).not.toBe('2026-11-20');
  });

  it('只填一端时，另一端按默认补齐（今天）', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-04T17:00:00Z'));
    try {
      render(<App entry="/usage?range=custom&start=2026-11-10" />);
      /* 缺结束日 → 按 UTC 的今天（12-04）收口，与后端默认同一口径 */
      expect(mock.overviewParams).toMatchObject({ start: '2026-11-10', end: '2026-12-04' });
      expect(screen.getByText(/未填的一端按默认取/)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('起止写反了按反过来读（与后端同一口径）', () => {
    render(<App entry="/usage?range=custom&start=2026-11-20&end=2026-11-10" />);
    expect(mock.overviewParams).toMatchObject({ start: '2026-11-10', end: '2026-11-20' });
  });

  it('区间超过上限时按后端同一口径截断：页头显示的与取数一致', () => {
    render(<App entry="/usage?range=custom&start=2024-01-01&end=2026-12-01" />);
    /* 后端 `_clamp_days` 把起点收到 end 往前 365 天。前端不跟着截的话，
       页头显示两年、数据只有最近 366 天 —— 用户照页头核对会核对错，
       而花费那一屏连后端的 clamped 信号都没有（它的汇总出参没这个字段）。 */
    expect(mock.overviewParams.end).toBe('2026-12-01');
    expect(mock.overviewParams.start).toBe('2025-12-01');
    expect(screen.getByText(/已按最近 366 天统计/)).toBeInTheDocument();
    expect(screen.getByText(/2025-12-01 → 2026-12-01 UTC/).textContent).toBe(
      '2025-12-01 → 2026-12-01 UTC',
    );
  });

  it('表头显示自定义区间的实际起止', () => {
    render(<App entry="/usage?range=custom&start=2026-11-10&end=2026-11-20" />);
    expect(screen.getByText(/2026-11-10 → 2026-11-20 UTC/).textContent).toBe(
      '2026-11-10 → 2026-11-20 UTC',
    );
  });
});

describe('用量看板 · 明细的金额与模板', () => {
  it('金额与模板两列：免费不摆金额，未知不冒充 0，预估标明未结算', () => {
    const paid = recordWith({
      id: 'paid',
      title: '付费视频',
      templateKey: 'tpl-a',
      templateName: '模板 A',
      cost: {
        amountFen: 1234,
        state: 'settled',
        kind: 'money',
        converted: false,
        refundedFen: 0,
        occurredAt: '2026-11-20T03:00:00Z',
      },
    });
    const free = recordWith({
      id: 'free',
      title: '免费视频',
      cost: {
        amountFen: 0,
        state: 'free',
        kind: null,
        converted: false,
        refundedFen: 0,
        occurredAt: null,
      },
    });
    const unknown = recordWith({
      id: 'unknown',
      title: '无数据视频',
      cost: {
        amountFen: null,
        state: 'unknown',
        kind: null,
        converted: false,
        refundedFen: 0,
        occurredAt: null,
      },
    });
    const estimate = recordWith({
      id: 'estimate',
      title: '预估值视频',
      cost: {
        amountFen: 990,
        state: 'estimate',
        kind: 'money',
        converted: false,
        refundedFen: 0,
        occurredAt: null,
      },
    });
    mock.records = {
      data: {items: [paid, free, unknown, estimate], total: 4, page: 1, pageSize: 20},
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };

    render(<App entry="/usage?tab=records" />);

    expect(screen.getByRole('columnheader', {name: '金额'})).toBeInTheDocument();
    expect(screen.getByRole('columnheader', {name: '模板'})).toBeInTheDocument();
    expect(screen.getByText('模板 A')).toBeInTheDocument();
    expect(screen.getByText('¥12.34')).toBeInTheDocument();

    const freeRow = screen.getByText('免费视频').closest('tr') as HTMLElement;
    expect(within(freeRow).getByText('免费')).toBeInTheDocument();
    /* 免费队列：一个金额都不摆，¥0.00 也不行 —— 那会被读成「花了 0 元」。 */
    expect(within(freeRow).queryByText(/¥/)).toBeNull();

    const unknownRow = screen.getByText('无数据视频').closest('tr') as HTMLElement;
    /* 模板与金额都未知：两格都是占位符，不退化成 0。 */
    expect(within(unknownRow).getAllByText('—').length).toBeGreaterThanOrEqual(2);

    const estimateRow = screen.getByText('预估值视频').closest('tr') as HTMLElement;
    expect(within(estimateRow).getByText('预估（未结算）')).toBeInTheDocument();
  });

  it('金额是净额：有退款时把退款额标出来，免费队列连退款也不摆', () => {
    const refunded = recordWith({
      id: 'refunded',
      title: '退款视频',
      cost: {
        amountFen: 1200,
        state: 'settled',
        kind: 'money',
        converted: false,
        refundedFen: 450,
        occurredAt: '2026-11-20T04:00:00Z',
      },
    });
    const freeRefunded = recordWith({
      id: 'free-refunded',
      title: '免费退款视频',
      cost: {
        amountFen: 0,
        state: 'free',
        kind: null,
        converted: false,
        refundedFen: 1234,
        occurredAt: null,
      },
    });
    mock.records = {
      data: {items: [refunded, freeRefunded], total: 2, page: 1, pageSize: 20},
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };

    render(<App entry="/usage?tab=records" />);

    /* 「金额为净额，有退款时必须标注」：只给 ¥12.00 会让人以为这单实花十二块。 */
    const refundedRow = screen.getByText('退款视频').closest('tr') as HTMLElement;
    expect(within(refundedRow).getByText(/已退款/).textContent).toBe('¥12.00 · 已退款 ¥4.50');

    /* 免费队列不摆任何金额 —— 退款额也不能从这一格漏出来。 */
    const freeRow = screen.getByText('免费退款视频').closest('tr') as HTMLElement;
    expect(within(freeRow).getByText('免费')).toBeInTheDocument();
    expect(within(freeRow).queryByText(/¥/)).toBeNull();
  });
});

describe('用量看板 · 换区间时页面不抖', () => {
  /* 「改一下日期抖一下」的页面层守卫（2026-12-07 实测修复）。
     抖动的两半：
       1. 数据半 —— queryKey 一变，新 query 没有缓存，整页塌成骨架再撑回来。
          治在 `usage.queries.ts` 的 `keepPreviousData`（用例在那边）。
       2. 布局半 —— 提示句原先混在筛选条那一行里。那一行是可换行的 flex，
          一句提示出现/消失都可能让整行换行，下面整片内容跟着上下挪一下。
          治法是把提示挪进一条**高度固定**的状态行（`usage-filter-status`），
          提示变不变都不影响它占的位置。

     这里守第 2 半：提示必须落在状态行里，不能回到控件行；
     状态行没有提示时也要在（占住位置），这样提示出现时不会把内容顶下去。 */
  it('区间提示落在固定高度的状态行里，不在可换行的控件行里', () => {
    render(<App entry="/usage?range=custom&start=2026-11-10" />);

    const status = screen.getByTestId('usage-filter-status');
    expect(status).toBeInTheDocument();
    /* 缺结束日 → 提示在状态行里 */
    expect(within(status).getByText(/未填的一端按默认取/)).toBeInTheDocument();
    /* 状态行本身固定高度：提示出现/消失不影响它占的位置 */
    expect(status).toHaveClass('h-4');
  });

  it('没有提示时状态行也在（占住位置）', () => {
    render(<App />);
    const status = screen.getByTestId('usage-filter-status');
    expect(status).toBeInTheDocument();
    expect(status).toHaveClass('h-4');
    expect(within(status).queryByText(/未填的一端按默认取/)).toBeNull();
  });

  it('数据还在刷新时给一句「更新中…」，也放在状态行里', () => {
    /* 换区间后旧数据留在屏上（keepPreviousData），数字暂时没变是正常的 ——
       得有一句说明数据正在刷新，否则用户以为筛选没生效。 */
    mock.overview = {
      data: overviewResult(),
      isLoading: false,
      isFetching: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App />);
    const status = screen.getByTestId('usage-filter-status');
    expect(within(status).getByText('更新中…')).toBeInTheDocument();
  });

  it('首次加载不算「更新中」：那时本来就是骨架屏', () => {
    mock.overview = {
      data: undefined,
      isLoading: true,
      isFetching: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App />);
    const status = screen.getByTestId('usage-filter-status');
    expect(within(status).queryByText('更新中…')).toBeNull();
  });
});

describe('用量看板 · 查看更多', () => {
  it('数据未超过卡片展示上限时不出现「查看更多」', () => {
    render(<App />);
    expect(screen.queryByRole('button', { name: '查看更多' })).toBeNull();
  });

  it('用量构成：超过 8 项时可弹窗查看当前维度全部条目', () => {
    const owners: UsageBreakdownItemOut[] = Array.from({ length: 12 }, (_, index) => {
      const seq = String(index + 1).padStart(2, '0');
      return {
        dimension: 'owner',
        key: `u_${seq}`,
        label: `使用人 ${seq}`,
        total: 100 - index,
        quantity: 100 - index,
        durationSec: 0,
        share: (100 - index) / 100,
      };
    });
    const model = overviewResult().breakdown[0]!;
    mock.overview = {
      data: overviewResult({ breakdown: [model, ...owners] }),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App />);

    /* 默认「按模型」只有 1 项：没有入口 */
    expect(screen.queryByRole('button', { name: '查看更多' })).toBeNull();

    fireEvent.click(screen.getByRole('radio', { name: '按使用人' }));
    expect(screen.getByText('12 项')).toBeInTheDocument();
    expect(screen.queryByText('使用人 09')).toBeNull(); /* 卡片只露前 8 项 */
    fireEvent.click(screen.getByRole('button', { name: '查看更多' }));

    const dialog = screen.getByRole('dialog', { name: '用量构成 · 按使用人' });
    expect(within(dialog).getByText('使用人 01')).toBeInTheDocument();
    expect(within(dialog).getByText('使用人 09')).toBeInTheDocument();
    expect(within(dialog).getByText('使用人 12')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: '关闭' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('模板 × 使用人：超过 Top 10 时弹窗展示全部模板与使用人', () => {
    const rows: UsageTemplateUserOut[] = Array.from({ length: 11 }, (_, index) => {
      const seq = String(index + 1).padStart(2, '0');
      return {
        templateKey: 'tpl-top',
        templateName: '模板 顶',
        ownerId: `u_${seq}`,
        ownerName: `用户 ${seq}`,
        total: 100 - index,
        succeeded: 100 - index,
        quantity: 100 - index,
      };
    });
    mock.overview = {
      data: overviewResult({ templateUsers: rows }),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App />);

    /* 卡片只显示 Top 10 使用人 */
    expect(screen.queryByText('用户 11')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '查看更多' }));

    const dialog = screen.getByRole('dialog', { name: '模板 × 使用人 · 全部' });
    expect(within(dialog).getByText('用户 11')).toBeInTheDocument();
    expect(within(dialog).getByText(/共 1 个模板 × 11 位使用人/)).toBeInTheDocument();
  });
});

function statusTemplates(): UsageTemplateAuthorsOut {
  return templatesResult({
    templateCount: 3,
    authorCount: 2,
    total: 12,
    succeeded: 9,
    failed: 2,
    pending: 1,
    successRate: 0.75,
    authors: [
      {
        ownerId: 'u_1',
        ownerName: '莫不鸿',
        templateCount: 2,
        templates: [
          {
            templateKey: 'tpl-pub',
            templateName: '已发布封装',
            status: 'published',
            currentVersion: 2,
            firstPublishedAt: '2026-11-10T02:00:00Z',
            total: 6,
            succeeded: 5,
            failed: 1,
            pending: 0,
            successRate: 5 / 6,
            sources: [
              {
                source: 'video',
                total: 6,
                succeeded: 5,
                failed: 1,
                pending: 0,
                successRate: 5 / 6,
                quantity: 5,
                durationSec: 300,
              },
            ],
          },
          {
            templateKey: 'tpl-test',
            templateName: '测试中封装',
            status: 'testing',
            currentVersion: 1,
            firstPublishedAt: '2026-11-11T02:00:00Z',
            total: 2,
            succeeded: 1,
            failed: 1,
            pending: 0,
            successRate: 0.5,
            sources: [
              {
                source: 'image',
                total: 2,
                succeeded: 1,
                failed: 1,
                pending: 0,
                successRate: 0.5,
                quantity: 1,
                durationSec: 0,
              },
            ],
          },
        ],
      },
      {
        ownerId: 'u_2',
        ownerName: '同事',
        templateCount: 1,
        templates: [
          {
            templateKey: 'tpl-b',
            templateName: '模板 B',
            status: 'published',
            currentVersion: 1,
            firstPublishedAt: '2026-11-12T02:00:00Z',
            total: 4,
            succeeded: 3,
            failed: 0,
            pending: 1,
            successRate: 0.75,
            sources: [
              {
                source: 'video',
                total: 4,
                succeeded: 3,
                failed: 0,
                pending: 1,
                successRate: 0.75,
                quantity: 3,
                durationSec: 120,
              },
            ],
          },
        ],
      },
    ],
  });
}

function statValue(root: HTMLElement, label: string): string {
  return within(root).getByText(label).nextElementSibling?.textContent ?? '';
}

describe('用量看板 · 封装页签', () => {
  it('封装页签只请求封装接口，默认收起列表并展开后展示每个封装的用量', () => {
    render(<App entry="/usage?tab=templates&scope=all" permissions={['usage:read', 'usage:read:all']} />);
    expect(mock.templatesEnabled).toBe(true);
    expect(mock.overviewEnabled).toBe(false);
    expect(mock.costEnabled).toBe(false);
    expect(mock.recordsEnabled).toBe(false);
    expect(mock.templatesParams.scope).toBe('all');

    /* 汇总卡：区间内首发封装数、使用尝试、成功率 */
    expect(screen.getByText('封装数')).toBeInTheDocument();
    expect(screen.getByText('60.0%')).toBeInTheDocument();

    /* 按作者分组：每个作者一个面板；默认收起，表格行还看不见 */
    expect(screen.getByText('同事')).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.queryByText('模板 A')).toBeNull();

    /* 展开作者面板后才展示他的封装 */
    for (const toggle of screen.getAllByRole('button', { name: '展开列表' })) {
      fireEvent.click(toggle);
    }
    expect(screen.getByText('模板 A')).toBeInTheDocument();
    expect(screen.getByText('tpl-a')).toBeInTheDocument();
    expect(screen.getByText('模板 B')).toBeInTheDocument();
    expect(screen.getAllByText('50.0%').length).toBeGreaterThan(0);
    /* 产出按来源标单位：视频条 / 图片张 */
    expect(screen.getAllByText('1 条 / 3 张').length).toBeGreaterThan(0);
  });

  it('默认收起列表，上方展示作者各维度总数；展开后列表高度封顶可滚动', () => {
    mock.templates = {
      data: statusTemplates(),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App entry="/usage?tab=templates&scope=all" permissions={['usage:read', 'usage:read:all']} />);

    /* 默认全部收起：表格行不渲染 */
    expect(screen.queryByRole('table')).toBeNull();
    const toggles = screen.getAllByRole('button', { name: '展开列表' });
    expect(toggles).toHaveLength(2);
    expect(toggles[0]).toHaveAttribute('aria-expanded', 'false');

    const panel = screen.getByRole('heading', { name: '莫不鸿' }).closest('section') as HTMLElement;
    const summary = within(panel).getByLabelText('莫不鸿各维度总数');
    expect(statValue(summary, '封装')).toBe('2');
    expect(statValue(summary, '尝试')).toBe('8');
    expect(statValue(summary, '成功')).toBe('6');
    expect(statValue(summary, '失败')).toBe('2');
    expect(statValue(summary, '成功率')).toBe('75.0%');
    expect(statValue(summary, '产出')).toBe('5 条 / 1 张');
    expect(statValue(summary, '时长')).toBe('5 分');

    /* 展开：表格出现，外层是固定上限 + 可滚动容器，另一位作者仍保持收起 */
    fireEvent.click(within(panel).getByRole('button', { name: '展开列表' }));
    expect(within(panel).getByRole('button', { name: '收起列表' })).toHaveAttribute('aria-expanded', 'true');
    const scroll = within(panel).getByTestId('template-table-scroll');
    expect(scroll).toHaveClass('max-h-[420px]', 'overflow-auto', 'scroll-thin');
    expect(within(panel).getByText('已发布封装')).toBeInTheDocument();
    expect(within(panel).getByText('测试中封装')).toBeInTheDocument();
    expect(screen.queryByText('模板 B')).toBeNull();

    /* 再点一次收起，表格回到不可见 */
    fireEvent.click(within(panel).getByRole('button', { name: '收起列表' }));
    expect(within(panel).queryByRole('table')).toBeNull();
  });

  it('作者面板内的状态筛选只影响该面板的列表与汇总，顶部指标卡保持全部状态', () => {
    mock.templates = {
      data: statusTemplates(),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App entry="/usage?tab=templates&scope=all" permissions={['usage:read', 'usage:read:all']} />);

    const minePanel = screen.getByRole('heading', { name: '莫不鸿' }).closest('section') as HTMLElement;
    const otherPanel = screen.getByRole('heading', { name: '同事' }).closest('section') as HTMLElement;

    expect(
      within(minePanel).getByRole('radiogroup', { name: '莫不鸿 · 状态筛选' }),
    ).toBeInTheDocument();
    fireEvent.click(within(minePanel).getByRole('radio', { name: '测试中' }));

    const mineSummary = within(minePanel).getByLabelText('莫不鸿各维度总数');
    expect(statValue(mineSummary, '封装')).toBe('1');
    expect(statValue(mineSummary, '尝试')).toBe('2');
    expect(statValue(mineSummary, '成功')).toBe('1');
    expect(statValue(mineSummary, '失败')).toBe('1');
    expect(statValue(mineSummary, '成功率')).toBe('50.0%');
    expect(statValue(mineSummary, '产出')).toBe('1 张');
    expect(statValue(mineSummary, '时长')).toBe('—');
    expect(
      within(minePanel).getByText('1 / 2 个封装 · 使用数据不限发起人'),
    ).toBeInTheDocument();

    /* 同事面板不受影响，仍是全部状态 */
    const otherSummary = within(otherPanel).getByLabelText('同事各维度总数');
    expect(statValue(otherSummary, '封装')).toBe('1');
    expect(statValue(otherSummary, '尝试')).toBe('4');

    /* 顶部指标卡仍是所有作者、全部状态的全局总数 */
    expect(
      within(screen.getByText('封装数').parentElement as HTMLElement).getByText('3'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByText('使用尝试').parentElement as HTMLElement).getByText('12'),
    ).toBeInTheDocument();

    /* 展开莫不鸿：只剩「测试中」的封装 */
    fireEvent.click(within(minePanel).getByRole('button', { name: '展开列表' }));
    expect(within(minePanel).getByText('测试中封装')).toBeInTheDocument();
    expect(within(minePanel).queryByText('已发布封装')).toBeNull();

    /* 切到「已下架」（该作者没有）：汇总归零、成功率不写成 0%，列表提示没有该状态 */
    fireEvent.click(within(minePanel).getByRole('radio', { name: '已下架' }));
    const emptySummary = within(minePanel).getByLabelText('莫不鸿各维度总数');
    expect(statValue(emptySummary, '封装')).toBe('0');
    expect(statValue(emptySummary, '尝试')).toBe('0');
    expect(statValue(emptySummary, '成功率')).toBe('—');
    expect(statValue(emptySummary, '产出')).toBe('—');
    expect(statValue(emptySummary, '时长')).toBe('—');
    expect(within(minePanel).getByText('该作者没有「已下架」状态的封装')).toBeInTheDocument();
  });

  it('没有 usage:read:all 时封装页签按 mine 请求、只显示自己的封装', () => {
    mock.templates = {
      data: templatesResult({
        scope: 'mine',
        authorCount: 1,
        templateCount: 1,
        authors: [templatesResult().authors[0]],
      }),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App entry="/usage?tab=templates" />);
    expect(mock.templatesEnabled).toBe(true);
    expect(mock.templatesParams.scope).toBe('mine');
    /* 页头的范围标签和面板标题都写「我的封装」，按全部命中校验 */
    expect(screen.getAllByText('我的封装').length).toBeGreaterThanOrEqual(1);
    /* 默认收起：展开自己的面板后才看得到封装行，别人的封装始终不在 */
    expect(screen.queryByText('模板 A')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '展开列表' }));
    expect(screen.getByText('模板 A')).toBeInTheDocument();
    expect(screen.queryByText('模板 B')).toBeNull();
  });

  it('该区间没有首次公开发布的封装时给出空态', () => {
    mock.templates = {
      data: templatesResult({
        templateCount: 0,
        authorCount: 0,
        total: 0,
        succeeded: 0,
        failed: 0,
        pending: 0,
        successRate: 0,
        authors: [],
      }),
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App entry="/usage?tab=templates" />);
    expect(screen.getByText('该区间没有首次公开发布的封装')).toBeInTheDocument();
  });
});
