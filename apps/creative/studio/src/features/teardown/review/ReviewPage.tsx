import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
import { Button, ErrorState, Panel, Select, Skeleton } from '@/shared/ui';
import type {
  ReviewAlignOptionOut,
  ReviewItemOut,
  ReviewOverviewOut,
  ReviewTermOut,
} from '@/shared/api/schema';
import {
  useReviewDimension,
  useReviewItem,
  useReviewOverview,
} from '@app/entities/teardown/api/teardown.queries';
import { ExperimentPanel } from './ExperimentPanel';

/** 与后端 `review.DEFAULT_MIN_COST` 一致：低于 500 元的成片不进池。 */
const DEFAULT_MIN_COST = 500;

function isoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

/** 默认区间：最近 30 天，结束日 = 昨天（播放数据 T-1 才回填完整）。 */
function defaultRange(): { startDate: string; endDate: string } {
  const end = new Date();
  end.setDate(end.getDate() - 1);
  const start = new Date(end);
  start.setDate(start.getDate() - 29);
  return { startDate: isoDate(start), endDate: isoDate(end) };
}

function money(v: number | null | undefined): string {
  if (v == null) return '—';
  return '¥' + v.toLocaleString('zh-CN', { maximumFractionDigits: 0 });
}

function num(v: number | null | undefined): string {
  if (v == null) return '—';
  return v.toLocaleString('zh-CN', { maximumFractionDigits: 0 });
}

function liftText(v: number | null | undefined): string {
  if (v == null) return '—';
  const pct = (v - 1) * 100;
  // 四舍五入到 0.1 后再判零：略低于 1 的 lift 曾显示成「-0.0%」
  const rounded = Math.round(pct * 10) / 10;
  if (rounded === 0) return '0.0%';
  return (rounded > 0 ? '+' : '') + rounded.toFixed(1) + '%';
}

/** 指标下拉的展示顺序：先播放留存，再看互动与成交；后端按 key 字母序返回，不适合直接当默认项。 */
const METRIC_ORDER = ['rate_3s', 'rate_5s', 'rate_10s', 'play_over_rate', 'ctr', 'cvr', 'roi'];

function sortMetrics(metrics: ReviewAlignOptionOut[]): ReviewAlignOptionOut[] {
  const rank = (key: string) => {
    const i = METRIC_ORDER.indexOf(key);
    return i < 0 ? METRIC_ORDER.length : i;
  };
  return [...metrics].sort((a, b) => rank(a.key) - rank(b.key));
}

function metricText(metric: string | undefined, v: number | null | undefined): string {
  if (v == null) return '—';
  if (metric === 'roi') return v.toFixed(2);
  if (metric && metric.startsWith('rate_')) return v.toFixed(1) + '%';
  return (v * 100).toFixed(2) + '%';
}

function ciText(row: ReviewTermOut): string {
  if (row.ciLow == null || row.ciHigh == null) return '样本不足';
  return row.ciLow.toFixed(2) + '–' + row.ciHigh.toFixed(2);
}

function barBounds(terms: ReviewTermOut[]): [number, number] {
  let lo = 1;
  let hi = 1;
  for (const t of terms) {
    const a = t.ciLow ?? t.lift ?? 1;
    const b = t.ciHigh ?? t.lift ?? 1;
    if (Number.isFinite(a)) lo = Math.min(lo, a);
    if (Number.isFinite(b)) hi = Math.max(hi, b);
  }
  const pad = Math.max(0.05, (hi - lo) * 0.1);
  return [Math.max(0, lo - pad), hi + pad];
}

