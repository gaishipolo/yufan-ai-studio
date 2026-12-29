import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ExternalLink, RefreshCw, Table2 } from 'lucide-react';
import {
  Button,
  EmptyState,
  ErrorState,
  MultiSelect,
  Notice,
  PageHeader,
  Pager,
  Panel,
  PanelHeader,
  SearchInput,
  Select,
  Skeleton,
} from '@/shared/ui';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import {
  useYytAnalyticsDetail,
  useYytAnalyticsFacets,
  useYytAnalyticsPivot,
  useYytSyncStatus,
} from '@app/entities/yyt/api/yyt.queries';
import { formatYytNumber } from '@app/entities/yyt/model/format';
import type {
  YytAnalyticsDetailRow,
  YytAnalyticsPivotRow,
  YytMetricValues,
} from '@app/entities/yyt/model/types';

const DATE_INPUT_CLASS =
  'h-8 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft transition-colors duration-150 hover:border-gold-line hover:text-ink focus:border-gold focus:outline-none focus:ring-2 focus:ring-primary/70';

type MetricKind = 'money' | 'count' | 'percent' | 'ratio';
type DrillTarget = {
  rowDim: string;
  rowKey: string;
  rowLabel: string;
  colDim: string;
  colKey: string;
  colLabel: string;
  sortMetric: string;
};

const DIM_OPTIONS = [
  { value: 'date', label: '日期' },
  { value: 'team', label: '团队' },
  { value: 'group', label: '小组' },
  { value: 'author', label: '成员' },
  { value: 'cate1', label: '一级分类' },
  { value: 'cate2', label: '二级分类' },
  { value: 'cate3', label: '三级分类' },
  { value: 'status', label: '投放状态' },
  { value: 'video', label: '成片' },
];

const DIM_LABEL: Record<string, string> = Object.fromEntries(
  DIM_OPTIONS.map((item) => [item.value, item.label]),
);

const METRIC_META: { key: string; label: string; kind: MetricKind }[] = [
  { key: 'stat_cost', label: '消耗', kind: 'money' },
  { key: 'pay_order_count', label: '成交订单数', kind: 'count' },
  { key: 'pay_order_amount', label: '成交金额', kind: 'money' },
  { key: 'roi', label: 'ROI', kind: 'ratio' },
  { key: 'show_cnt', label: '展示', kind: 'count' },
  { key: 'click_cnt', label: '点击', kind: 'count' },
  { key: 'ctr', label: '点击率', kind: 'percent' },
  { key: 'convert_cnt', label: '转化数', kind: 'count' },
  { key: 'cvr', label: '转化率', kind: 'percent' },
  { key: 'convert_cost', label: '转化成本', kind: 'money' },
  { key: 'total_play', label: '播放量', kind: 'count' },
  { key: 'play_over', label: '完播数', kind: 'count' },
  { key: 'play_over_rate', label: '完播率', kind: 'percent' },
  { key: 'dy_like', label: '点赞', kind: 'count' },
  { key: 'dy_comment', label: '评论', kind: 'count' },
  { key: 'video_follow_count_for_roi2', label: '新增关注', kind: 'count' },
];

const METRIC_OPTIONS = METRIC_META.map((item) => ({ value: item.key, label: item.label }));
const METRIC_KIND: Record<string, MetricKind> = Object.fromEntries(
  METRIC_META.map((item) => [item.key, item.kind]),
);

