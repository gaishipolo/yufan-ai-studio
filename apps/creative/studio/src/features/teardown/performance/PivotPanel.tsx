import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeftRight, RefreshCw, ScanSearch } from 'lucide-react';
import { Button, EmptyState, ErrorState, Panel, Select, Skeleton } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import type {
  TeardownPerformancePivotCellOut,
  TeardownPerformanceReuseOut,
  TeardownPerformanceStatsOut,
} from '@/shared/api/schema';
import {
  usePerformancePivot,
  usePerformancePivotCell,
  usePerformanceReuse,
  useScanSimilarity,
} from '@app/entities/teardown/api/teardown.queries';
import { cash, fmt, money, sec } from './performanceFormat';
import type { Basis, DrawerView } from './drawerTypes';

const ALL_DIMENSIONS = [
  '出镜主体',
  '拍摄场景',
  '展示动作',
  '卖点',
  '口播讲法',
  '景别',
  '运镜',
  '画面文字',
  '人物细分',
  '段落',
  '功能标签',
  '镜头位置',
  '表达形式',
  '相似片段',
  '复用区间',
];
const METRIC_OPTIONS = [
  { value: 'qualified', label: '达标消耗' },
  { value: 'hit', label: '单片达标率' },
  { value: 'count', label: '独立素材数' },
  { value: 'all', label: '整组 ROI' },
  { value: 'trim', label: '去头部 ROI' },
  { value: 'median', label: '单片消耗中位数' },
  { value: 'ratio', label: '达标头部占比' },
  { value: 'events', label: '命中镜头数' },
  { value: 'length', label: '命中镜长' },
  { value: 'ctr', label: '点击率' },
];
const PRESETS: { label: string; row: number; col: number }[] = [
  { label: '动作 × 主体', row: 2, col: 0 },
  { label: '卖点 × 动作', row: 3, col: 2 },
  { label: '讲法 × 画面', row: 4, col: 2 },
  { label: '动作 × 段落', row: 2, col: 9 },
  { label: '场景 × 主体', row: 1, col: 0 },
  { label: '复用 × 段落', row: 14, col: 9 },
];
const RANGE_OPTIONS = [
  { value: 'all', label: '全片' },
  { value: 'first', label: '首镜' },
  { value: 'head3', label: '前 3 秒' },
  { value: 'opening', label: '开头' },
  { value: 'middle', label: '中段' },
  { value: 'ending', label: '结尾' },
  { value: 'last', label: '末镜' },
  { value: 'custom', label: '自定秒数' },
];
const MATRIX_ROW_H = 68;
const MATRIX_HEADER_H = 44;
const MATRIX_OVERSCAN = 6;

interface PivotPanelProps {
  baseFilters: Record<string, unknown>;
  threshold: number;
  terms: string[][];
  canManage: boolean;
  basis: Basis;
  basisLabel: string;
  openDrawer: (view: DrawerView) => void;
}

function cellKey(r: string, c: string): string {
  return r + '\u0000' + c;
}

function cellScore(cell: TeardownPerformancePivotCellOut, metric: string): number {
  if (metric === 'events') return cell.events ?? 0;
  if (metric === 'length') return cell.length ?? 0;
  const raw = (cell.metrics as Record<string, unknown> | undefined)?.[metric];
  return typeof raw === 'number' ? raw : -1;
}

function showMetric(
  metric: string,
  stats: TeardownPerformanceStatsOut | undefined,
  events?: number,
  length?: number,
): string {
  if (metric === 'events') return String(events ?? 0) + ' 镜';
  if (metric === 'length') return sec(length);
  const s = stats ?? {};
  switch (metric) {
    case 'qualified':
      return money(s.qualified);
    case 'hit':
      return s.hit == null ? '—' : fmt(s.hit * 100, 1) + '%';
    case 'count':
      return String(s.count ?? 0);
    case 'all':
      return fmt(s.all, 3);
    case 'trim':
      return fmt(s.trim, 3);
    case 'median':
      return money(s.median);
    case 'ratio':
      return s.ratio == null ? '—' : fmt(s.ratio * 100, 1) + '%';
    case 'ctr':
      return s.ctr == null ? '—' : fmt(s.ctr * 100, 2) + '%';
    default:
      return '—';
  }
}