function LiftRow({
  row,
  bounds,
  active,
  onPick,
}: {
  row: ReviewTermOut;
  bounds: [number, number];
  active: boolean;
  onPick: () => void;
}) {
  const [lo, hi] = bounds;
  const span = hi - lo || 1;
  const pos = (v: number) => Math.max(0, Math.min(100, ((v - lo) / span) * 100));
  const lift = row.lift ?? 1;
  const low = row.ciLow ?? lift;
  const high = row.ciHigh ?? lift;
  const significant = Boolean(row.significant);
  const negative = significant && high < 1;
  const dot = !significant ? 'bg-ink-mute' : negative ? 'bg-brand' : 'bg-ok';
  const whisker = !significant ? 'bg-ink-mute/40' : negative ? 'bg-brand/40' : 'bg-ok/40';
  return (
    <button
      type="button"
      onClick={onPick}
      className={
        'grid w-full grid-cols-[128px_1fr_140px] items-center gap-3 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-panel-soft ' +
        (active ? 'bg-panel-soft' : '')
      }
    >
      <span className="truncate text-xs text-ink">
        {row.term}
        <span className="block text-micro text-ink-mute">
          {num(row.n)} 条 · {money(row.cost)}
        </span>
      </span>
      <span className="relative block h-6">
        <span className="absolute top-0 bottom-0 w-px bg-line" style={{ left: pos(1) + '%' }} />
        <span
          className={'absolute top-[11px] h-[2px] ' + whisker}
          style={{ left: pos(low) + '%', width: Math.max(1, pos(high) - pos(low)) + '%' }}
        />
        <span
          className={'absolute top-[8px] h-2 w-2 -translate-x-1/2 rounded-full ' + dot}
          style={{ left: pos(lift) + '%' }}
        />
      </span>
      <span className="text-right text-xs tabular-nums text-ink">
        {liftText(row.lift)}
        <span className="block text-micro text-ink-mute">
          {ciText(row)} · 一致 {row.consistentSlices ?? 0}/{row.totalSlices ?? 0}
        </span>
      </span>
    </button>
  );
}

function Funnel({ steps }: { steps: NonNullable<ReviewItemOut['funnel']> }) {
  const base = Math.max(steps[0]?.value ?? 0, 1);
  return (
    <div className="flex flex-col gap-1.5">
      {steps.map((step, i) => (
        <div key={step.key} className="grid grid-cols-[64px_1fr_150px] items-center gap-2">
          <span className="text-xs text-ink">{step.label}</span>
          <span className="block h-4 overflow-hidden rounded bg-panel-soft">
            <span
              className="block h-full rounded bg-cta/60"
              style={{ width: Math.max(1, ((step.value ?? 0) / base) * 100) + '%' }}
            />
          </span>
          <span className="text-right text-micro tabular-nums text-ink-mute">
            <span className="text-xs text-ink">{num(step.value)}</span>
            {i > 0 && step.keepRate != null
              ? ' · 留存 ' + (step.keepRate * 100).toFixed(1) + '%'
              : ''}
          </span>
        </div>
      ))}
    </div>
  );
}

const STAGE_CLASS: Record<string, string> = {
  opening: 'bg-gold-soft text-gold-deep',
  middle: 'bg-primary-soft text-primary-deep',
  ending: 'bg-ok-soft text-ok-deep',
};

function Timeline({
  duration,
  segments,
}: {
  duration: number;
  segments: NonNullable<ReviewItemOut['segments']>;
}) {
  if (!duration || segments.length === 0) return null;
  return (
    <div className="relative h-8 overflow-hidden rounded-lg bg-panel-soft">
      {segments.map((seg, i) => {
        const start = seg.startSec ?? 0;
        const end = seg.endSec ?? 0;
        const left = Math.max(0, Math.min(100, (start / duration) * 100));
        const width = Math.max(0.5, ((end - start) / duration) * 100);
        // 太窄的段落（<8%）放不下四个字：不硬塞被裁成两截的字，留给 title 提示
        const showLabel = width >= 8;
        return (
          <span
            key={i + '-' + seg.label}
            className={
              'absolute top-0 flex h-full items-center justify-center overflow-hidden whitespace-nowrap border-r border-surface text-micro last:border-r-0 ' +
              (STAGE_CLASS[seg.stage ?? ''] ?? 'bg-panel-soft text-ink-soft')
            }
            style={{ left: left + '%', width: width + '%' }}
            title={seg.label + ' ' + start.toFixed(1) + '–' + end.toFixed(1) + 's'}
          >
            {showLabel ? seg.label : null}
          </span>
        );
      })}
    </div>
  );
}

