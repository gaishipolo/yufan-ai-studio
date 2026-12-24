import { useEffect, useMemo, useRef, useState } from 'react';
import { Eye, Play, RefreshCw, ScanSearch, Snowflake } from 'lucide-react';
import {
  Button,
  EmptyState,
  ErrorState,
  Modal,
  Notice,
  Panel,
  Select,
  Skeleton,
  Tabs,
} from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import type {
  TeardownPerformancePivotCellOut,
  TeardownPerformanceReuseOut,
  TeardownPerformanceShotOut,
  TeardownPerformanceStatsOut,
} from '@/shared/api/schema';
import {
  usePerformancePivot,
  usePerformancePivotCell,
  usePerformanceReuse,
  useScanSimilarity,
} from '@app/entities/teardown/api/teardown.queries';
import { DIMENSIONS, fmt, money, sec, verdict, cash } from './performanceFormat';
import { ReviewEditorModal } from './ReviewEditorModal';

const ALL_DIMENSIONS = [...DIMENSIONS, '段落', '功能标签', '镜头位置', '表达形式'];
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
];
const RANGE_OPTIONS = [
  { value: 'all', label: '全片' },
  { value: 'first', label: '首镜' },
  { value: 'last', label: '末镜' },
  { value: 'head3', label: '前 3 秒' },
  { value: 'opening', label: '开头' },
  { value: 'middle', label: '中段' },
  { value: 'ending', label: '结尾' },
  { value: 'custom', label: '自定秒数' },
];

interface PivotPanelProps {
  baseFilters: Record<string, unknown>;
  threshold: number;
  terms: string[][];
  canManage: boolean;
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

function showMetric(metric: string, stats: TeardownPerformanceStatsOut | undefined, events?: number, length?: number): string {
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

function facts(stats: TeardownPerformanceStatsOut | undefined, events?: number, length?: number): [string, string][] {
  const s = stats ?? {};
  return [
    ['达标消耗', money(s.qualified)],
    ['单片达标率', s.hit == null ? '—' : fmt(s.hit * 100, 1) + '%'],
    ['整组 ROI', fmt(s.all, 3)],
    ['去头部 ROI', fmt(s.trim, 3)],
    ['单片消耗中位数', money(s.median)],
    ['最大单片占比', s.ratio == null ? '—' : fmt(s.ratio * 100, 1) + '%'],
    ['去头部达标消耗', money(s.after)],
    ['整组点击率', s.ctr == null ? '—' : fmt(s.ctr * 100, 2) + '%'],
    ['命中镜头', String(events ?? 0) + ' 镜'],
    ['命中镜长', sec(length)],
  ];
}

function shotValueText(values: unknown[] | undefined): string {
  return (values ?? [])
    .slice(0, 9)
    .map((v, i) => DIMENSIONS[i] + '：' + (Array.isArray(v) ? v.join('、') : String(v ?? '—')))
    .join(' · ');
}

export function PivotPanel({ baseFilters, threshold, terms, canManage }: PivotPanelProps) {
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
  const [detail, setDetail] = useState<{ r: string; c: string } | null>(null);
  const [reviewTarget, setReviewTarget] = useState<{
    reportId: string;
    shotIndex: number;
    version: string;
    values: unknown[];
    baseValues: unknown[];
  } | null>(null);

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
  }, [baseFilters, rowDim, colDim, mode, metric, threshold, minCount, periodRange, reviewedOnly, whereDim, whereTerm, fromSec, toSec]);

  const matrixQ = usePerformancePivot(pivotParams, tab === 'matrix');
  const cellQ = usePerformancePivotCell(
    detail ? { ...pivotParams, row: detail.r, col: detail.c } : {},
    Boolean(detail),
  );
  const reuseQ = usePerformanceReuse(tab === 'reuse');
  const scan = useScanSimilarity();
  const [reuseShiftOnly, setReuseShiftOnly] = useState(false);
  const [comparePair, setComparePair] = useState<TeardownPerformanceReuseOut | null>(null);
  const [polling, setPolling] = useState(false);
  const pollStartRef = useRef<string | null>(null);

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