function sideFacts(stats: TeardownPerformanceStatsOut | undefined): [string, string][] {
  const s = stats ?? {};
  return [
    ['达标消耗', money(s.qualified)],
    ['单片达标率', s.hit == null ? '—' : fmt(s.hit * 100, 1) + '%'],
    ['整组 ROI', fmt(s.all, 3)],
    ['去头部 ROI', fmt(s.trim, 3)],
    ['单片消耗中位数', money(s.median)],
    ['最大单片占比', s.ratio == null ? '—' : fmt(s.ratio * 100, 1) + '%'],
  ];
}

function FieldSelect({
  label,
  ariaLabel,
  value,
  options,
  onChange,
}: {
  label: string;
  ariaLabel: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="inline-flex items-center gap-1.5 text-meta text-ink-mute">
      <span className="shrink-0">{label}</span>
      <Select
        aria-label={ariaLabel}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        options={options}
      />
    </label>
  );
}

export function PivotPanel({
  baseFilters,
  threshold,
  terms,
  canManage,
  basis,
  basisLabel,
  openDrawer,
}: PivotPanelProps) {
  const [tab, setTab] = useState<'matrix' | 'reuse'>('matrix');
  const [rowDim, setRowDim] = useState(2);
  const [colDim, setColDim] = useState(0);
  const [mode, setMode] = useState<'shot' | 'video'>('shot');
  const [metric, setMetric] = useState('qualified');
  const [minCount, setMinCount] = useState(1);
  const [reviewedOnly, setReviewedOnly] = useState(false);
  const [whereDim, setWhereDim] = useState(-1);
  const [whereTerm, setWhereTerm] = useState('');
  const [periodRange, setPeriodRange] = useState('all');
  const [fromSec, setFromSec] = useState('0');
  const [toSec, setToSec] = useState('5');
  const [chosen, setChosen] = useState('');
  const [pinned, setPinned] = useState('');
  const [reuseShiftOnly, setReuseShiftOnly] = useState(false);
  const [polling, setPolling] = useState(false);
  const pollStartRef = useRef<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportH, setViewportH] = useState(600);

  const pivotParams = useMemo(() => {
    const params: Record<string, unknown> = {
      ...baseFilters,
      rowDim,
      colDim,
      mode,
      metric,
      threshold,
      minCount,
      range: periodRange,
    };
    if (reviewedOnly) params.reviewedOnly = true;
    if (whereDim >= 0 && whereTerm) {
      params.whereDim = whereDim;
      params.whereTerm = whereTerm;
    }
    if (periodRange === 'custom') {
      params.fromSec = Number(fromSec) || 0;
      params.toSec = Number(toSec) || 0;
    }
    return params;
  }, [
    baseFilters,
    rowDim,
    colDim,
    mode,
    metric,
    threshold,
    minCount,
    periodRange,
    reviewedOnly,
    whereDim,
    whereTerm,
    fromSec,
    toSec,
  ]);

  const matrixQ = usePerformancePivot(pivotParams, tab === 'matrix');
  const reuseQ = usePerformanceReuse(baseFilters, tab === 'reuse');
  const scan = useScanSimilarity();
  const matrix = matrixQ.data;

  const cellMap = useMemo(() => {
    const map = new Map<string, TeardownPerformancePivotCellOut>();
    for (const cell of matrix?.cells ?? []) map.set(cellKey(cell.r, cell.c), cell);
    return map;
  }, [matrix]);
  const totalMap = useMemo(() => {
    const map = new Map<string, TeardownPerformancePivotCellOut>();
    for (const cell of matrix?.rowTotals ?? []) map.set(cell.r, cell);
    return map;
  }, [matrix]);

  const selected =
    (chosen ? matrix?.cells?.find((c) => cellKey(c.r, c.c) === chosen) : undefined) ??
    (chosen ? matrix?.rowTotals?.find((c) => cellKey(c.r, c.c) === chosen) : undefined);
  const pinnedCell =
    (pinned ? matrix?.cells?.find((c) => cellKey(c.r, c.c) === pinned) : undefined) ??
    (pinned ? matrix?.rowTotals?.find((c) => cellKey(c.r, c.c) === pinned) : undefined);

  const previewQ = usePerformancePivotCell(
    selected && tab === 'matrix'
      ? { ...pivotParams, row: selected.r, col: selected.c, limit: 3 }
      : {},
    Boolean(selected) && tab === 'matrix',
  );

  const allRows = matrix?.rows ?? [];
  const allCols = matrix?.cols ?? [];
  const firstRow = Math.max(
    0,
    Math.floor(Math.max(0, scrollTop - MATRIX_HEADER_H) / MATRIX_ROW_H) - MATRIX_OVERSCAN,
  );
  const visibleRows = Math.ceil(viewportH / MATRIX_ROW_H) + MATRIX_OVERSCAN * 2;
  const endRow = Math.min(allRows.length, firstRow + visibleRows);
  const viewRows = allRows.slice(firstRow, endRow);
  const topPad = firstRow * MATRIX_ROW_H;
  const bottomPad = Math.max(0, (allRows.length - endRow) * MATRIX_ROW_H);

  useEffect(() => {
    setScrollTop(0);
    scrollRef.current?.scrollTo({ top: 0 });
  }, [rowDim, colDim]);

  useEffect(() => {
    if (!matrix) return;
    const first = matrix.cells?.[0];
    const hasChosen =
      cellMap.has(chosen) || (matrix.rowTotals ?? []).some((c) => cellKey(c.r, c.c) === chosen);
    if (first && !hasChosen) setChosen(cellKey(first.r, first.c));
    const hasPinned =
      cellMap.has(pinned) || (matrix.rowTotals ?? []).some((c) => cellKey(c.r, c.c) === pinned);
    if (pinned && !hasPinned) setPinned('');
  }, [matrix, cellMap, chosen, pinned]);

  useEffect(() => {
    if (!polling) return;
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      void reuseQ.refetch().then((res) => {
        const at = res.data?.scannedAt ?? null;
        if (at && at !== pollStartRef.current) {
          setPolling(false);
          toast('相似片段扫描结果已更新', 'success');
        }
      });
      if (tries >= 10) setPolling(false);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [polling, reuseQ]);

  const maxScore = Math.max(
    1e-9,
    ...(matrix?.cells ?? []).map((c) => cellScore(c, metric)).filter((v) => v >= 0),
  );

  const startScan = () => {
    scan.mutate(undefined, {
      onSuccess: (res) => {
        toast(res.note ?? '已加入后台队列', 'info');
        pollStartRef.current = reuseQ.data?.scannedAt ?? null;
        setPolling(true);
      },
      onError: (e) => toast(e instanceof Error ? e.message : '发起扫描失败', 'error'),
    });
  };

  const termChoices =
    whereDim >= 0 ? matrix?.dimTerms?.[whereDim] ?? terms[whereDim] ?? [] : [];

  const pivotMeta = {
    params: pivotParams,
    rowDim,
    colDim,
    rowName: matrix?.rowName ?? ALL_DIMENSIONS[rowDim] ?? '',
    colName: matrix?.colName ?? ALL_DIMENSIONS[colDim] ?? '',
    basis,
    basisLabel,
    threshold,
  };
  const openElement = (cell: { r: string; c: string }) =>
    openDrawer({ type: 'element', cell: { r: cell.r, c: cell.c }, ...pivotMeta });

  const previewItems = (previewQ.data?.items ?? [])
    .map((hit) => ({
      hit,
      shot: (hit.shots ?? []).find((s) => s.keyframeUrl) ?? hit.shots?.[0],
    }))
    .filter((x) => x.shot?.keyframeUrl)
    .slice(0, 3);

  const resetPivot = () => {
    setRowDim(2);
    setColDim(0);
    setMode('shot');
    setMetric('qualified');
    setMinCount(1);
    setReviewedOnly(false);
    setWhereDim(-1);
    setWhereTerm('');
    setPeriodRange('all');
    setFromSec('0');
    setToSec('5');
    setPinned('');
    setChosen('');
  };

  const changeRowDim = (v: number) => {
    if (v === colDim) setColDim(rowDim);
    setRowDim(v);
    setPinned('');
  };
  const changeColDim = (v: number) => {
    if (v === rowDim) setRowDim(colDim);
    setColDim(v);
    setPinned('');
  };

  const reuseItems = (reuseQ.data?.items ?? []).filter(
    (r) => !reuseShiftOnly || Math.abs((r.startA ?? 0) - (r.startB ?? 0)) > 1,
  );

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-4">
        <div className="flex gap-1 rounded-lg border border-line bg-panel-soft/50 p-0.5">
          {(
            [
              ['matrix', '交叉透视'],
              ['reuse', '疑似复用'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={
                'rounded-md px-3 py-1 text-meta transition-colors ' +
                (tab === key ? 'bg-primary font-medium text-white' : 'text-ink-mute hover:text-ink')
              }
            >
              {label}
            </button>
          ))}
        </div>
        {tab === 'matrix' && (
          <div className="flex flex-wrap gap-1.5">
            {PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => {
                  setRowDim(preset.row);
                  setColDim(preset.col);
                  setPinned('');
                }}
                className={
                  'rounded-md px-2.5 py-1 text-meta transition-colors ' +
                  (rowDim === preset.row && colDim === preset.col
                    ? 'bg-primary/10 font-medium text-gold-deep'
                    : 'text-ink-mute hover:text-ink')
                }
              >
                {preset.label}
              </button>
            ))}
          </div>
        )}
        <button
          type="button"
          className="ml-auto text-meta text-gold-deep hover:underline"
          onClick={() => openDrawer({ type: 'pivotHelp' })}
        >
          统计说明 ›
        </button>
      </div>

      {tab === 'matrix' && (
        <Panel className="flex flex-col gap-2.5 py-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <FieldSelect
              label="行"
              ariaLabel="透视行维度"
              value={String(rowDim)}
              onChange={(v) => changeRowDim(Number(v))}
              options={ALL_DIMENSIONS.map((label, i) => ({ value: String(i), label }))}
            />
            <button
              type="button"
              aria-label="交换行列"
              title="交换行列"
              onClick={() => {
                setRowDim(colDim);
                setColDim(rowDim);
                setPinned('');
              }}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-panel text-ink-mute hover:border-primary hover:text-ink"
            >
              <ArrowLeftRight size={13} />
            </button>
            <FieldSelect
              label="列"
              ariaLabel="透视列维度"
              value={String(colDim)}
              onChange={(v) => changeColDim(Number(v))}
              options={ALL_DIMENSIONS.map((label, i) => ({ value: String(i), label }))}
            />
            <FieldSelect
              label="范围"
              ariaLabel="镜头范围"
              value={periodRange}
              onChange={setPeriodRange}
              options={RANGE_OPTIONS}
            />
            {periodRange === 'custom' && (
              <span className="inline-flex items-center gap-1.5 text-meta text-ink-mute">
                <input
                  type="number"
                  aria-label="起始秒"
                  min={0}
                  step={0.1}
                  value={fromSec}
                  onChange={(e) => setFromSec(e.target.value)}
                  className="h-8 w-16 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft"
                />
                至
                <input
                  type="number"
                  aria-label="结束秒"
                  min={0.1}
                  step={0.1}
                  value={toSec}
                  onChange={(e) => setToSec(e.target.value)}
                  className="h-8 w-16 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft"
                />
                秒
              </span>
            )}
            <FieldSelect
              label="关系"
              ariaLabel="透视关系"
              value={mode}
              onChange={(v) => setMode(v as 'shot' | 'video')}
              options={[
                { value: 'shot', label: '同镜出现' },
                { value: 'video', label: '同片出现' },
              ]}
            />
            <FieldSelect
              label="数值"
              ariaLabel="透视指标"
              value={metric}
              onChange={setMetric}
              options={METRIC_OPTIONS}
            />
            <FieldSelect
              label="每格"
              ariaLabel="每格样本下限"
              value={String(minCount)}
              onChange={(v) => setMinCount(Number(v))}
              options={[1, 2, 3, 5, 10].map((n) => ({
                value: String(n),
                label: n === 1 ? '不限条数' : '至少 ' + n + ' 条',
              }))}
            />
          </div>
          <div className="flex flex-wrap items-center gap-3 border-t border-line-soft pt-2.5">
            <FieldSelect
              label="限定元素"
              ariaLabel="限定元素维度"
              value={String(whereDim)}
              onChange={(v) => {
                setWhereDim(Number(v));
                setWhereTerm('');
              }}
              options={[
                { value: '-1', label: '全部' },
                ...ALL_DIMENSIONS.map((label, i) => ({ value: String(i), label })),
              ]}
            />
            {whereDim >= 0 && (
              <FieldSelect
                label="取值"
                ariaLabel="限定元素取值"
                value={whereTerm}
                onChange={setWhereTerm}
                options={[
                  { value: '', label: '不限' },
                  ...termChoices.map((t) => ({ value: t, label: t })),
                ]}
              />
            )}
            <label className="flex items-center gap-1.5 text-meta text-ink-soft">
              <input
                type="checkbox"
                checked={reviewedOnly}
                onChange={(e) => setReviewedOnly(e.target.checked)}
              />
              只看已复核镜头
            </label>
            <button type="button" onClick={resetPivot} className="text-meta text-gold-deep hover:underline">
              重置透视
            </button>
            <span className="ml-auto text-meta text-ink-mute">
              {matrix
                ? matrix.seen + ' 条片 · ' + matrix.totalShots + ' 个镜头 · 已复核 ' + matrix.reviewCount + ' 镜'
                : ''}
            </span>
          </div>
        </Panel>
      )}

      {tab === 'matrix' ? (
        matrixQ.isLoading ? (
          <Panel>
            <div className="flex flex-col gap-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          </Panel>
        ) : matrixQ.isError ? (
          <Panel>
            <ErrorState title="透视加载失败" error={matrixQ.error} onRetry={() => void matrixQ.refetch()} />
          </Panel>
        ) : !matrix || (matrix.cells ?? []).length === 0 ? (
          <Panel>
            <EmptyState title="没有符合条件的组合" description="请减少筛选条件或调低每格样本量下限。" />
          </Panel>
        ) : (
          <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1fr)_clamp(316px,26vw,382px)]">
            <Panel className="overflow-hidden p-0">
              <div className="flex items-center justify-between gap-2 px-4 pt-3.5">
                <h2 className="text-base font-semibold text-ink">
                  {METRIC_OPTIONS.find((m) => m.value === metric)?.label ?? '指标'}
                </h2>
                <div className="flex items-center gap-1.5 text-meta text-ink-mute">
                  <span>低</span>
                  <span className="inline-block h-2 w-20 rounded-xs bg-gradient-to-r from-panel-soft via-gold/40 to-gold" />
                  <span>高</span>
                </div>
              </div>
              <p className="px-4 pb-2.5 pt-1 text-meta text-ink-mute">
                点行名看汇总 · 小字为达标条数 / 有效片数，缺投放数据时显示镜头数 · 格间可能重叠，勿相加
              </p>
              <div
                ref={scrollRef}
                className="h-[610px] max-h-[68vh] overflow-auto overscroll-contain"
                onScroll={(e) => {
                  const el = e.currentTarget;
                  setScrollTop(el.scrollTop);
                  if (el.clientHeight !== viewportH) setViewportH(el.clientHeight);
                }}
              >
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-line bg-panel-soft text-meta text-ink-mute">
                      <th className="sticky left-0 top-0 z-[3] h-11 w-32 min-w-[110px] max-w-[140px] border-b border-line bg-panel-soft px-3 font-medium">
                        {matrix.rowName} ＼ {matrix.colName}
                      </th>
                      {allCols.map((c) => (
                        <th
                          key={c}
                          className="sticky top-0 z-[2] h-11 min-w-[96px] border-b border-line bg-panel-soft px-2 text-center font-medium"
                        >
                          <span className="block truncate" title={c}>
                            {c}
                          </span>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {topPad > 0 && (
                      <tr aria-hidden style={{ height: topPad }}>
                        <td colSpan={allCols.length + 1} style={{ padding: 0, border: 0 }} />
                      </tr>
                    )}
                    {viewRows.map((r) => {
                      const total = totalMap.get(r);
                      return (
                        <tr key={r} style={{ height: MATRIX_ROW_H }} className="border-b border-line-soft">
                          <th className="sticky left-0 z-[1] w-32 min-w-[110px] max-w-[140px] bg-panel px-3 py-2 text-left align-middle">
                            <button
                              type="button"
                              title={r}
                              className="block w-full truncate text-left text-xs font-medium text-ink hover:text-gold-deep"
                              onClick={() => {
                                if (total) setChosen(cellKey(total.r, total.c));
                              }}
                            >
                              {r}
                              {total ? ' › ' + showMetric(metric, total.metrics, total.events, total.length) : ''}
                            </button>
                          </th>
                          {allCols.map((c) => {
                            const cell = cellMap.get(cellKey(r, c));
                            if (!cell) {
                              return (
                                <td key={c} className="p-1 text-center">
                                  <span className="flex h-14 items-center justify-center rounded-md bg-panel-soft/40 text-meta text-ink-mute">
                                    –
                                  </span>
                                </td>
                              );
                            }
                            const score = cellScore(cell, metric);
                            const level =
                              score > 0 ? Math.max(1, Math.ceil(6 * Math.sqrt(score / maxScore))) : 0;
                            const key = cellKey(r, c);
                            const active = key === chosen;
                            const pin = key === pinned;
                            return (
                              <td key={c} className="p-1 text-center">
                                <button
                                  type="button"
                                  aria-pressed={active}
                                  onClick={() => setChosen(key)}
                                  title={r + ' × ' + c + ' · 达标消耗 ' + cash(cell.metrics?.qualified) + ' · ' + (cell.events ?? 0) + ' 镜'}
                                  className={
                                    'relative flex h-14 w-full min-w-[80px] flex-col items-center justify-center gap-0.5 overflow-hidden rounded-md border px-1.5 text-center transition-colors ' +
                                    (active
                                      ? 'border-primary bg-primary text-white'
                                      : pin
                                        ? 'border-gold bg-gold/15 text-ink'
                                        : level >= 5
                                          ? 'border-line bg-gold/30 text-ink hover:border-gold'
                                          : level >= 3
                                            ? 'border-line bg-gold/15 text-ink-soft hover:border-gold'
                                            : 'border-transparent bg-panel-soft text-ink-soft hover:border-primary')
                                  }
                                >
                                  {pin && (
                                    <span className="absolute left-1 top-0.5 text-[10px] font-bold text-gold-deep">
                                      A
                                    </span>
                                  )}
                                  <b className="font-mono text-xs tabular-nums">
                                    {showMetric(metric, cell.metrics, cell.events, cell.length)}
                                  </b>
                                  <small className={'text-meta ' + (active ? 'text-white/80' : 'text-ink-mute')}>
                                    {cell.metrics?.valid
                                      ? (cell.metrics.hits ?? 0) + ' / ' + cell.metrics.valid
                                      : (cell.events ?? 0) + ' 镜'}
                                  </small>
                                </button>
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                    {bottomPad > 0 && (
                      <tr aria-hidden style={{ height: bottomPad }}>
                        <td colSpan={allCols.length + 1} style={{ padding: 0, border: 0 }} />
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              <p className="border-t border-line-soft px-4 py-3 text-meta text-ink-mute">
                {mode === 'video'
                  ? '同片出现允许两个元素位于不同镜头，命中镜头按两者并集计。'
                  : '同镜出现要求两个元素同时标在同一镜头。'}
                数字按历史投放计算，不代表单个镜头贡献。横线为无样本或指标不可算。
              </p>
            </Panel>

            <Panel className="flex flex-col gap-3 xl:sticky xl:top-3">
              {selected ? (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-meta text-ink-mute">
                      当前组合 · {selected.metrics?.count ?? 0} 条 / {selected.events ?? 0} 镜
                    </span>
                    <button
                      type="button"
                      onClick={() => setPinned(pinned === chosen ? '' : chosen)}
                      className="text-meta text-gold-deep hover:underline"
                    >
                      {pinned === chosen ? '取消固定' : '固定为对照'}
                    </button>
                  </div>
                  <h2 className="text-base font-semibold text-ink">
                    {selected.r} × {selected.c}
                  </h2>
                  {pinnedCell && pinned !== chosen && (
                    <div className="flex flex-col gap-2 rounded-lg bg-primary/10 p-2.5">
                      <p className="text-meta font-medium text-ink">
                        A · {pinnedCell.r} × {pinnedCell.c}
                      </p>
                      <button
                        type="button"
                        className="self-start text-meta text-gold-deep hover:underline"
                        onClick={() =>
                          openDrawer({
                            type: 'contrast',
                            a: pinnedCell,
                            b: selected,
                            ...pivotMeta,
                          })
                        }
                      >
                        两组对比 ›
                      </button>
                    </div>
                  )}
                  {previewItems.length > 0 ? (
                    <div className="grid grid-cols-3 gap-1.5">
                      {previewItems.map(({ hit, shot }) =>
                        shot ? (
                          <button
                            key={hit.itemId}
                            type="button"
                            title={'编号 ' + hit.n + ' · 镜头 ' + shot.index}
                            onClick={() =>
                              openDrawer({
                                type: 'clip',
                                itemId: hit.itemId,
                                n: hit.n,
                                startSec: shot.startSec,
                                basis,
                                basisLabel,
                                threshold,
                              })
                            }
                            className="relative overflow-hidden rounded-md border border-line-soft bg-panel-soft text-left transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                          >
                            <img
                              src={shot.keyframeUrl}
                              alt={'编号 ' + hit.n + ' 镜头 ' + shot.index + ' 关键帧'}
                              loading="lazy"
                              decoding="async"
                              className="aspect-[4/5] w-full object-cover"
                            />
                            <span className="absolute bottom-5 left-1 rounded bg-black/60 px-1 py-0.5 text-[10px] text-white">
                              ▶ {sec(shot.startSec)}
                            </span>
                            <span className="block truncate px-1 py-1 text-center text-[11px] text-ink-mute">
                              编号 {hit.n}
                            </span>
                          </button>
                        ) : null,
                      )}
                    </div>
                  ) : previewQ.isLoading ? (
                    <Skeleton className="h-24 w-full" />
                  ) : null}
                  <div className="grid grid-cols-2 gap-x-4 gap-y-2.5">
                    {sideFacts(selected.metrics).map(([label, value]) => (
                      <div key={label}>
                        <span className="block text-meta text-ink-mute">{label}</span>
                        <b className="block font-mono text-sm tabular-nums text-ink">{value}</b>
                      </div>
                    ))}
                  </div>
                  <p className="rounded-lg bg-panel-soft/60 px-3 py-2.5 text-meta leading-relaxed text-ink-soft">
                    {selected.metrics?.hits
                      ? '去掉达标消耗最高的编号 ' +
                        (selected.metrics.bigN ?? '—') +
                        '，还剩 ' +
                        money(selected.metrics.after) +
                        '。'
                      : selected.metrics?.valid
                        ? '当前底线下没有达标素材。'
                        : '暂无投放数据，先核对镜头与时长。'}
                    {(selected.metrics?.count ?? 0) < 3
                      ? '样本少于 3 条，建议先复核。'
                      : (selected.metrics?.ratio ?? 0) > 0.6
                        ? '消耗集中，建议对照未达标片。'
                        : ''}
                  </p>
                  <Button
                    size="sm"
                    variant="primary"
                    className="w-full"
                    onClick={() => openElement(selected)}
                  >
                    逐镜查看 · {selected.metrics?.count ?? 0} 条片 ›
                  </Button>
                  <p className="text-meta text-ink-mute">点关键帧跳播，或进入逐镜明细复核。</p>
                </>
              ) : (
                <p className="text-xs text-ink-mute">选择有素材的格子查看原片。</p>
              )}
            </Panel>
          </div>
        )
      ) : reuseQ.isLoading ? (
        <Panel>
          <Skeleton className="h-28 w-full" />
        </Panel>
      ) : reuseQ.isError ? (
        <Panel>
          <ErrorState title="相似片段加载失败" error={reuseQ.error} onRetry={() => void reuseQ.refetch()} />
        </Panel>
      ) : !reuseQ.data?.scanned ? (
        <Panel>
          <div className="flex flex-col items-start gap-3">
            <EmptyState
              icon={<ScanSearch size={26} />}
              title="尚未扫描相似片段"
              description="tang-studio 源码包没有附带扫描器；当前按你的确认，用镜头关键帧（dHash）+ 口播 / 画面文字做近似扫描。未扫描前不推断相似片段。"
            />
            {canManage ? (
              <Button
                size="sm"
                variant="primary"
                icon={<ScanSearch size={13} />}
                loading={scan.isPending}
                onClick={startScan}
              >
                开始扫描
              </Button>
            ) : (
              <p className="text-meta text-ink-mute">只读成员可查看扫描结果；发起扫描需要管理权限。</p>
            )}
          </div>
        </Panel>
      ) : (
        <Panel className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-ink">
              跨片相似画面 · {reuseItems.length} 对区间
            </h2>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-1.5 text-meta text-ink-soft">
                <input
                  type="checkbox"
                  checked={reuseShiftOnly}
                  onChange={(e) => setReuseShiftOnly(e.target.checked)}
                />
                只看起点相差 1 秒以上
              </label>
              {canManage && (
                <Button
                  size="sm"
                  variant="secondary"
                  icon={<RefreshCw size={13} />}
                  loading={scan.isPending || polling}
                  onClick={startScan}
                >
                  {polling ? '扫描中…' : '重新扫描'}
                </Button>
              )}
            </div>
          </div>
          <p className="text-meta leading-relaxed text-ink-mute">
            按关键帧（dHash）+ 口播近似扫描，列出约 1.5 秒以上的连续相似候选。同一对片可能有多段。需对照原片确认，不能据此认定源文件相同。应用顶部样本、时长与结构筛选。
          </p>
          {reuseItems.length === 0 ? (
            <EmptyState title="当前范围没有匹配片段" description="可放宽筛选或重新扫描。" />
          ) : (
            <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,285px),1fr))] gap-3">
              {reuseItems.map((pair: TeardownPerformanceReuseOut) => (
                <button
                  key={pair.id}
                  type="button"
                  onClick={() => openDrawer({ type: 'reuse', pair, basis, basisLabel })}
                  className="flex flex-col gap-2.5 rounded-lg border border-line-soft bg-panel-soft/40 p-3 text-left transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  {[
                    { side: pair.a, start: pair.startA, end: pair.endA },
                    { side: pair.b, start: pair.startB, end: pair.endB },
                  ].map(({ side, start, end }, i) => (
                    <div key={i} className="flex items-center gap-2.5">
                      {side.cover ? (
                        <img
                          src={side.cover}
                          alt={'编号 ' + side.n + ' 片段封面'}
                          loading="lazy"
                          decoding="async"
                          className="h-[68px] w-[62px] shrink-0 rounded object-cover"
                        />
                      ) : (
                        <span className="h-[68px] w-[62px] shrink-0 rounded bg-panel-soft" />
                      )}
                      <div className="min-w-0">
                        <b className="block truncate text-xs font-semibold text-ink">
                          编号 {side.n} · {sec(start)}–{sec(end)}
                        </b>
                        <small className="mt-1 block text-meta text-ink-mute">
                          {money(side.cost)} ROI {fmt(side.roi, 3)}
                        </small>
                      </div>
                    </div>
                  ))}
                  <span className="text-meta text-gold-deep">对照播放 ›</span>
                </button>
              ))}
            </div>
          )}
        </Panel>
      )}
    </div>
  );
}