function Daily({ points }: { points: NonNullable<ReviewItemOut['daily']> }) {
  if (points.length === 0) return null;
  const maxCost = Math.max(...points.map((p) => p.cost ?? 0), 1);
  return (
    <div>
      <div className="flex h-20 items-end gap-0.5">
        {points.map((p) => (
          <span
            key={p.statDate}
            className="flex-1 rounded-t bg-gold/60"
            style={{ height: Math.max(2, ((p.cost ?? 0) / maxCost) * 72) + 'px' }}
            title={
              p.statDate +
              ' · 消耗 ' +
              money(p.cost) +
              ' · ROI ' +
              (p.roi == null ? '—' : p.roi.toFixed(2)) +
              ' · 前 3 秒 ' +
              (p.rate3s == null ? '—' : p.rate3s.toFixed(1) + '%')
            }
          />
        ))}
      </div>
      <div className="mt-1 flex justify-between text-micro text-ink-mute">
        <span>{points[0]?.statDate}</span>
        <span>{points[points.length - 1]?.statDate}</span>
      </div>
    </div>
  );
}

function TagList({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map((t) => (
        <span key={t} className="rounded-full bg-panel-soft px-2 py-0.5 text-micro text-ink-soft">
          {t}
        </span>
      ))}
    </div>
  );
}

function ItemDetail({
  item,
  onOpenReport,
}: {
  item: ReviewItemOut;
  onOpenReport: () => void;
}) {
  const tags = item.tags ?? [];
  const hostTags = tags.filter((t) => t[0] === '口播').map((t) => t[1]);
  return (
    <div className="flex flex-col gap-4">
      {item.videoName ? (
        <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
          <div className="break-words text-sm font-medium text-ink">{item.videoName}</div>
          {item.itemId ? (
            <button
              type="button"
              onClick={onOpenReport}
              className="shrink-0 text-meta text-primary-deep underline underline-offset-2"
            >
              查看拆解报告
            </button>
          ) : null}
        </div>
      ) : null}
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-xs text-ink">
          {[item.cate2, item.cate3, item.authorName].filter(Boolean).join(' · ') || '未归属'}
        </span>
        <span className="text-micro text-ink-mute">
          {item.durationSec?.toFixed(0)} 秒 · {item.shotCount ?? 0} 镜 · {item.launchStatusText}
        </span>
        <span className="ml-auto font-mono text-xs tabular-nums text-ink">
          消耗 {money(item.cost)} · ROI {item.roi == null ? '—' : item.roi.toFixed(2)}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <TagList items={[...(item.formTags ?? []), ...(item.openTags ?? [])]} />
        <TagList items={hostTags} />
      </div>
      {item.hook5s ? (
        <p className="rounded-lg bg-panel-soft px-3 py-2 text-micro text-ink-soft">{item.hook5s}</p>
      ) : null}
      <div>
        <div className="mb-1.5 text-micro text-ink-mute">漏斗</div>
        <Funnel steps={item.funnel ?? []} />
      </div>
      <div>
        <div className="mb-1.5 text-micro text-ink-mute">段落结构</div>
        <Timeline duration={item.durationSec ?? 0} segments={item.segments ?? []} />
      </div>
      <div>
        <div className="mb-1.5 text-micro text-ink-mute">逐日消耗</div>
        <Daily points={item.daily ?? []} />
      </div>
    </div>
  );
}

function Overview({
  data,
  onPick,
}: {
  data: ReviewOverviewOut;
  onPick: (row: ReviewTermOut) => void;
}) {
  const pool = data.pool;
  const findings = data.findings ?? [];
  return (
    <div className="flex flex-col gap-3">
      <Panel className="flex flex-wrap items-center gap-x-6 gap-y-1 px-4 py-3 text-xs text-ink">
        <span>
          池子{' '}
          <span className="font-mono text-num tabular-nums">{num(pool.n)}</span> 条
        </span>
        <span>
          消耗 <span className="font-mono tabular-nums">{money(pool.cost)}</span>
        </span>
        <span className="text-micro text-ink-mute">
          {pool.startDate} ~ {pool.endDate} · 消耗 ≥ {money(pool.minCost)}
        </span>
      </Panel>
      {findings.length > 0 ? (
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
          {findings.map((row, i) => (
            <button
              type="button"
              key={i}
              onClick={() => onPick(row)}
              className="rounded-xl border border-line-soft bg-surface px-4 py-3 text-left transition-colors hover:border-gold-line"
            >
              <span className="text-micro text-ink-mute">
                {row.dimensionName} · {row.metricName}
              </span>
              <span className="mt-1 block text-sm font-medium text-ink">
                {row.term}{' '}
                <span className="font-mono tabular-nums">{liftText(row.lift)}</span>
              </span>
              <span className="mt-1 block text-micro text-ink-mute">
                {num(row.n)} 条 · {money(row.cost)} · 区间 {ciText(row)} · 一致{' '}
                {row.consistentSlices ?? 0}/{row.totalSlices ?? 0}
              </span>
            </button>
          ))}
        </div>
      ) : (
        <Panel className="px-4 py-6 text-xs text-ink-mute">
          当前区间没有统计上显著的结论。放宽最小消耗门槛或拉长区间再看。
        </Panel>
      )}
    </div>
  );
}

