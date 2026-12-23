import { useEffect, useMemo, useState } from 'react';
import { BarChart3, Loader2, RefreshCw } from 'lucide-react';
import {
  Button,
  EmptyState,
  ErrorState,
  Notice,
  PageHeader,
  Panel,
  PanelHeader,
  SearchInput,
  Select,
  Skeleton,
} from '@/shared/ui';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import {
  useYytAccounts,
  useYytInvestment,
  useYytPlatforms,
} from '@app/entities/yyt/api/yyt.queries';
import { formatYytNumber } from '@app/entities/yyt/model/format';
import type { YytMetric } from '@app/entities/yyt/model/types';
import { TrendBars } from '@app/features/yyt/ui/TrendBars';
import { MaterialsPanel } from '@app/features/yyt/ui/MaterialsPanel';

const DATE_INPUT_CLASS =
  'h-8 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft transition-colors duration-150 hover:border-gold-line hover:text-ink focus:border-gold focus:outline-none focus:ring-2 focus:ring-primary/70';

function isoDate(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return y + '-' + m + '-' + d;
}

function defaultRange(): { start: string; end: string } {
  const end = new Date();
  end.setDate(end.getDate() - 1);
  const start = new Date(end);
  start.setDate(end.getDate() - 6);
  return { start: isoDate(start), end: isoDate(end) };
}

function MetricCard({ metric }: { metric: YytMetric }) {
  return (
    <Panel className="flex flex-col gap-1 p-4">
      <p className="text-meta text-ink-mute">{metric.label}</p>
      <p className="font-mono text-title font-medium tabular-nums text-ink">
        {formatYytNumber(metric.now)}
        <span className="ml-1 text-meta font-normal text-ink-mute">{metric.unit}</span>
      </p>
      <p className="font-mono text-micro tabular-nums text-ink-mute">
        上期 {formatYytNumber(metric.lastWeek)}
        {metric.rate !== null ? ' · 本期/上期 ' + formatYytNumber(metric.rate) + '×' : ''}
      </p>
    </Panel>
  );
}