const DETAIL_GROUPS: {
  title: string;
  keys: [string, string, MetricKind][];
}[] = [
  {
    title: '投放与成交',
    keys: [
      ['stat_cost', '消耗', 'money'],
      ['pay_order_count', '成交订单数', 'count'],
      ['pay_order_amount', '成交金额', 'money'],
      ['roi', 'ROI', 'ratio'],
      ['show_cnt', '展示', 'count'],
      ['click_cnt', '点击', 'count'],
      ['ctr', '点击率', 'percent'],
      ['convert_cnt', '转化数', 'count'],
      ['cvr', '转化率', 'percent'],
      ['convert_cost', '转化成本', 'money'],
      ['pay_order_coupon_amount', '优惠券金额', 'money'],
      ['create_order_count', '创建订单数', 'count'],
    ],
  },
  {
    title: '结算与退款',
    keys: [
      ['real_pay_order_amount_for_roi2', '实际成交金额', 'money'],
      ['total_pay_order_gmv_for_roi2', 'ROI2 成交 GMV', 'money'],
      ['total_order_settle_amount_for_roi2_1h', '1h 结算金额', 'money'],
      ['total_order_settle_count_for_roi2_1h', '1h 结算订单', 'count'],
      ['total_order_settle_count_for_roi2_14d', '14d 结算订单', 'count'],
      ['total_order_settle_count_for_roi2_14d_rate', '14d 结算率', 'percent'],
      ['total_order_settle_amount_for_roi2_14d', '14d 结算金额', 'money'],
      ['total_order_settle_amount_roi', '结算 ROI', 'ratio'],
      ['total_refund_order_gmv_for_roi2_1h_all', '1h 退款金额', 'money'],
      ['total_refund_order_gmv_for_roi2_1h_rate', '1h 退款率', 'percent'],
      ['total_refund_order_count_for_roi2_1h', '1h 退款订单', 'count'],
      ['total_ecpm_for_roi2', '千次展现成本', 'money'],
    ],
  },
  {
    title: '播放与互动',
    keys: [
      ['total_play', '播放量', 'count'],
      ['play_over', '完播数', 'count'],
      ['play_over_rate', '完播率', 'percent'],
      ['play_duration_2s_rate', '2s 播放率', 'percent'],
      ['play_duration_3s_rate', '3s 播放率', 'percent'],
      ['play_duration_5s_rate', '5s 播放率', 'percent'],
      ['play_duration_10s_rate', '10s 播放率', 'percent'],
      ['dy_like', '点赞', 'count'],
      ['dy_comment', '评论', 'count'],
      ['video_follow_count_for_roi2', '新增关注', 'count'],
    ],
  },
  {
    title: '全域协助',
    keys: [
      ['add_delivery_show_cnt_for_roi2_assist', '协助展示', 'count'],
      ['add_delivery_click_cnt_for_roi2_assist', '协助点击', 'count'],
      ['add_delivery_total_pay_order_count_for_roi2_assist', '协助成交订单', 'count'],
      ['add_delivery_total_pay_order_gmv_for_roi2_assist', '协助成交 GMV', 'money'],
      ['add_delivery_total_ecom_platform_subsidy_amount_for_roi2_assist', '平台补贴', 'money'],
    ],
  },
];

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

function formatMetric(value: number | null | undefined, kind: MetricKind | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  if (kind === 'percent') return formatYytNumber(value) + '%';
  return formatYytNumber(value);
}

function metricValue(metrics: YytMetricValues | undefined, key: string): number | null {
  if (!metrics) return null;
  const value = metrics[key];
  return value === undefined ? null : value;
}

function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso.slice(0, 16).replace('T', ' ');
  return isoDate(date) + ' ' + String(date.getHours()).padStart(2, '0') + ':' + String(date.getMinutes()).padStart(2, '0');
}

const TRIGGER_LABEL: Record<string, string> = { schedule: '定时', manual: '手动', backfill: '回补' };
const STATUS_LABEL: Record<string, string> = { succeeded: '成功', failed: '失败', running: '运行中' };

