import { useCallback, useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useCan } from '@/shared/access/use-access';
import {
  ErrorState,
  Notice,
  PageHeader,
  Segmented,
  Tabs,
  TextInput,
  type TabItem,
} from '@/shared/ui';
import {
  useUsageCost,
  useUsageOverview,
  useUsageRecords,
  useUsageTemplates,
} from '@app/entities/usage/api/usage.queries';
import type { UsageGranularity, UsageScope } from '@app/entities/usage/model/types';
import { OverviewSection } from './OverviewSection';
import CostSection from './CostSection';
import { RecordsSection } from './RecordsSection';
import { TemplateAuthorsSection } from './TemplateAuthorsSection';
import {
  GRANULARITY_OPTIONS,
  MAX_RANGE_DAYS,
  RANGE_OPTIONS,
  SCOPE_OPTIONS,
  parseIsoDate,
  rangeBounds,
  rangeDays,
  resolveCustomBounds,
  shanghaiRangeBounds,
  shanghaiToday,
  utcToday,
  type RangeKey,
} from './range';

/** 明细每页条数。后端上限 100，这里取 20 —— 一屏能扫完，又不至于一次拉太多。 */
const PAGE_SIZE = 20;

/** 封装页签的「数据范围」是作者范围：选项文案跟着页签换，避免与概览的「全部成员」混淆。 */
const TEMPLATE_SCOPE_OPTIONS: { value: UsageScope; label: string }[] = [
  { value: 'mine', label: '我的封装' },
  { value: 'all', label: '全部作者' },
];

type TabKey = 'overview' | 'templates' | 'cost' | 'records';

/**
 * 用量看板。
 *
 * ## 页面为什么分成「概览 / 花费 / 明细」三页签
 *
 * 三者的读者不是同一个人：管理者看**概览**（这段时间生成了多少、趋势如何、
 * 谁用得最多），财务/负责人看**花费**（花了多少、谁花的、哪个模板花的），
 * 执行的人看**明细**（我昨天那条成片到底有没有算进去）。
 * 混在一屏里，明细的表格会把上方的指标卡挤到折叠线以下 —— 首屏变成一张
 * 要滚的表，趋势图反而没人看。花费还多一层理由：它读的是计费事件表，
 * 与业务表不是同一个数据源，塞进概览会让只看用量的人白等一次聚合。
 *
 * ## 筛选条件全部挂在 URL 上
 *
 * 与任务中心同一条规矩：可分享、可回退、刷新不丢。看板尤其需要 —— 「你上
 * 个月 30 天、按周、全部成员的那张图」是要被贴到群里的。
 */