export default function ReviewPage() {
  const navigate = useNavigate();
  const initial = useMemo(() => defaultRange(), []);
  const [startDate, setStartDate] = useState(initial.startDate);
  const [endDate, setEndDate] = useState(initial.endDate);
  const [minCostInput, setMinCostInput] = useState(String(DEFAULT_MIN_COST));
  const [minCost, setMinCost] = useState(DEFAULT_MIN_COST);
  const [dim, setDim] = useState('');
  const [metric, setMetric] = useState('');
  const [term, setTerm] = useState('');
  const [itemId, setItemId] = useState('');
  const [refreshTick, setRefreshTick] = useState(0);

  const baseParams = useMemo(
    () => ({ startDate, endDate, minCost }),
    [startDate, endDate, minCost],
  );
  const overviewQ = useReviewOverview(baseParams);

  // 开始日期晚于结束日期时把另一端拉齐：不发必然 400 的请求，也不用把英文报错摆到页面上
  const changeStartDate = (value: string) => {
    if (!value) return;
    setStartDate(value);
    if (value > endDate) setEndDate(value);
  };
  const changeEndDate = (value: string) => {
    if (!value) return;
    setEndDate(value);
    if (value < startDate) setStartDate(value);
  };
  // 最小消耗只在失焦/回车时提交：逐字改会连发多次查询（清空≈0 元门槛时一次要 7 秒）
  const commitMinCost = () => {
    const raw = minCostInput.trim();
    const parsed = Number(raw);
    if (!raw || !Number.isFinite(parsed) || parsed < 0) {
      setMinCostInput(String(minCost));
      return;
    }
    const next = Math.floor(parsed);
    if (next !== minCost) setMinCost(next);
    setMinCostInput(String(next));
  };

  const alignment = useMemo(() => overviewQ.data?.alignment ?? [], [overviewQ.data]);
  const dimSpec = alignment.find((a) => a.key === dim) ?? alignment[0];
  const activeDim = dimSpec?.key ?? '';
  const dimMetrics = useMemo(() => sortMetrics(dimSpec?.metrics ?? []), [dimSpec]);
  const activeMetric =
    dimMetrics.find((m) => m.key === metric)?.key ?? dimMetrics[0]?.key ?? '';
  const activeMetricLabel = dimMetrics.find((m) => m.key === activeMetric)?.label ?? '';

  const dimParams = useMemo(
    () => ({
      dimension: activeDim,
      metric: activeMetric,
      startDate,
      endDate,
      minCost,
    }),
    [activeDim, activeMetric, startDate, endDate, minCost],
  );
  const dimQ = useReviewDimension(dimParams, Boolean(activeDim && activeMetric));

  // 区间/门槛变化后，原先选中的取值可能已不在结果里：收起残留的「xxx · 0 条」面板
  useEffect(() => {
    if (!term || dimQ.isLoading || dimQ.isFetching || dimQ.isError) return;
    const list = dimQ.data?.terms ?? [];
    if (!list.some((t) => t.term === term)) {
      setTerm('');
      setItemId('');
    }
  }, [term, dimQ.data, dimQ.isLoading, dimQ.isFetching, dimQ.isError]);

  // 点取值后成片列表出现在维度面板下方（常在首屏外）：滚过去，别让人以为点了没反应
  useEffect(() => {
    if (!term) return;
    document.getElementById('review-term-panel')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  }, [term]);

  const itemParams = useMemo(() => ({ startDate, endDate }), [startDate, endDate]);
  const itemQ = useReviewItem(itemId, itemParams, Boolean(itemId));

  const terms = useMemo(() => dimQ.data?.terms ?? [], [dimQ.data]);
  const bounds = useMemo(() => barBounds(terms), [terms]);
  const picked = terms.find((t) => t.term === term);
  const items = picked?.items ?? [];
  const experimentSource =
    picked && dimQ.data
      ? {
          dimension: dimQ.data.dimension,
          dimensionName: dimQ.data.dimensionName,
          term: picked.term,
          metric: dimQ.data.metric,
          metricName: dimQ.data.metricName,
          lift: picked.lift ?? null,
          items,
        }
      : null;

  const pickFinding = (row: ReviewTermOut) => {
    setDim(row.dimension ?? '');
    setMetric(row.metric ?? '');
    setTerm(row.term);
    setItemId('');
  };

  const refreshing = Boolean(overviewQ.isFetching || dimQ.isFetching || itemQ.isFetching);
  // 刷新要连维度行、单片诊断和实验台账一起刷，不能只刷顶部概览
  const refreshAll = () => {
    void overviewQ.refetch();
    if (activeDim && activeMetric) void dimQ.refetch();
    if (itemId) void itemQ.refetch();
    setRefreshTick((t) => t + 1);
  };

  return (
    <div className="flex flex-col gap-4 px-4 py-5 md:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-title text-ink">内容复盘</h1>
          <p className="text-meta text-ink-mute">
            按维度对比成片表现：百分比是该取值比样本平均高 / 低多少。点一个取值看具体成片，觉得值得试就点「新建建议」记下来去验证。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            aria-label="开始日期"
            value={startDate}
            onChange={(e) => changeStartDate(e.target.value)}
            className="h-9 rounded-lg border border-line-soft bg-surface px-2 text-xs text-ink"
          />
          <span className="text-ink-mute">—</span>
          <input
            type="date"
            aria-label="结束日期"
            value={endDate}
            onChange={(e) => changeEndDate(e.target.value)}
            className="h-9 rounded-lg border border-line-soft bg-surface px-2 text-xs text-ink"
          />
          <span className="text-xs text-ink-mute">最低消耗 ¥</span>
          <input
            type="number"
            aria-label="最小消耗"
            min={0}
            step={100}
            value={minCostInput}
            onChange={(e) => setMinCostInput(e.target.value)}
            onBlur={commitMinCost}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                commitMinCost();
                e.currentTarget.blur();
              }
            }}
            title="改完按回车或移开焦点生效"
            className="h-9 w-24 rounded-lg border border-line-soft bg-surface px-2 text-xs text-ink"
          />
          <Button size="sm" variant="secondary" loading={refreshing} onClick={refreshAll}>
            <RefreshCw className="h-3.5 w-3.5" />
            刷新
          </Button>
        </div>
      </div>

      <details className="rounded-lg border border-line-soft bg-panel px-4 py-2 text-meta text-ink-mute">
        <summary className="cursor-pointer select-none text-ink-soft">怎么看这页数据？</summary>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 leading-relaxed">
          <li>「池子」= 当前日期区间内、消耗达到最低门槛的全部成片；「基线」= 这些成片在该指标上的加权平均（平均线，不是最好的那条）。</li>
          <li>百分比是相对基线的差：+9.9% = 该取值比样本平均高 9.9%。</li>
          <li>区间是 95% 置信区间：不跨 1.00 才算稳定。图上圆点绿色 = 稳定高于基线，红色 = 稳定低于基线，灰色 = 样本不足或区间跨 1。</li>
          <li>一致 5/5 = 按周拆开看，5 周里 5 周方向一致。</li>
          <li>「（无取值）」= 这批成片在这个维度上没有标注（没打这个标签，或没有该阶段的段落）；这类行与样本不足的行只供参考，别当结论用。</li>
        </ul>
      </details>

      {overviewQ.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : overviewQ.isError ? (
        <ErrorState
          title="内容复盘加载失败"
          error={overviewQ.error}
          onRetry={() => void overviewQ.refetch()}
        />
      ) : overviewQ.data ? (
        <Overview data={overviewQ.data} onPick={pickFinding} />
      ) : null}

      {alignment.length > 0 ? (
        <Panel className="flex flex-col gap-2 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <Select
              aria-label="维度"
              value={activeDim}
              onChange={(e) => {
                const nextKey = e.target.value;
                const nextSpec = alignment.find((a) => a.key === nextKey);
                setDim(nextKey);
                // 新维度允许当前指标就沿用；不允许才退回它自己排在最前的指标
                if (!(nextSpec?.metrics ?? []).some((m) => m.key === activeMetric)) {
                  setMetric('');
                }
                setTerm('');
                setItemId('');
              }}
              options={alignment.map((a) => ({ value: a.key, label: a.name }))}
            />
            <Select
              aria-label="指标"
              value={activeMetric}
              onChange={(e) => {
                setMetric(e.target.value);
                setTerm('');
                setItemId('');
              }}
              options={dimMetrics.map((m) => ({ value: m.key, label: m.label }))}
            />
            {dimQ.data ? (
              <span className="text-micro text-ink-mute">
                池子 {num(dimQ.data.poolN)} 条 · 基线{' '}
                {metricText(dimQ.data.metric, dimQ.data.base)}
              </span>
            ) : null}
          </div>
          {dimQ.isLoading ? (
            <Skeleton className="h-40 w-full" />
          ) : dimQ.isError ? (
            <ErrorState
              title="维度数据加载失败"
              error={dimQ.error}
              onRetry={() => void dimQ.refetch()}
            />
          ) : terms.length === 0 ? (
            <p className="px-2 py-6 text-xs text-ink-mute">这个维度在当前区间没有可用取值。</p>
          ) : (
            <div className="flex flex-col">
              {terms.map((row) => (
                <LiftRow
                  key={row.term}
                  row={row}
                  bounds={bounds}
                  active={row.term === term}
                  onPick={() => {
                    setTerm(row.term);
                    setItemId('');
                  }}
                />
              ))}
            </div>
          )}
        </Panel>
      ) : null}

      {term ? (
        <div id="review-term-panel" className="grid scroll-mt-4 gap-4 xl:grid-cols-[280px_1fr]">
          <Panel className="flex max-h-[520px] flex-col gap-1 overflow-y-auto p-3">
            <div className="shrink-0 px-1 pb-1 text-micro text-ink-mute">
              {term} · {items.length} 条
            </div>
            {items.map((it) => (
              <button
                type="button"
                key={it.id}
                onClick={() => setItemId(it.id)}
                className={
                  'shrink-0 truncate rounded-lg px-2 py-1.5 text-left text-micro text-ink-soft transition-colors hover:bg-panel-soft ' +
                  (it.id === itemId ? 'bg-panel-soft text-ink' : '')
                }
                title={it.name}
              >
                {it.name}
              </button>
            ))}
          </Panel>
          <Panel className="p-4">
            {!itemId ? (
              <p className="py-6 text-xs text-ink-mute">从左侧选一条成片看单片诊断。</p>
            ) : itemQ.isLoading ? (
              <Skeleton className="h-64 w-full" />
            ) : itemQ.isError ? (
              <ErrorState
                title="单片诊断加载失败"
                error={itemQ.error}
                onRetry={() => void itemQ.refetch()}
              />
            ) : itemQ.data ? (
              <ItemDetail
                item={itemQ.data}
                onOpenReport={() =>
                  navigate(
                    '/teardown/items/' +
                      encodeURIComponent(itemQ.data?.itemId ?? '') +
                      '?report=' +
                      encodeURIComponent(itemQ.data?.reportId ?? ''),
                  )
                }
              />
            ) : null}
          </Panel>
        </div>
      ) : null}

      <ExperimentPanel
        startDate={startDate}
        endDate={endDate}
        source={experimentSource}
        refreshTick={refreshTick}
      />

      <p className="text-micro text-ink-mute">
        {activeMetricLabel ? '当前指标：' + activeMetricLabel + ' · ' : ''}
        结论只保留置信区间不含 1.0 的组合；同一条成片会命中多个取值，格子之间重叠、不可相加。
      </p>
    </div>
  );
}