function DetailDrawerBody({ metrics }: { metrics: YytMetricValues }) {
  return (
    <div className="grid gap-3 md:grid-cols-3">
      {DETAIL_GROUPS.map((group) => (
        <div key={group.title} className="flex flex-col gap-1.5">
          <p className="text-meta text-ink-mute">{group.title}</p>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1">
            {group.keys.map(([key, label, kind]) => (
              <div key={key} className="flex flex-col">
                <dt className="text-micro text-ink-mute">{label}</dt>
                <dd className="font-mono text-xs tabular-nums text-ink">
                  {formatMetric(metricValue(metrics, key), kind)}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </div>
  );
}

export default function AnalyticsPage() {
  const initial = useMemo(defaultRange, []);
  const [startDate, setStartDate] = useState(initial.start);
  const [endDate, setEndDate] = useState(initial.end);
  const [rowDim, setRowDim] = useState('date');
  const [colDim, setColDim] = useState('');
  const [metrics, setMetrics] = useState<string[]>([
    'stat_cost',
    'pay_order_count',
    'pay_order_amount',
    'roi',
  ]);
  const [matrixMetric, setMatrixMetric] = useState('');
  const [teamId, setTeamId] = useState('');
  const [groupId, setGroupId] = useState('');
  const [authorId, setAuthorId] = useState('');
  const [cate1, setCate1] = useState('');
  const [status, setStatus] = useState('');
  const [tagId, setTagId] = useState('');
  const [keyword, setKeyword] = useState('');
  const q = useDebouncedValue(keyword, 300);
  const [page, setPage] = useState(1);
  const [drillStack, setDrillStack] = useState<DrillTarget[]>([]);
  const drill = drillStack.length > 0 ? drillStack[drillStack.length - 1] : null;
  const [expanded, setExpanded] = useState('');

  const facetsQ = useYytAnalyticsFacets();
  const syncQ = useYytSyncStatus();
  const facets = facetsQ.data;

  const dateError = startDate && endDate && endDate < startDate ? '结束日期不能早于开始日期' : '';
  const orderedMetrics = useMemo(
    () => (metrics.length > 0 ? metrics : ['stat_cost']),
    [metrics],
  );
  const primaryMetric = useMemo(
    () =>
      matrixMetric && orderedMetrics.includes(matrixMetric) ? matrixMetric : orderedMetrics[0],
    [matrixMetric, orderedMetrics],
  );

  const filterParams = useMemo(
    () => ({
      teamId: teamId || undefined,
      groupId: groupId || undefined,
      authorId: authorId || undefined,
      cate1: cate1 || undefined,
      status: status || undefined,
      tagId: tagId || undefined,
      q: q || undefined,
    }),
    [teamId, groupId, authorId, cate1, status, tagId, q],
  );

  useEffect(() => {
    setPage(1);
  }, [startDate, endDate, teamId, groupId, authorId, cate1, status, tagId, q, rowDim, colDim]);

  useEffect(() => {
    setDrillStack([]);
    setExpanded('');
  }, [startDate, endDate, teamId, groupId, authorId, cate1, status, tagId, q, rowDim, colDim]);

  const pivotParams = useMemo(
    () => ({
      startDate,
      endDate,
      rowDim,
      colDim: colDim || undefined,
      metrics: orderedMetrics.join(','),
      sortMetric: primaryMetric,
      sortOrder: 'desc' as const,
      ...filterParams,
    }),
    [startDate, endDate, rowDim, colDim, orderedMetrics, primaryMetric, filterParams],
  );
  const pivotQ = useYytAnalyticsPivot(pivotParams, !!startDate && !!endDate && !dateError);
  const pivot = pivotQ.data;

  const detailParams = drill
    ? {
        startDate,
        endDate,
        ...filterParams,
        rowDim: drill.rowDim || undefined,
        rowValue: drill.rowDim ? drill.rowKey : undefined,
        colDim: drill.colDim || undefined,
        colValue: drill.colDim ? drill.colKey : undefined,
        page,
        pageSize: 10,
        sortMetric: drill.sortMetric || 'stat_cost',
        sortOrder: 'desc' as const,
      }
    : null;
  const detailQ = useYytAnalyticsDetail(
    detailParams ?? { startDate, endDate },
    !!drill && !!startDate && !!endDate && !dateError,
  );

  const refresh = () => {
    void pivotQ.refetch();
    void syncQ.refetch();
    void facetsQ.refetch();
    if (drill) void detailQ.refetch();
  };

  const changeRowDim = (next: string) => {
    setRowDim(next);
    if (colDim === next) setColDim('');
  };
  const changeColDim = (next: string) => {
    setColDim(next);
    if (next && next === rowDim) setRowDim('');
  };

  const pushDrill = (target: DrillTarget) => {
    setDrillStack((prev) => [...prev, target]);
    setPage(1);
    setExpanded('');
  };
  /** 返回上一级：弹出一层下钻条件；栈空即回到透视表。 */
  const drillBack = () => {
    setDrillStack((prev) => prev.slice(0, -1));
    setPage(1);
    setExpanded('');
  };

  const openCell = (row: YytAnalyticsPivotRow, colKey: string, colLabel: string) => {
    pushDrill({
      rowDim: rowDim,
      rowKey: row.key,
      rowLabel: row.label,
      colDim: colKey === '' ? '' : colDim,
      colKey,
      colLabel: colKey === '' ? '' : colLabel,
      sortMetric: primaryMetric,
    });
  };
  const openRowTotal = (row: YytAnalyticsPivotRow, sortMetric = primaryMetric) => {
    pushDrill({
      rowDim,
      rowKey: row.key,
      rowLabel: row.label,
      colDim: '',
      colKey: '',
      colLabel: '',
      sortMetric,
    });
  };
  const openColumnTotal = (colKey: string, colLabel: string) => {
    pushDrill({
      rowDim: '',
      rowKey: '',
      rowLabel: '',
      colDim,
      colKey,
      colLabel,
      sortMetric: primaryMetric,
    });
  };

  const teamOptions = [{ value: '', label: '全部团队' }].concat(
    (facets?.teams ?? []).map((item) => ({ value: item.key, label: item.label })),
  );
  const groupOptions = [{ value: '', label: '全部小组' }].concat(
    (facets?.groups ?? []).map((item) => ({ value: item.key, label: item.label })),
  );
  const authorOptions = [{ value: '', label: '全部成员' }].concat(
    (facets?.authors ?? []).map((item) => ({ value: item.key, label: item.label })),
  );
  const cateOptions = [{ value: '', label: '全部分类' }].concat(
    (facets?.cate1 ?? []).map((item) => ({ value: item, label: item })),
  );
  const statusOptions = [{ value: '', label: '全部状态' }].concat(
    (facets?.statuses ?? []).map((item) => ({ value: item, label: item })),
  );
  const tagOptions = [{ value: '', label: '全部标签' }].concat(
    (facets?.tags ?? []).map((tag) => ({ value: tag.id, label: tag.name })),
  );
  const colDimOptions = [{ value: '', label: '不设列' }].concat(
    DIM_OPTIONS.filter((item) => item.value !== rowDim),
  );
  const matrixMetricOptions = orderedMetrics.map((key) => ({
    value: key,
    label: METRIC_META.find((item) => item.key === key)?.label ?? key,
  }));

  const sync = syncQ.data;
  const lastRun = sync?.lastRun ?? null;
  const syncText = sync
    ? '数据 ' +
      (sync.dataStartDate ?? '—') +
      ' ~ ' +
      (sync.dataEndDate ?? '—') +
      (lastRun
        ? ' · 最近同步 ' +
          formatTime(lastRun.finishedAt ?? lastRun.startedAt) +
          '（' +
          (TRIGGER_LABEL[lastRun.trigger] ?? lastRun.trigger) +
          '·' +
          (STATUS_LABEL[lastRun.status] ?? lastRun.status) +
          '）'
        : ' · 尚无同步记录')
    : '';

  const drillTitle = drill
    ? [
        drill.rowDim && drill.rowLabel ? DIM_LABEL[drill.rowDim] + '：' + drill.rowLabel : '',
        drill.colDim && drill.colLabel ? DIM_LABEL[drill.colDim] + '：' + drill.colLabel : '',
      ]
        .filter(Boolean)
        .join(' · ')
    : '';

  const detail = detailQ.data;

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="透视分析"
        meta={<span>柚柚兔 · 成片×日</span>}
        actions={
          <Button
            variant="secondary"
            icon={<RefreshCw size={14} />}
            onClick={refresh}
            loading={pivotQ.isFetching}
            disabled={!startDate || !endDate || !!dateError}
          >
            刷新
          </Button>
        }
      />

      <Panel className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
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
          <Select
            aria-label="行维度"
            value={rowDim}
            options={[{ value: '', label: '不设行' }, ...DIM_OPTIONS]}
            onChange={(event) => changeRowDim(event.target.value)}
          />
          <Select
            aria-label="列维度"
            value={colDim}
            options={colDimOptions}
            onChange={(event) => changeColDim(event.target.value)}
          />
          <MultiSelect
            ariaLabel="指标"
            options={METRIC_OPTIONS}
            value={metrics}
            onChange={setMetrics}
            placeholder="选择指标"
            searchable
            searchPlaceholder="搜索指标…"
          />
          {colDim ? (
            <Select
              aria-label="透视数值指标"
              value={primaryMetric}
              options={matrixMetricOptions}
              onChange={(event) => setMatrixMetric(event.target.value)}
            />
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="团队筛选"
            value={teamId}
            options={teamOptions}
            onChange={(event) => setTeamId(event.target.value)}
          />
          <Select
            aria-label="小组筛选"
            value={groupId}
            options={groupOptions}
            onChange={(event) => setGroupId(event.target.value)}
          />
          <Select
            aria-label="成员筛选"
            value={authorId}
            options={authorOptions}
            onChange={(event) => setAuthorId(event.target.value)}
          />
          <Select
            aria-label="分类筛选"
            value={cate1}
            options={cateOptions}
            onChange={(event) => setCate1(event.target.value)}
          />
          <Select
            aria-label="状态筛选"
            value={status}
            options={statusOptions}
            onChange={(event) => setStatus(event.target.value)}
          />
          <Select
            aria-label="标签筛选"
            value={tagId}
            options={tagOptions}
            onChange={(event) => setTagId(event.target.value)}
          />
          <SearchInput
            aria-label="搜索成片名称"
            placeholder="搜索成片名称…"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
            wrapperClassName="w-[200px]"
          />
        </div>
        {dateError ? <Notice tone="error">{dateError}</Notice> : null}
        {syncText ? (
          <p className="font-mono text-micro tabular-nums text-ink-mute">{syncText}</p>
        ) : null}
        {sync && lastRun?.status === 'failed' && lastRun.error ? (
          <Notice tone="warning" title={'最近同步失败：' + lastRun.statDate}>
            {lastRun.error}
          </Notice>
        ) : null}
        {facetsQ.isError ? (
          <Notice tone="warning">筛选项加载失败，仍可查看全部数据的透视结果。</Notice>
        ) : null}
      </Panel>

      {drill ? null : pivotQ.isError ? (
        <Panel>
          <ErrorState
            title="透视数据加载失败"
            error={pivotQ.error}
            onRetry={() => void pivotQ.refetch()}
          />
        </Panel>
      ) : pivotQ.isPending || !pivot ? (
        <Panel>
          <Skeleton className="h-40 w-full rounded-card" />
        </Panel>
      ) : !pivot.hasData || pivot.rows.length === 0 ? (
        <Panel>
          <EmptyState
            icon={<Table2 size={28} />}
            title="暂无日明细数据"
            description="每日 07:30 自动采集并回补近 30 天；同步完成后刷新查看。"
          />
        </Panel>
      ) : (
        <Panel className="flex flex-col gap-3">
          <PanelHeader
            title="交叉透视"
            meta={(pivotQ.isFetching ? '更新中… · ' : '') + startDate + ' ~ ' + endDate}
          />
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-line text-left text-ink-mute">
                  <th className="py-2 pr-3 font-normal">
                    {colDim
                      ? (DIM_LABEL[pivot.rowDim] || '行') +
                        ' \\ ' +
                        (DIM_LABEL[pivot.colDim] || '列')
                      : DIM_LABEL[pivot.rowDim] || '维度'}
                  </th>
                  {colDim ? (
                    <>
                      {pivot.columns.map((col) => (
                        <th key={col.key} className="py-2 pr-3 text-right font-normal">
                          {col.label}
                        </th>
                      ))}
                      <th className="py-2 pr-3 text-right font-normal">合计</th>
                    </>
                  ) : (
                    pivot.metrics.map((key) => (
                      <th key={key} className="py-2 pr-3 text-right font-normal">
                        {METRIC_META.find((item) => item.key === key)?.label ?? key}
                      </th>
                    ))
                  )}
                </tr>
              </thead>
              <tbody>
                {pivot.rows.map((row) => (
                  <tr key={row.key || '(empty)'} className="border-b border-line/60">
                    <td className="max-w-[260px] truncate py-2 pr-3 text-ink" title={row.label}>
                      <button
                        type="button"
                        onClick={() => openRowTotal(row)}
                        className="max-w-full truncate text-left underline-offset-2 hover:underline"
                      >
                        {row.label}
                      </button>
                    </td>
                    {colDim ? (
                      <>
                        {pivot.columns.map((col) => {
                          const cell = row.cells.find((item) => item.columnKey === col.key);
                          return (
                            <td key={col.key} className="py-2 pr-3 text-right font-mono tabular-nums">
                              {cell ? (
                                <button
                                  type="button"
                                  onClick={() => openCell(row, col.key, col.label)}
                                  className="text-ink underline-offset-2 hover:underline"
                                >
                                  {formatMetric(
                                    metricValue(cell.metrics, primaryMetric),
                                    METRIC_KIND[primaryMetric],
                                  )}
                                </button>
                              ) : (
                                <span className="text-ink-mute">—</span>
                              )}
                            </td>
                          );
                        })}
                        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                          <button
                            type="button"
                            onClick={() => openRowTotal(row)}
                            className="underline-offset-2 hover:underline"
                          >
                            {formatMetric(
                              metricValue(row.metrics, primaryMetric),
                              METRIC_KIND[primaryMetric],
                            )}
                          </button>
                        </td>
                      </>
                    ) : (
                      pivot.metrics.map((key) => (
                        <td
                          key={key}
                          className="py-2 pr-3 text-right font-mono tabular-nums text-ink"
                        >
                          <button
                            type="button"
                            onClick={() => openRowTotal(row, key)}
                            className="underline-offset-2 hover:underline"
                          >
                            {formatMetric(metricValue(row.metrics, key), METRIC_KIND[key])}
                          </button>
                        </td>
                      ))
                    )}
                  </tr>
                ))}
                {colDim ? (
                  <tr className="text-ink">
                    <td className="py-2 pr-3 font-medium">合计</td>
                    {pivot.columns.map((col) => {
                      const total = pivot.columnTotals.find((item) => item.columnKey === col.key);
                      return (
                        <td key={col.key} className="py-2 pr-3 text-right font-mono tabular-nums">
                          {total ? (
                            <button
                              type="button"
                              onClick={() => openColumnTotal(col.key, col.label)}
                              className="underline-offset-2 hover:underline"
                            >
                              {formatMetric(
                                metricValue(total.metrics, primaryMetric),
                                METRIC_KIND[primaryMetric],
                              )}
                            </button>
                          ) : (
                            <span className="text-ink-mute">—</span>
                          )}
                        </td>
                      );
                    })}
                    <td className="py-2 pr-3 text-right font-mono tabular-nums">
                      {formatMetric(
                        metricValue(pivot.grandTotal, primaryMetric),
                        METRIC_KIND[primaryMetric],
                      )}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {drill ? (
        <Panel className="flex flex-col gap-3">
          <PanelHeader
            title={'明细' + (drillTitle ? ' · ' + drillTitle : '')}
            meta={
              detail
                ? (detailQ.isFetching ? '更新中… · ' : '') + '共 ' + detail.total + ' 条'
                : ''
            }
            actions={
              <Button
                variant="secondary"
                size="sm"
                icon={<ArrowLeft size={14} />}
                onClick={drillBack}
              >
                返回
              </Button>
            }
          />
          {detailQ.isError ? (
            <ErrorState
              title="明细加载失败"
              error={detailQ.error}
              onRetry={() => void detailQ.refetch()}
            />
          ) : detailQ.isPending || !detail ? (
            <Skeleton className="h-32 w-full rounded-card" />
          ) : detail.items.length === 0 ? (
            <p className="text-body text-ink-mute">当前筛选下没有明细。</p>
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-line text-left text-ink-mute">
                      <th className="py-2 pr-3 font-normal">日期</th>
                      <th className="py-2 pr-3 font-normal">成片</th>
                      <th className="py-2 pr-3 font-normal">团队 / 成员</th>
                      <th className="py-2 pr-3 text-right font-normal">消耗</th>
                      <th className="py-2 pr-3 text-right font-normal">成交订单数</th>
                      <th className="py-2 pr-3 text-right font-normal">成交金额</th>
                      <th className="py-2 pr-3 text-right font-normal">ROI</th>
                      <th className="py-2 pr-3 text-right font-normal">点击率</th>
                      <th className="py-2 pr-3 text-right font-normal">3s 播放率</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.items.map((item: YytAnalyticsDetailRow) => {
                      const key = item.statDate + '-' + item.videoId;
                      const open = expanded === key;
                      return (
                        <FragmentRow
                          key={key}
                          item={item}
                          open={open}
                          onToggle={() => setExpanded(open ? '' : key)}
                        />
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <Pager
                page={detail.page}
                totalPages={Math.max(1, Math.ceil(detail.total / detail.pageSize))}
                busy={detailQ.isFetching}
                onChange={(next) => {
                  setPage(next);
                  setExpanded('');
                }}
              />
            </>
          )}
        </Panel>
      ) : null}
    </div>
  );
}

function FragmentRow({
  item,
  open,
  onToggle,
}: {
  item: YytAnalyticsDetailRow;
  open: boolean;
  onToggle: () => void;
}) {
  const category = [item.cate1, item.cate2, item.cate3].filter(Boolean).join(' / ');
  const tagsText = item.tags.map((tag) => tag.name).filter(Boolean).join('、');
  return (
    <>
      <tr className="border-b border-line/60">
        <td className="py-2 pr-3 font-mono tabular-nums text-ink-soft">{item.statDate}</td>
        <td className="max-w-[280px] py-2 pr-3">
          <button
            type="button"
            onClick={onToggle}
            className="flex max-w-full items-center gap-1 text-left text-ink underline-offset-2 hover:underline"
            title={item.videoName}
          >
            <span className="truncate">{item.videoName}</span>
            <span className="shrink-0 text-micro text-ink-mute">{open ? '收起' : '详情'}</span>
          </button>
          {item.linkUrl ? (
            <a
              href={item.linkUrl}
              target="_blank"
              rel="noreferrer"
              className="mt-0.5 inline-flex items-center gap-1 text-micro text-ink-mute hover:text-ink"
            >
              <ExternalLink size={11} /> 柚柚兔详情
            </a>
          ) : null}
        </td>
        <td className="py-2 pr-3 text-ink-soft">
          {[item.teamName, item.authorName].filter(Boolean).join(' / ') || '—'}
        </td>
        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
          {formatMetric(metricValue(item.metrics, 'stat_cost'), 'money')}
        </td>
        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
          {formatMetric(metricValue(item.metrics, 'pay_order_count'), 'count')}
        </td>
        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
          {formatMetric(metricValue(item.metrics, 'pay_order_amount'), 'money')}
        </td>
        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
          {formatMetric(metricValue(item.metrics, 'roi'), 'ratio')}
        </td>
        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
          {formatMetric(metricValue(item.metrics, 'ctr'), 'percent')}
        </td>
        <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
          {formatMetric(metricValue(item.metrics, 'play_duration_3s_rate'), 'percent')}
        </td>
      </tr>
      {open ? (
        <tr className="border-b border-line/60 bg-panel/60">
          <td colSpan={9} className="px-1 py-3">
            <p className="mb-2 text-meta text-ink-soft">
              {[
                category || '未分类',
                tagsText || '无标签',
                item.launchStatusText || '未知状态',
              ].join(' · ')}
            </p>
            <DetailDrawerBody metrics={item.metrics} />
          </td>
        </tr>
      ) : null}
    </>
  );
}