export default function ReportsPage() {
  const initial = useMemo(defaultRange, []);
  const [startDate, setStartDate] = useState(initial.start);
  const [endDate, setEndDate] = useState(initial.end);
  const [platform, setPlatform] = useState('qianchuan');
  const [accountKeyword, setAccountKeyword] = useState('');
  const keyword = useDebouncedValue(accountKeyword, 300);
  const [advertiserId, setAdvertiserId] = useState('');
  const [advertiserName, setAdvertiserName] = useState('');
  const [refreshNonce, setRefreshNonce] = useState(0);

  const platformsQ = useYytPlatforms();
  const platforms = useMemo(
    () => (platformsQ.data ?? []).filter((p) => p.ok && p.accountCount > 0),
    [platformsQ.data],
  );
  const currentPlatform = platforms.find((p) => p.id === platform) ?? null;
  const reportSupported = currentPlatform?.reportSupported ?? false;

  const accountsQ = useYytAccounts(
    { platform, keyword, page: 1, pageSize: 100 },
    !!currentPlatform || platformsQ.isPending,
  );
  const accounts = useMemo(() => accountsQ.data?.items ?? [], [accountsQ.data]);

  useEffect(() => {
    if (platformsQ.isPending || platforms.length === 0) return;
    if (!platforms.some((p) => p.id === platform)) {
      const first = platforms.find((p) => p.reportSupported) ?? platforms[0];
      setPlatform(first.id);
      setAdvertiserId('');
      setAdvertiserName('');
      setAccountKeyword('');
    }
  }, [platform, platforms, platformsQ.isPending]);

  const platformOptions = platforms.map((p) => ({
    value: p.id,
    label: p.label + '（' + p.accountCount + '）',
  }));

  const accountOptions = useMemo(() => {
    const options = [{ value: '', label: '全部账户（' + (accountsQ.data?.total ?? 0) + '）' }];
    if (advertiserId && !accounts.some((a) => a.id === advertiserId)) {
      options.push({ value: advertiserId, label: advertiserName || advertiserId });
    }
    for (const account of accounts) options.push({ value: account.id, label: account.name });
    return options;
  }, [accounts, accountsQ.data?.total, advertiserId, advertiserName]);

  const dateError =
    startDate && endDate && endDate < startDate ? '结束日期不能早于开始日期' : '';
  const reportParams = useMemo(
    () => ({
      startDate,
      endDate,
      platform,
      ...(advertiserId ? { advertiserId, advertiserName } : {}),
      refresh: refreshNonce > 0,
    }),
    [startDate, endDate, platform, advertiserId, advertiserName, refreshNonce],
  );
  const investmentQ = useYytInvestment(reportParams, reportSupported && !dateError);
  const data = investmentQ.data;

  const onPlatformChange = (next: string) => {
    setPlatform(next);
    setAdvertiserId('');
    setAdvertiserName('');
    setAccountKeyword('');
  };

  /* 平台列表还在加载时也先挂素材明细：它的筛选项 / 素材和平台、大盘并行请求，不串行等。 */
  const showMaterials =
    !platformsQ.isError && (platformsQ.isPending || (platforms.length > 0 && reportSupported));

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="投放报表"
        meta={<span>柚柚兔 · 只读数据</span>}
        actions={
          <Button
            variant="secondary"
            icon={<RefreshCw size={14} />}
            onClick={() => setRefreshNonce((n) => n + 1)}
            loading={investmentQ.isFetching}
            disabled={!reportSupported || !!dateError}
          >
            刷新
          </Button>
        }
      />

      {platformsQ.isError ? (
        <Panel>
          <ErrorState
            title="平台列表加载失败"
            error={platformsQ.error}
            onRetry={() => void platformsQ.refetch()}
          />
        </Panel>
      ) : platformsQ.isPending ? (
        <Skeleton className="h-16 w-full rounded-card" />
      ) : platforms.length === 0 ? (
        <Panel>
          <EmptyState
            icon={<BarChart3 size={28} />}
            title="暂无可用平台"
            description="当前柚柚兔账号下没有已授权的投放账户。"
          />
        </Panel>
      ) : (
        <>
          <Panel className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Select
                aria-label="投放平台"
                value={platform}
                options={platformOptions}
                onChange={(event) => onPlatformChange(event.target.value)}
              />
              {reportSupported ? (
                <>
                  <SearchInput
                    aria-label="搜索广告账户"
                    placeholder="搜索广告账户…"
                    value={accountKeyword}
                    onChange={(event) => setAccountKeyword(event.target.value)}
                    wrapperClassName="w-[200px]"
                  />
                  <Select
                    aria-label="广告账户"
                    value={advertiserId}
                    options={accountOptions}
                    onChange={(event) => {
                      const id = event.target.value;
                      setAdvertiserId(id);
                      setAdvertiserName(accounts.find((a) => a.id === id)?.name ?? '');
                    }}
                  />
                </>
              ) : null}
              <div className="flex flex-wrap items-center gap-1.5 text-body text-ink-mute">
                <span>统计日期</span>
                <input
                  type="date"
                  aria-label="开始日期"
                  value={startDate}
                  max={endDate || undefined}
                  onChange={(event) => setStartDate(event.target.value)}
                  className={DATE_INPUT_CLASS}
                />
                <span>至</span>
                <input
                  type="date"
                  aria-label="结束日期"
                  value={endDate}
                  min={startDate || undefined}
                  onChange={(event) => setEndDate(event.target.value)}
                  className={DATE_INPUT_CLASS}
                />
              </div>
            </div>
            {dateError ? <Notice tone="error">{dateError}</Notice> : null}
            {reportSupported && accountsQ.data ? (
              <p className="font-mono text-micro tabular-nums text-ink-mute">
                已授权账户 {accountsQ.data.total} 个
                {keyword
                  ? ' · 当前匹配 ' + accountsQ.data.items.length + ' 个'
                  : accountsQ.data.total > accountsQ.data.items.length
                    ? ' · 已列出前 ' + accountsQ.data.items.length + ' 个，可输入关键词查找'
                    : ''}
              </p>
            ) : null}
            {reportSupported && accountsQ.isError ? (
              <Notice tone="warning">广告账户列表加载失败，可继续查看全部账户的报表。</Notice>
            ) : null}
          </Panel>

          {!reportSupported && currentPlatform ? (
            <>
              <Notice tone="info" title={currentPlatform.label + ' 的投放报表暂未接入'}>
                当前版本只接入巨量千川的投放报表；该平台已授权的账户如下，暂不展示报表数据。
              </Notice>
              <Panel>
                <PanelHeader
                  title="已授权账户"
                  meta={(accountsQ.data?.total ?? 0) + ' 个'}
                />
                {accountsQ.isPending ? (
                  <div className="flex flex-col gap-2">
                    <Skeleton className="h-6 w-full" />
                    <Skeleton className="h-6 w-2/3" />
                  </div>
                ) : accountsQ.isError ? (
                  <ErrorState
                    title="账户列表加载失败"
                    error={accountsQ.error}
                    onRetry={() => void accountsQ.refetch()}
                  />
                ) : accounts.length === 0 ? (
                  <p className="text-meta text-ink-mute">暂无已授权账户</p>
                ) : (
                  <ul className="divide-y divide-line-soft">
                    {accounts.map((account) => (
                      <li
                        key={account.id}
                        className="flex items-baseline justify-between gap-3 py-2 text-xs"
                      >
                        <span className="min-w-0 truncate text-ink">{account.name}</span>
                        <span className="shrink-0 font-mono text-micro tabular-nums text-ink-mute">
                          {account.id}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            </>
          ) : null}

          {reportSupported ? (
            investmentQ.isPending && !dateError ? (
              <div className="flex flex-col gap-4" role="status" aria-live="polite">
                <p className="flex items-center gap-1.5 text-meta text-ink-mute">
                  <Loader2 size={13} className="animate-spin" /> 正在加载投放报表…
                </p>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  {[0, 1, 2, 3].map((i) => (
                    <Skeleton key={i} className="h-24 w-full rounded-card" />
                  ))}
                </div>
                <Skeleton className="h-56 w-full rounded-card" />
              </div>
            ) : investmentQ.isError ? (
              <Panel>
                <ErrorState
                  title="投放报表加载失败"
                  error={investmentQ.error}
                  onRetry={() => void investmentQ.refetch()}
                />
              </Panel>
            ) : data ? (
              <>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  {data.metrics.map((metric) => (
                    <MetricCard key={metric.key} metric={metric} />
                  ))}
                </div>
                <Panel>
                  <PanelHeader
                    title="分日趋势"
                    meta={
                      data.startDate +
                      ' ~ ' +
                      data.endDate +
                      (data.latestTime ? ' · 数据更新 ' + data.latestTime : '') +
                      (investmentQ.isFetching ? ' · 更新中…' : '')
                    }
                  />
                  {data.trend.length === 0 ? (
                    <p className="py-6 text-center text-meta text-ink-mute">
                      当前区间暂无分日趋势数据
                    </p>
                  ) : (
                    <div className="grid gap-5 md:grid-cols-2">
                      <TrendBars
                        title="每日消耗"
                        unit="元"
                        points={data.trend.map((p) => ({ label: p.date, value: p.statCost }))}
                      />
                      <TrendBars
                        title="每日成交金额"
                        unit="元"
                        tone="primary"
                        points={data.trend.map((p) => ({ label: p.date, value: p.payOrderAmount }))}
                      />
                    </div>
                  )}
                </Panel>
                {data.trend.length > 0 ? (
                  <Panel>
                    <PanelHeader title="分日明细" meta={data.trend.length + ' 天'} />
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[520px] border-collapse text-xs">
                        <thead>
                          <tr className="border-b border-line text-left text-meta text-ink-mute">
                            <th className="py-2 pr-3 font-medium">日期</th>
                            <th className="py-2 pr-3 text-right font-medium">消耗（元）</th>
                            <th className="py-2 pr-3 text-right font-medium">成交金额（元）</th>
                            <th className="py-2 pr-3 text-right font-medium">成交订单数</th>
                            <th className="py-2 text-right font-medium">订单 ROI</th>
                          </tr>
                        </thead>
                        <tbody>
                          {data.trend.map((point) => (
                            <tr key={point.date} className="border-b border-line-soft last:border-0">
                              <td className="py-2 pr-3 font-mono tabular-nums text-ink-soft">
                                {point.date}
                              </td>
                              <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                                {formatYytNumber(point.statCost)}
                              </td>
                              <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                                {formatYytNumber(point.payOrderAmount)}
                              </td>
                              <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                                {formatYytNumber(point.payOrderCount, 0)}
                              </td>
                              <td className="py-2 text-right font-mono tabular-nums text-ink">
                                {formatYytNumber(point.roi)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Panel>
                ) : null}
                {!data.hasData ? (
                  <p className="text-meta text-ink-mute">
                    统计窗口 {data.startDate} ~ {data.endDate} 内，
                    {data.advertiserName ? '账户「' + data.advertiserName + '」' : '全部账户'}
                    暂无可展示的投放数据。
                  </p>
                ) : null}
              </>
            ) : null
          ) : null}
        </>
      )}

      {showMaterials ? (
        <MaterialsPanel
          startDate={startDate}
          endDate={endDate}
          enabled={!dateError && !!startDate && !!endDate}
          refreshNonce={refreshNonce}
        />
      ) : null}
    </div>
  );
}