  useEffect(() => {
    if (!matrix) return;
    const first = matrix.cells?.[0];
    if (first && !cellMap.has(chosen)) setChosen(cellKey(first.r, first.c));
    if (pinned && !cellMap.has(pinned)) setPinned('');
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

  const selected = matrix?.cells?.find((c) => cellKey(c.r, c.c) === chosen);
  const pinnedCell = matrix?.cells?.find((c) => cellKey(c.r, c.c) === pinned);
  const maxScore = Math.max(1e-9, ...(matrix?.cells ?? []).map((c) => cellScore(c, metric)).filter((v) => v >= 0));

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

  const termChoices = whereDim >= 0 ? terms[whereDim] ?? [] : [];

  return (
    <div className="flex flex-col gap-4">
      <Panel className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Tabs
            variant="block"
            items={[
              { value: 'matrix', label: '交叉透视' },
              { value: 'reuse', label: '疑似复用' },
            ]}
            value={tab}
            onChange={(v) => setTab(v as 'matrix' | 'reuse')}
          />
          <span className="text-meta text-ink-mute">
            格间可能重叠，勿相加；数字按历史投放计算，不代表单个镜头贡献。
          </span>
        </div>
        {tab === 'matrix' && (
          <>
            <div className="flex flex-wrap gap-1.5">
              {PRESETS.map((preset) => (
                <Button
                  key={preset.label}
                  size="sm"
                  variant={rowDim === preset.row && colDim === preset.col ? 'primary' : 'secondary'}
                  onClick={() => {
                    setRowDim(preset.row);
                    setColDim(preset.col);
                  }}
                >
                  {preset.label}
                </Button>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                行
                <Select
                  aria-label="透视行维度"
                  value={String(rowDim)}
                  onChange={(e) => setRowDim(Number(e.target.value))}
                  options={ALL_DIMENSIONS.map((label, i) => ({ value: String(i), label }))}
                />
              </div>
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                列
                <Select
                  aria-label="透视列维度"
                  value={String(colDim)}
                  onChange={(e) => setColDim(Number(e.target.value))}
                  options={ALL_DIMENSIONS.map((label, i) => ({ value: String(i), label }))}
                />
              </div>
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                关系
                <Select
                  aria-label="透视关系"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as 'shot' | 'video')}
                  options={[
                    { value: 'shot', label: '同镜出现' },
                    { value: 'video', label: '同片出现' },
                  ]}
                />
              </div>
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                数值
                <Select
                  aria-label="透视指标"
                  value={metric}
                  onChange={(e) => setMetric(e.target.value)}
                  options={METRIC_OPTIONS}
                />
              </div>
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                每格至少
                <Select
                  aria-label="每格样本下限"
                  value={String(minCount)}
                  onChange={(e) => setMinCount(Number(e.target.value))}
                  options={[1, 2, 3, 5, 10].map((n) => ({ value: String(n), label: n === 1 ? '不限条数' : '至少 ' + n + ' 条' }))}
                />
              </div>
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                镜头范围
                <Select
                  aria-label="镜头范围"
                  value={periodRange}
                  onChange={(e) => setPeriodRange(e.target.value)}
                  options={RANGE_OPTIONS}
                />
              </div>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              {periodRange === 'custom' && (
                <>
                  <div className="flex flex-col gap-1 text-meta text-ink-mute">
                    起始秒
                    <input
                      type="number"
                      min={0}
                      step={0.1}
                      value={fromSec}
                      onChange={(e) => setFromSec(e.target.value)}
                      className="h-8 w-24 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft"
                    />
                  </div>
                  <div className="flex flex-col gap-1 text-meta text-ink-mute">
                    结束秒
                    <input
                      type="number"
                      min={0.1}
                      step={0.1}
                      value={toSec}
                      onChange={(e) => setToSec(e.target.value)}
                      className="h-8 w-24 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft"
                    />
                  </div>
                </>
              )}
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                限定元素
                <Select
                  aria-label="限定元素维度"
                  value={String(whereDim)}
                  onChange={(e) => {
                    setWhereDim(Number(e.target.value));
                    setWhereTerm('');
                  }}
                  options={[
                    { value: '-1', label: '全部' },
                    ...DIMENSIONS.map((label, i) => ({ value: String(i), label })),
                  ]}
                />
              </div>
              {whereDim >= 0 && (
                <div className="flex flex-col gap-1 text-meta text-ink-mute">
                  取值
                  <Select
                    aria-label="限定元素取值"
                    value={whereTerm}
                    onChange={(e) => setWhereTerm(e.target.value)}
                    options={[{ value: '', label: '不限' }, ...termChoices.map((t) => ({ value: t, label: t }))]}
                  />
                </div>
              )}
              <label className="flex h-8 items-center gap-1.5 text-xs text-ink-soft">
                <input
                  type="checkbox"
                  checked={reviewedOnly}
                  onChange={(e) => setReviewedOnly(e.target.checked)}
                />
                只看已复核镜头
              </label>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setRowDim(2);
                  setColDim(0);
                  setMode('shot');
                  setMetric('qualified');
                  setMinCount(1);
                  setReviewedOnly(false);
                  setWhereDim(-1);
                  setWhereTerm('');
                  setPeriodRange('all');
                  setPinned('');
                }}
              >
                重置透视
              </Button>
              <span className="ml-auto text-meta text-ink-mute">
                {matrix ? matrix.seen + ' 条片 · ' + matrix.totalShots + ' 个镜头 · 已复核 ' + matrix.reviewCount + ' 镜' : ''}
              </span>
            </div>
          </>
        )}
      </Panel>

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
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_340px]">
            <Panel className="overflow-hidden p-0">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[620px] border-collapse text-left">
                  <thead>
                    <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                      <th className="sticky left-0 z-media bg-panel-soft px-3 py-2.5 font-medium">
                        {matrix.rowName} ＼ {matrix.colName}
                      </th>
                      {(matrix.cols ?? []).map((c) => (
                        <th key={c} className="px-2 py-2.5 text-center font-medium">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {(matrix.rows ?? []).map((r) => {
                      const total = totalMap.get(r);
                      return (
                        <tr key={r} className="border-b border-line-soft last:border-b-0">
                          <th className="sticky left-0 z-media bg-panel px-3 py-2 text-left align-middle">
                            <button
                              type="button"
                              className="text-xs font-medium text-ink hover:text-gold-deep"
                              onClick={() => {
                                if (total) {
                                  setChosen(cellKey(total.r, total.c));
                                }
                              }}
                            >
                              {r}
                              {total ? ' › ' + showMetric(metric, total.metrics, total.events, total.length) : ''}
                            </button>
                          </th>
                          {(matrix.cols ?? []).map((c) => {
                            const cell = cellMap.get(cellKey(r, c));
                            if (!cell) {
                              return (
                                <td key={c} className="px-2 py-2 text-center text-meta text-ink-mute">
                                  –
                                </td>
                              );
                            }
                            const score = cellScore(cell, metric);
                            const level = score > 0 ? Math.max(1, Math.ceil(6 * Math.sqrt(score / maxScore))) : 0;
                            const key = cellKey(r, c);
                            const active = key === chosen;
                            const pin = key === pinned;
                            return (
                              <td key={c} className="px-1 py-1.5 text-center">
                                <button
                                  type="button"
                                  aria-pressed={active}
                                  onClick={() => setChosen(key)}
                                  className={
                                    'flex w-full min-w-[72px] flex-col items-center gap-0.5 rounded-lg border px-1.5 py-1.5 text-center transition-colors ' +
                                    (active
                                      ? 'border-primary bg-primary text-white'
                                      : pin
                                        ? 'border-gold bg-gold/10 text-ink'
                                        : level >= 5
                                          ? 'border-line bg-gold/20 text-ink hover:border-gold'
                                          : level >= 3
                                            ? 'border-line bg-gold/10 text-ink-soft hover:border-gold'
                                            : 'border-line-soft bg-panel-soft/40 text-ink-soft hover:border-primary')
                                  }
                                >
                                  <b className="font-mono text-xs tabular-nums">{showMetric(metric, cell.metrics, cell.events, cell.length)}</b>
                                  <small className={'text-meta ' + (active ? 'text-white/80' : 'text-ink-mute')}>
                                    {cell.metrics?.valid ? (cell.metrics.hits ?? 0) + ' / ' + cell.metrics.valid : (cell.events ?? 0) + ' 镜'}
                                  </small>
                                </button>
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Panel>
            <Panel className="flex flex-col gap-3">
              {selected ? (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-meta text-ink-mute">
                      当前组合 · {selected.metrics?.count ?? 0} 条 / {selected.events ?? 0} 镜
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<Snowflake size={12} />}
                      onClick={() => setPinned(pinned === chosen ? '' : chosen)}
                    >
                      {pinned === chosen ? '取消固定' : '固定为对照'}
                    </Button>
                  </div>
                  <h3 className="text-lead font-semibold text-ink">
                    {selected.r} × {selected.c}
                  </h3>
                  {pinnedCell && pinned !== chosen && (
                    <div className="rounded-lg border border-gold bg-gold/5 p-2.5">
                      <p className="mb-1 text-meta font-medium text-ink">A · {pinnedCell.r} × {pinnedCell.c}</p>
                      <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-meta">
                        {facts(pinnedCell.metrics, pinnedCell.events, pinnedCell.length)
                          .slice(0, 6)
                          .map(([label, value]) => (
                            <div key={label} className="flex justify-between gap-2">
                              <span className="text-ink-mute">{label}</span>
                              <b className="font-mono tabular-nums text-ink">{value}</b>
                            </div>
                          ))}
                      </div>
                    </div>
                  )}
                  <div className="grid grid-cols-2 gap-x-4 gap-y-2">
                    {facts(selected.metrics, selected.events, selected.length)
                      .slice(0, 6)
                      .map(([label, value]) => (
                        <div key={label} className="flex flex-col">
                          <span className="text-meta text-ink-mute">{label}</span>
                          <b className="font-mono text-xs tabular-nums text-ink">{value}</b>
                        </div>
                      ))}
                  </div>
                  <p className="text-meta leading-relaxed text-ink-soft">
                    {selected.metrics?.hits
                      ? '去掉达标消耗最高的编号 ' + (selected.metrics.bigN ?? '—') + '，还剩 ' + money(selected.metrics.after) + '。'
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
                    icon={<Eye size={13} />}
                    onClick={() => setDetail({ r: selected.r, c: selected.c })}
                  >
                    逐镜查看 · {selected.metrics?.count ?? 0} 条片
                  </Button>
                  {pinnedCell && pinned !== chosen && (
                    <p className="text-meta text-ink-mute">
                      B · {selected.r} × {selected.c} 已与 A 并排对照上述前 6 项指标。
                    </p>
                  )}
                </>
              ) : (
                <p className="text-xs text-ink-mute">选择有素材的格子查看原片与指标。</p>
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
              <Button size="sm" variant="primary" icon={<ScanSearch size={13} />} loading={scan.isPending} onClick={startScan}>
                开始扫描
              </Button>
            ) : (
              <Notice tone="info">只读成员可查看扫描结果；发起扫描需要管理权限。</Notice>
            )}
          </div>
        </Panel>
      ) : (
        <Panel className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-col gap-0.5">
              <h3 className="text-lead font-semibold text-ink">
                跨片相似片段 · {reuseQ.data.total ?? 0} 对区间
              </h3>
              <span className="text-meta text-ink-mute">
                近似扫描（关键帧 + 口播）· 版本 {reuseQ.data.scannerVersion}
                {reuseQ.data.scannedAt ? ' · ' + new Date(reuseQ.data.scannedAt).toLocaleString('zh-CN') : ''}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1.5 text-xs text-ink-soft">
                <input
                  type="checkbox"
                  checked={reuseShiftOnly}
                  onChange={(e) => setReuseShiftOnly(e.target.checked)}
                />
                只看起点相差 1 秒以上
              </label>
              {canManage && (
                <Button size="sm" icon={<RefreshCw size={13} />} loading={scan.isPending || polling} onClick={startScan}>
                  {polling ? '扫描中…' : '重新扫描'}
                </Button>
              )}
            </div>
          </div>
          {(reuseQ.data.items ?? []).length === 0 ? (
            <EmptyState title="没有找到相似片段对" description="可降低阈值后重新扫描，或确认已拆解报告包含镜头关键帧。" />
          ) : (
            <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
              {(reuseQ.data.items ?? [])
                .filter((r) => !reuseShiftOnly || Math.abs((r.startA ?? 0) - (r.startB ?? 0)) > 1)
                .map((pair) => (
                  <article key={pair.id} className="flex flex-col gap-2 rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <span className="text-xs font-medium text-ink">
                        编号 {pair.a.n} ↔ 编号 {pair.b.n}
                      </span>
                      <span className="font-mono text-meta text-gold-deep">
                        {sec(pair.startA)}–{sec(pair.endA)} ↔ {sec(pair.startB)}–{sec(pair.endB)} · 相似度 {fmt(pair.score, 2)}
                      </span>
                    </div>
                    <p className="truncate text-meta text-ink-mute">
                      {pair.a.title || '未命名'} ↔ {pair.b.title || '未命名'}
                    </p>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-meta text-ink-mute">镜头 {pair.shotA} ↔ {pair.shotB}</span>
                      <Button size="sm" icon={<Play size={12} />} onClick={() => setComparePair(pair)}>
                        同步对照两段原片
                      </Button>
                    </div>
                  </article>
                ))}
            </div>
          )}
        </Panel>
      )}

      <Modal
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail ? detail.r + ' × ' + detail.c : '元素明细'}
        width={980}
      >
        <div className="flex max-h-[76vh] flex-col gap-3 overflow-y-auto p-4.5">
          {cellQ.isLoading ? (
            <Skeleton className="h-48 w-full" />
          ) : cellQ.isError ? (
            <ErrorState title="明细加载失败" error={cellQ.error} onRetry={() => void cellQ.refetch()} />
          ) : cellQ.data ? (
            <>
              <div className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-lg border border-line-soft bg-panel-soft/40 p-3 sm:grid-cols-4">
                {facts(cellQ.data.metrics, cellQ.data.events, cellQ.data.length).map(([label, value]) => (
                  <div key={label} className="flex flex-col">
                    <span className="text-meta text-ink-mute">{label}</span>
                    <b className="font-mono text-xs tabular-nums text-ink">{value}</b>
                  </div>
                ))}
              </div>
              {(cellQ.data.items ?? []).length === 0 ? (
                <EmptyState title="该组合当前没有命中素材" />
              ) : (
                (cellQ.data.items ?? []).map((hit) => (
                  <article key={hit.itemId} className="flex flex-col gap-2 rounded-lg border border-line-soft p-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <div className="min-w-0">
                        <h4 className="truncate text-xs font-semibold text-ink">
                          编号 {hit.n} · {hit.title}
                        </h4>
                        <span className="text-meta text-ink-mute">
                          {[hit.product || '未关联产品', hit.brand].filter(Boolean).join(' · ')} · 消耗 {cash(hit.cost)} · ROI {fmt(hit.roi, 3)} · {verdict(hit.status)}
                        </span>
                      </div>
                      {hit.playbackUrl && (
                        <video
                          controls
                          muted
                          playsInline
                          preload="metadata"
                          poster={hit.images?.[0] || undefined}
                          src={hit.playbackUrl}
                          className="h-28 w-48 shrink-0 rounded-lg bg-black object-contain"
                        />
                      )}
                    </div>
                    <div className="flex flex-col gap-1.5">
                      {(hit.shots ?? []).map((shot: TeardownPerformanceShotOut) => (
                        <div key={shot.index} className="flex flex-wrap items-start gap-2 rounded-md border border-line-soft bg-panel-soft/30 p-2">
                          {shot.keyframeUrl && (
                            <img
                              src={shot.keyframeUrl}
                              alt={'镜头 ' + shot.index + ' 关键帧'}
                              className="h-14 w-24 rounded object-cover"
                            />
                          )}
                          <div className="min-w-0 flex-1">
                            <p className="text-meta text-ink-soft">
                              <span className="font-mono text-gold-deep">镜头 {shot.index}</span> · {sec(shot.startSec)}–{sec(shot.endSec)}
                              {(shot.functionTags ?? []).length ? ' · ' + (shot.functionTags ?? []).join(' / ') : ''}
                              {shot.reviewed ? ' · 已复核' : ''}
                            </p>
                            <p className="mt-0.5 text-meta leading-relaxed text-ink-mute">{shotValueText(shot.values)}</p>
                            {shot.sellingPoint && <p className="mt-0.5 text-meta text-ink-soft">卖点举证：{shot.sellingPoint}</p>}
                            {shot.line && <p className="mt-0.5 text-meta text-ink-mute">口播：{shot.line}</p>}
                          </div>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              setReviewTarget({
                                reportId: hit.reportId,
                                shotIndex: shot.index,
                                version: shot.version ?? '',
                                values: shot.values ?? [],
                                baseValues: shot.base ?? [],
                              })
                            }
                          >
                            {shot.reviewed ? '再复核' : canManage ? '复核' : '复核历史'}
                          </Button>
                        </div>
                      ))}
                    </div>
                  </article>
                ))
              )}
            </>
          ) : null}
        </div>
      </Modal>

      {reviewTarget && (
        <ReviewEditorModal
          open
          onClose={() => setReviewTarget(null)}
          reportId={reviewTarget.reportId}
          shotIndex={reviewTarget.shotIndex}
          version={reviewTarget.version}
          initialValues={reviewTarget.values}
          baseValues={reviewTarget.baseValues}
          terms={terms}
          dimensions={DIMENSIONS}
          canManage={canManage}
          title={'元素复核 · 镜头 ' + reviewTarget.shotIndex}
          onSaved={() => {
            void cellQ.refetch();
            void matrixQ.refetch();
          }}
        />
      )}

      {comparePair && <ReuseCompareModal pair={comparePair} onClose={() => setComparePair(null)} />}
    </div>
  );
}

function ReuseCompareModal({
  pair,
  onClose,
}: {
  pair: TeardownPerformanceReuseOut;
  onClose: () => void;
}) {
  const refA = useRef<HTMLVideoElement>(null);
  const refB = useRef<HTMLVideoElement>(null);
  const syncPlay = () => {
    const a = refA.current;
    const b = refB.current;
    if (a) {
      a.currentTime = pair.startA ?? 0;
      void a.play().catch(() => undefined);
    }
    if (b) {
      b.currentTime = pair.startB ?? 0;
      void b.play().catch(() => undefined);
    }
  };
  const pauseBoth = () => {
    refA.current?.pause();
    refB.current?.pause();
  };
  return (
    <Modal open onClose={onClose} title={'同步对照 · 编号 ' + pair.a.n + ' ↔ 编号 ' + pair.b.n} width={980}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          区间 {sec(pair.startA)}–{sec(pair.endA)} ↔ {sec(pair.startB)}–{sec(pair.endB)}；相似度 {fmt(pair.score, 2)}。两段原片独立播放，点「从起点同步播放」后各自跳到对应区间起点，可手动拖动核对。
        </p>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <div className="text-xs font-medium text-ink">
              A · 编号 {pair.a.n} · {pair.a.title || '未命名'}（{sec(pair.startA)}–{sec(pair.endA)}）
            </div>
            {pair.a.playbackUrl ? (
              <video ref={refA} controls muted playsInline preload="metadata" poster={pair.a.cover || undefined} src={pair.a.playbackUrl} className="w-full rounded-lg bg-black" />
            ) : (
              <Notice tone="warning">A 原片地址未就绪，请稍后刷新。</Notice>
            )}
          </div>
          <div className="flex flex-col gap-1.5">
            <div className="text-xs font-medium text-ink">
              B · 编号 {pair.b.n} · {pair.b.title || '未命名'}（{sec(pair.startB)}–{sec(pair.endB)}）
            </div>
            {pair.b.playbackUrl ? (
              <video ref={refB} controls muted playsInline preload="metadata" poster={pair.b.cover || undefined} src={pair.b.playbackUrl} className="w-full rounded-lg bg-black" />
            ) : (
              <Notice tone="warning">B 原片地址未就绪，请稍后刷新。</Notice>
            )}
          </div>
        </div>
        <div className="flex flex-wrap justify-end gap-2 border-t border-line-soft pt-3">
          <Button size="sm" icon={<Play size={13} />} onClick={syncPlay}>
            从起点同步播放
          </Button>
          <Button size="sm" onClick={pauseBoth}>
            暂停两段
          </Button>
          <Button size="sm" variant="ghost" onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </Modal>
  );
}