export default function UsagePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const canReadAll = useCan('usage:read:all');

  /* ---------- 从 URL 读筛选条件 ---------- */
  const rangeParam = searchParams.get('range');
  const range: RangeKey = RANGE_OPTIONS.some((option) => option.value === rangeParam)
    ? (rangeParam as RangeKey)
    : '30d';
  /* 自定义区间的起止（可只填一端，另一端走默认）。
     「是不是自定义」由 range=custom 决定，不看有没有日期：用户只填了起始日
     也是自定义的一端，缺的那端按后端同一套默认补齐。 */
  const customStart = parseIsoDate(searchParams.get('start'));
  const customEnd = parseIsoDate(searchParams.get('end'));
  const granularityParam = searchParams.get('granularity');
  const granularity: UsageGranularity = granularityParam === 'week' ? 'week' : 'day';
  const scopeParam = searchParams.get('scope');
  const requestedScope: UsageScope = scopeParam === 'all' ? 'all' : 'mine';
  /* 没有 `usage:read:all` 时 URL 里可能残留 scope=all（手改链接、或者权限被
     回收）。后端会把越权请求降级成 mine，界面也必须显示 mine —— 否则用户看着
     「全部成员」，数据其实只有自己的，这个不一致比不给看更糟。 */
  const scope: UsageScope = requestedScope === 'all' && canReadAll ? 'all' : 'mine';
  const tabParam = searchParams.get('tab');
  const tab: TabKey =
    tabParam === 'records'
      ? 'records'
      : tabParam === 'cost'
        ? 'cost'
        : tabParam === 'templates'
          ? 'templates'
          : 'overview';
  const page = Math.max(1, Math.floor(Number(searchParams.get('page') ?? '1') || 1));

  const patchParams = useCallback(
    (patch: Record<string, string | undefined>) => {
      const next = new URLSearchParams(searchParams);
      Object.entries(patch).forEach(([key, value]) => {
        if (value === undefined || value === '') next.delete(key);
        else next.set(key, value);
      });
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  /* 权限被回收时把 URL 里的 scope=all 清掉：留着一个点不动的筛选项，
     用户会以为筛选坏了。 */
  useEffect(() => {
    if (requestedScope === 'all' && !canReadAll) patchParams({ scope: undefined });
  }, [requestedScope, canReadAll, patchParams]);

  /* 改筛选条件就回到第 1 页：否则会出现「第 3 页但没有结果」。 */
  const patchFilter = useCallback(
    (patch: Record<string, string | undefined>) => {
      patchParams({ ...patch, page: undefined });
    },
    [patchParams],
  );

  /* 区间按 UTC 算，和后端计数图表的桶边界一致（图里的今天 = 列表里的今天）。
     自定义区间的两端都由用户指定：缺的那端按**后端同一套默认**补齐
     （今天 / 今天往前 30 天），页头显示的才是真正取的那一段。 */
  const bounds = useMemo(
    () =>
      range === 'custom'
        ? resolveCustomBounds(customStart, customEnd, utcToday())
        : rangeBounds(range),
    [range, customStart, customEnd],
  );

  /* 用户填的原值跨度（不截断、不交换）：判断「是不是超了上限」要用它 ——
     bounds 已经被截过，拿它比永远 <= 上限；写反时取绝对值。 */
  const customSpan = useMemo(() => {
    if (range !== 'custom' || !customStart || !customEnd) return 0;
    return Math.abs(rangeDays({ start: customStart, end: customEnd }));
  }, [range, customStart, customEnd]);

  /* 花费的归日是上海日历（后端 `shanghai_today`），取数区间也得用同一张日历：
     UTC 0–8 点之间「今天」会差一天，当天花费整段掉出「近 7 天」。
     自定义区间两端已指定，只有「缺的那端=今天」才要跟着换日历。 */
  const costBounds = useMemo(
    () =>
      range === 'custom'
        ? resolveCustomBounds(customStart, customEnd, shanghaiToday())
        : shanghaiRangeBounds(range),
    [range, customStart, customEnd],
  );

  const overviewParams = useMemo(
    () => ({ start: bounds.start, end: bounds.end, granularity, scope }),
    [bounds.start, bounds.end, granularity, scope],
  );
  const recordsParams = useMemo(
    () => ({ start: bounds.start, end: bounds.end, scope, page, pageSize: PAGE_SIZE }),
    [bounds.start, bounds.end, scope, page],
  );
  /* 花费与总览的差别只有日历：同一屏上的「趋势」和「合计」仍是同一段时间，
     粒度与范围也一致，只是首尾日期按上海算。 */
  const costParams = useMemo(
    () => ({ start: costBounds.start, end: costBounds.end, granularity, scope }),
    [costBounds.start, costBounds.end, granularity, scope],
  );

  /* 封装页签只按 UTC 区间 + 作者范围请求，不传粒度（没有趋势图）。 */
  const templatesParams = useMemo(
    () => ({ start: bounds.start, end: bounds.end, scope }),
    [bounds.start, bounds.end, scope],
  );

  const overview = useUsageOverview(overviewParams, tab === 'overview');
  const cost = useUsageCost(costParams, tab === 'cost');
  const templates = useUsageTemplates(templatesParams, tab === 'templates');
  const records = useUsageRecords(recordsParams, tab === 'records');

  /* 换区间时旧数据留在屏上（`keepPreviousData`），页面不再塌成骨架 ——
     但也正因如此，要有一句「在更新」：否则用户盯着没变的数字，
     会以为日期筛选没生效。首次加载不算，那次本来就是骨架屏。 */
  const refreshing =
    (tab === 'overview' && overview.isFetching && !overview.isLoading) ||
    (tab === 'cost' && cost.isFetching && !cost.isLoading) ||
    (tab === 'templates' && templates.isFetching && !templates.isLoading) ||
    (tab === 'records' && records.isFetching && !records.isLoading);

  const tabItems: TabItem<TabKey>[] = [
    { value: 'overview', label: '概览' },
    { value: 'templates', label: '封装' },
    { value: 'cost', label: '花费' },
    { value: 'records', label: '明细' },
  ];

  const rangeLabel = RANGE_OPTIONS.find((option) => option.value === range)?.label ?? '近 30 天';
  const scopeLabel =
    tab === 'templates'
      ? scope === 'all'
        ? '全部作者'
        : '我的封装'
      : scope === 'all'
        ? '全部成员'
        : '我的';
  /* 表头的日期跟着页签走：概览与明细的桶按 UTC 归日，花费按上海日历归日。
     花费页签继续写「UTC」就是把上海日说成 UTC 日 —— 上海 0–8 点差一天，
     用户照表头核对区间会核对错。 */
  const headerBounds = tab === 'cost' ? costBounds : bounds;
  const headerZone = tab === 'cost' ? '（上海日）' : ' UTC';
  const totalPages = records.data ? Math.max(1, Math.ceil(records.data.total / PAGE_SIZE)) : 0;

  return (
    <>
      <PageHeader
        title="用量看板"
        meta={
          <span className="flex flex-wrap items-center gap-x-2">
            <span>{rangeLabel}</span>
            <span>·</span>
            <span>{scopeLabel}</span>
            <span>·</span>
            <span className="font-mono tabular-nums">
              {headerBounds.start} → {headerBounds.end}{headerZone}
            </span>
          </span>
        }
        actions={
          <Tabs
            items={tabItems}
            value={tab}
            onChange={(value) => patchFilter({ tab: value === 'overview' ? undefined : value })}
          />
        }
      />

      {/* 筛选条：三组互斥选项，各管一件事。粒度只影响趋势图（概览与花费各有一张），
          明细没有趋势，所以明细页签下不显示。 */}
      <div className="mt-3.5 flex flex-wrap items-center gap-x-5 gap-y-2.5">
        <Segmented
          className="max-sm:w-full"
          options={RANGE_OPTIONS}
          value={range}
          onChange={(value) => {
            if (value === 'custom') {
              /* 选中「自定义」：把当前区间的实际起止填进去，
                 两个日期框不会是空的（空框得用户自己猜该填哪天）。 */
              patchFilter({ range: 'custom', start: bounds.start, end: bounds.end });
              return;
            }
            /* 换回预设：自定义的起止一并清掉 —— URL 里留着旧日期
               会盖住预设区间，页头显示的那段与实际取的那段就对不上了。 */
            patchFilter({
              range: value === '30d' ? undefined : value,
              start: undefined,
              end: undefined,
            });
          }}
          aria-label="时间区间"
        />
        {range === 'custom' && (
          /* 起始与结束两个日期框：靠顺序和中间的「→」说明谁在前，
             不再摆一行「起始日期 / 结束日期」的标签 —— 那是把框里已有的
             日期又说一遍。 */
          <div className="flex items-center gap-1.5">
            <TextInput
              type="date"
              aria-label="起始日期"
              value={customStart ?? ''}
              onChange={(event) =>
                patchFilter({
                  range: 'custom',
                  start: event.target.value || undefined,
                  end: customEnd ?? undefined,
                })
              }
              /* h-[30px]：与 Segmented 的轨道同高（Segmented 是 py-1 + text-xs = 30）。
                 日期框默认 h-8 = 32，多出的 2px 会把筛选条撑高 2px ——
                 选中「自定义」时下面整片内容跟着挪一下。 */
              className="h-[30px] w-[136px]"
            />
            <span className="text-meta text-ink-mute" aria-hidden>
              →
            </span>
            <TextInput
              type="date"
              aria-label="结束日期"
              value={customEnd ?? ''}
              onChange={(event) =>
                patchFilter({
                  range: 'custom',
                  start: customStart ?? undefined,
                  end: event.target.value || undefined,
                })
              }
              className="h-[30px] w-[136px]"
            />
          </div>
        )}
        {(tab === 'overview' || tab === 'cost') && (
          <Segmented
            className="max-sm:w-full"
            options={GRANULARITY_OPTIONS}
            value={granularity}
            onChange={(value) => patchFilter({ granularity: value === 'day' ? undefined : value })}
            aria-label="趋势粒度"
          />
        )}
        <Segmented
          /* 三组控件从左到右排开，不用 auto margin 把它推到右侧：
             auto margin 在可换行的 flex 行里，「贴右」和「换行」是两件事 ——
             窗口宽度一变，它就会跳到下一行去。 */
          className="max-sm:w-full"
          options={tab === 'templates' ? TEMPLATE_SCOPE_OPTIONS : SCOPE_OPTIONS}
          value={scope}
          onChange={(value) => patchFilter({ scope: value === 'mine' ? undefined : value })}
          disabledValues={canReadAll ? undefined : ['all']}
          hints={{
            all: canReadAll
              ? tab === 'templates'
                ? '包含所有作者的封装'
                : '包含所有成员的用量'
              : '需要「查看全部用量」权限',
            mine: tab === 'templates' ? '只看自己封装的模板' : '只看自己的用量',
          }}
          aria-label={tab === 'templates' ? '作者范围' : '数据范围'}
        />
      </div>

      {/* 状态行：**高度固定**，提示内容变不变都不影响它占的位置。
          提示原先混在上面的控件行里 —— 控件行是可换行的 flex，一句提示出现或
          消失都可能让整行换行，筛选条一换行，下面整片内容跟着上下挪一下。
          改一次日期就抖一次的另一半真凶就在这里。
          「更新中…」也放这儿：旧数据留在屏上（`keepPreviousData`）时，
          数字没变是正常的，得有一句说明数据正在刷新。 */}
      <div
        data-testid="usage-filter-status"
        className="mt-1.5 flex h-4 items-center gap-3 overflow-hidden text-micro"
      >
        {refreshing && <span className="shrink-0 text-ink-mute">更新中…</span>}
        {range === 'custom' && (!customStart || !customEnd) && (
          /* 窄屏放不下整句就截断，但完整文案留在 title 里 —— 截掉一半的提示
             等于没提示（「未填的一端按默认取」被截成「未填的一端按默…」）。
             两条区间提示互斥：缺一端时 customSpan 是 0，说不了超长。 */
          <span
            className="min-w-0 truncate text-ink-mute"
            title="未填的一端按默认取（今天 / 今天往前 30 天）"
          >
            未填的一端按默认取（今天 / 今天往前 30 天）
          </span>
        )}
        {range === 'custom' && customSpan > MAX_RANGE_DAYS && (
          /* 已经在前端截过了（页头显示的就是截完的那段），所以这里说的是
             「已经这么算了」，不是「将会被截」。 */
          <span
            className="min-w-0 truncate text-danger"
            title={`区间超过 ${MAX_RANGE_DAYS} 天，已按最近 ${MAX_RANGE_DAYS} 天统计`}
          >
            区间超过 {MAX_RANGE_DAYS} 天，已按最近 {MAX_RANGE_DAYS} 天统计
          </span>
        )}
      </div>

      {tab === 'overview' ? (
        <div className="mt-3.5">
          {overview.isLoading ? (
            /* 骨架按真实布局摆：先一大一小两张卡，再一块趋势区。形状对上了，
               数据一填进来页面不会「跳」一下。 */
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <div className="h-[148px] animate-pulse rounded-card bg-panel-soft sm:col-span-2" />
                <div className="h-[148px] animate-pulse rounded-card bg-panel-soft" />
              </div>
              <div className="h-[236px] animate-pulse rounded-card bg-panel-soft" />
            </div>
          ) : overview.isError ? (
            <ErrorState
              error={overview.error}
              title="用量加载失败"
              onRetry={() => void overview.refetch()}
              retrying={overview.isFetching}
            />
          ) : overview.data ? (
            <>
              {/* 没有接上的数据来源要**说清楚**：这时候页面全是 0，
                  用户会以为是「这个月没生成过」，而不是「看板没接数据源」。 */}
              {overview.data.sources.length === 0 && (
                <Notice tone="warning" className="mb-3">
                  暂无可用的数据来源，看板显示为中性值。请确认用量来源是否已注册。
                </Notice>
              )}
              {/* 后端把超长的区间截了：说清楚，否则图上那段空白
                  会被读成「那段时间真的一单都没有」。 */}
              {overview.data.summary.clamped && (
                <Notice tone="warning" className="mb-3">
                  区间超过 {MAX_RANGE_DAYS} 天，已按最近 {MAX_RANGE_DAYS} 天统计。
                </Notice>
              )}
              <OverviewSection data={overview.data} granularity={granularity} />
            </>
          ) : null}
        </div>
      ) : tab === 'templates' ? (
        <div className="mt-3.5">
          {templates.data?.clamped && (
            <Notice tone="warning" className="mb-3">
              区间超过 {MAX_RANGE_DAYS} 天，已按最近 {MAX_RANGE_DAYS} 天统计。
            </Notice>
          )}
          <TemplateAuthorsSection
            data={templates.data}
            isPending={templates.isLoading}
            error={templates.error}
            onRetry={() => void templates.refetch()}
            retrying={templates.isFetching}
          />
        </div>
      ) : tab === 'cost' ? (
        <div className="mt-3.5">
          <CostSection
            data={cost.data}
            isPending={cost.isPending}
            error={cost.error}
            onRetry={() => void cost.refetch()}
            retrying={cost.isFetching}
            granularity={granularity}
          />
        </div>
      ) : (
        <div className="mt-3.5">
          <RecordsSection
            records={records.data?.items ?? []}
            total={records.data?.total ?? 0}
            page={page}
            totalPages={totalPages}
            isLoading={records.isLoading}
            isFetching={records.isFetching}
            error={records.error}
            onRetry={() => void records.refetch()}
            onPageChange={(next) => patchParams({ page: next === 1 ? undefined : String(next) })}
          />
        </div>
      )}
    </>
  );
}
