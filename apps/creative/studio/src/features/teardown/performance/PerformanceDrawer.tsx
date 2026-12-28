import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { ArrowLeft, X } from 'lucide-react';
import { Button, ErrorState, Notice, Skeleton } from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import type {
  TeardownPerformanceShotOut,
  TeardownPerformanceStatsOut,
} from '@/shared/api/schema';
import { movieFromItem, movieFromOutlook, type MovieRowData } from './performanceMovie';
import {
  useCreatePerformanceReview,
  usePerformanceGroupDetail,
  usePerformanceItem,
  usePerformanceMethodology,
  usePerformancePivotCell,
  usePerformanceReviews,
} from '@app/entities/teardown/api/teardown.queries';
import { DIMENSIONS, OWNER_LABELS, cash, fmt, pct, sec, verdict } from './performanceFormat';
import type { Basis, DrawerView } from './drawerTypes';

const UNKNOWN_SET = new Set(['待确认', '其他卖点', '未标卖点', '其他口播', '无口播记录']);
const RANGE_LABELS: Record<string, string> = {
  all: '全片',
  first: '首镜',
  last: '末镜',
  head3: '前 3 秒',
  opening: '开头',
  middle: '中段',
  ending: '结尾',
  custom: '自定秒数',
};

/* ------------------------------------------------------------------ 共用展示 */

export function Chain({ frame }: { frame?: string[] }) {
  const parts = (frame ?? []).filter(Boolean);
  if (!parts.length) return null;
  return (
    <span className="flex flex-wrap items-center gap-1.5 text-meta">
      {parts.map((f, i) => (
        <span key={i} className="inline-flex items-center gap-1.5">
          {i > 0 && <span className="text-ink-mute">→</span>}
          <span className="rounded-xs border border-line bg-panel-soft px-2 py-1 font-medium text-ink-soft">{f}</span>
        </span>
      ))}
    </span>
  );
}

export function Cards({ items }: { items: [string, string][] }) {
  return (
    <div className="grid grid-cols-3 gap-2.5">
      {items.map(([k, v]) => (
        <div key={k} className="rounded-lg border border-line-soft bg-panel-soft/50 px-3.5 py-3">
          <span className="block text-meta text-ink-mute">{k}</span>
          <b className="mt-1 block break-words font-mono text-base font-semibold tabular-nums text-ink">{v}</b>
        </div>
      ))}
    </div>
  );
}

export function MovieRow({
  item,
  onClick,
  showCtr = false,
}: {
  item: MovieRowData;
  onClick: () => void;
  showCtr?: boolean;
}) {
  const meta = [
    item.product || '未关联产品',
    OWNER_LABELS[item.owner ?? 'unknown'] ?? '待确认',
    item.brand,
    '编号 ' + item.n,
    sec(item.dur),
    (item.shotCount ?? 0) + ' 镜头',
    item.duplicate ? '重复文件待复核' : '',
  ]
    .filter(Boolean)
    .join(' · ');
  return (
    <button
      type="button"
      onClick={onClick}
      className={
        'grid w-full items-center gap-3 border-t border-line-soft py-3 text-left transition-colors hover:bg-panel-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ' +
        (showCtr
          ? 'grid-cols-[54px_minmax(0,1fr)_100px_90px_100px] gap-4'
          : 'grid-cols-[54px_minmax(0,1fr)_92px_85px]')
      }
    >
      {item.images?.[0] ? (
        <img
          src={item.images[0]}
          alt={'编号 ' + item.n + ' 封面'}
          loading="lazy"
          decoding="async"
          className="h-[62px] w-[52px] rounded object-cover"
        />
      ) : (
        <span className="block h-[62px] w-[52px] rounded bg-panel-soft" />
      )}
      <span className="min-w-0">
        <strong className="block truncate text-xs font-semibold text-ink">{item.title || '未命名素材'}</strong>
        <span className="mt-1 block truncate text-meta text-ink-mute">{meta}</span>
        <span className="mt-1.5 block">
          <Chain frame={item.frame} />
        </span>
      </span>
      <span className="text-right">
        <b className="block font-mono text-xs tabular-nums text-ink">{cash(item.cost)}</b>
        <span className="text-meta text-ink-mute">消耗</span>
      </span>
      {showCtr && (
        <span className="text-right">
          <b className="block font-mono text-xs tabular-nums text-ink-soft">{pct(item.clicks, item.shows, 2)}</b>
          <span className="text-meta text-ink-mute">点击率</span>
        </span>
      )}
      <span className="text-right">
        <b className={'block font-mono text-xs tabular-nums ' + (item.status === 'pass' ? 'text-ok' : 'text-ink-mute')}>
          {fmt(item.roi, 3)}
        </b>
        <span className="text-meta text-ink-mute">{verdict(item.status)} · ROI</span>
      </span>
    </button>
  );
}

function statsFacts(
  stats: TeardownPerformanceStatsOut | undefined,
  events?: number,
  length?: number,
): [string, string][] {
  const s = stats ?? {};
  return [
    ['达标消耗', cash(s.qualified)],
    ['单片达标率', s.hit == null ? '—' : fmt(s.hit * 100, 1) + '%'],
    ['整组 ROI', fmt(s.all, 3)],
    ['去头部达标消耗', cash(s.after)],
    ['去头部 ROI', fmt(s.trim, 3)],
    ['达标最大单片占比', s.ratio == null ? '—' : fmt(s.ratio * 100, 1) + '%'],
    ['单片消耗中位数', cash(s.median)],
    ['整组点击率', s.ctr == null ? '—' : fmt(s.ctr * 100, 2) + '%'],
    ['整组净成交 ROI', fmt(s.net, 3)],
    ['命中镜头', (events ?? 0) + ' 镜'],
    ['命中镜长', fmt(length, 1) + ' 秒'],
  ];
}

function PairList({ rows }: { rows: [string, string][] }) {
  return (
    <div className="flex flex-col">
      {rows.map(([k, v]) => (
        <div key={k} className="flex items-center justify-between gap-2 border-b border-line-soft py-2.5 text-xs">
          <span className="text-ink-mute">{k}</span>
          <b className="text-right font-mono tabular-nums text-ink">{v}</b>
        </div>
      ))}
    </div>
  );
}

function ExpandableLine({ label, text }: { label: string; text?: string }) {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  const long = text.length > 38;
  return (
    <p className="mt-1 text-meta text-ink-soft">
      {label}：<span className={open ? '' : 'line-clamp-1'}>{text}</span>
      {long && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="ml-1 text-gold-deep hover:underline"
        >
          {open ? '收起' : '展开'}
        </button>
      )}
    </p>
  );
}

function FactsGrid({ facts }: { facts: [string, string][] }) {
  return (
    <div className="my-3 grid grid-cols-2 gap-x-4 gap-y-2.5 sm:grid-cols-3">
      {facts.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <span className="block text-meta text-ink-mute">{k}</span>
          <b className="block break-words font-mono text-sm tabular-nums text-ink">{v}</b>
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：分子/组内素材 */

function GroupView({
  view,
  openView,
}: {
  view: Extract<DrawerView, { type: 'group' }>;
  openView: (v: DrawerView) => void;
}) {
  const q = usePerformanceGroupDetail({ ...view.params, key: view.key }, true);
  const [mode, setMode] = useState<'all' | 'pass' | 'fail'>('all');
  const stats = q.data?.stats;
  const items = q.data?.items ?? [];
  const top = items[0];
  const shown = items.filter((it) => mode === 'all' || it.status === mode);
  const passCount = items.filter((it) => it.status === 'pass').length;
  const failCount = items.filter((it) => it.status === 'fail').length;
  return (
    <div className="flex flex-col gap-4">
      {q.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : q.isError ? (
        <ErrorState title="分组明细加载失败" error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          <Chain frame={top?.frame ?? view.frame} />
          <Cards
            items={[
              ['达标消耗', cash(stats?.qualified)],
              ['达标 / 有效', stats?.valid ? (stats?.hits ?? 0) + ' / ' + stats.valid : '—'],
              ['整组 ROI', fmt(stats?.all, 3)],
            ]}
          />
          <p className="text-xs leading-relaxed text-ink-soft">
            {view.basisLabel} ROI 底线为 {fmt(view.threshold, 2)}。
            {!stats?.valid
              ? '暂无投放数据。'
              : (stats.valid ?? 0) > 1 && top
                ? '去掉消耗最高的编号 ' + top.n + '，整组 ROI 从 ' + fmt(stats.all, 3) + ' 变为 ' + fmt(stats.trim, 3) + '。'
                : '仅有一条素材，暂不能判断可复用性。'}
          </p>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-ink">回看原片</h3>
            <div className="flex gap-1 rounded-lg border border-line bg-panel-soft/50 p-0.5">
              {(
                [
                  ['all', '全部 ' + items.length],
                  ['pass', '达标 ' + passCount],
                  ['fail', '未达标 ' + failCount],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setMode(key)}
                  className={
                    'rounded-md px-2.5 py-1 text-meta transition-colors ' +
                    (mode === key ? 'bg-primary text-white' : 'text-ink-mute hover:text-ink')
                  }
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <div className="flex flex-col">
            {shown.map((it) => (
              <MovieRow
                key={it.id}
                item={movieFromItem(it)}
                onClick={() =>
                  openView({
                    type: 'clip',
                    itemId: it.id,
                    n: it.n,
                    initialItem: it,
                    basis: view.basis,
                    basisLabel: view.basisLabel,
                    threshold: view.threshold,
                  })
                }
              />
            ))}
            {items.length === 0 && <p className="py-6 text-center text-xs text-ink-mute">该组当前没有素材。</p>}
          </div>
        </>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：原片复盘 */

function ClipView({
  view,
  openView,
}: {
  view: Extract<DrawerView, { type: 'clip' }>;
  openView: (v: DrawerView) => void;
}) {
  const q = usePerformanceItem(
    { itemId: view.itemId, threshold: view.threshold, basis: view.basis },
    !view.initialItem,
  );
  const item = view.initialItem ?? q.data;
  const shots = useMemo(() => item?.shots ?? [], [item]);
  const [active, setActive] = useState(0);
  const [videoError, setVideoError] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);

  const initialIndex = useMemo(() => {
    if (!shots.length) return 0;
    if (view.startSec != null) {
      const idx = shots.findIndex(
        (s) => (s.startSec ?? 0) <= (view.startSec ?? 0) && (view.startSec ?? 0) < (s.endSec ?? Number.POSITIVE_INFINITY),
      );
      if (idx >= 0) return idx;
    }
    return 0;
  }, [shots, view.startSec]);

  useEffect(() => {
    setActive(initialIndex);
    setVideoError(false);
  }, [item?.id, initialIndex]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !item || !item.playbackUrl) return;
    const start = view.startSec ?? shots[initialIndex]?.startSec ?? 0;
    const seek = () => {
      try {
        video.currentTime = start;
      } catch {
        /* ignore */
      }
      void video.play().catch(() => undefined);
    };
    if (video.readyState >= 1) seek();
    else video.addEventListener('loadedmetadata', seek, { once: true });
    return () => video.removeEventListener('loadedmetadata', seek);
  }, [item, shots, initialIndex, view.startSec]);

  const playShot = (idx: number) => {
    setActive(idx);
    const video = videoRef.current;
    if (!video || videoError) return;
    video.currentTime = shots[idx]?.startSec ?? 0;
    void video.play().catch(() => undefined);
  };

  const onTime = () => {
    const video = videoRef.current;
    if (!video) return;
    const t = video.currentTime + 0.001;
    let idx = 0;
    for (let i = 0; i < shots.length; i += 1) {
      if ((shots[i].startSec ?? 0) <= t) idx = i;
    }
    if (idx !== active) setActive(idx);
  };

  const groups = useMemo(() => {
    const out: { segment: string; start: number; items: { shot: TeardownPerformanceShotOut; idx: number }[] }[] = [];
    shots.forEach((shot, idx) => {
      const seg = shot.segment || '待分段';
      const last = out[out.length - 1];
      if (!last || last.segment !== seg) {
        out.push({ segment: seg, start: shot.startSec ?? 0, items: [{ shot, idx }] });
      } else {
        last.items.push({ shot, idx });
      }
    });
    return out;
  }, [shots]);

  if (!view.initialItem && q.isLoading) return <Skeleton className="h-64 w-full" />;
  if (!view.initialItem && q.isError)
    return <ErrorState title="原片数据加载失败" error={q.error} onRetry={() => void q.refetch()} />;
  if (!item) return <p className="text-xs text-ink-mute">素材不存在或拆解尚未完成。</p>;

  const shot = shots[active];
  const netRoi = item.net != null && item.cost ? item.net / item.cost : null;
  return (
    <div className="flex flex-col gap-3">
      <div>
        <h3 className="break-words text-sm font-semibold text-ink">{item.title || '未命名素材'}</h3>
        <p className="mt-1 text-meta text-ink-mute">
          素材 ID {item.vid || '—'} · {sec(item.dur)} · {shots.length} 镜头
        </p>
        <div className="mt-2">
          <Chain frame={item.frame} />
        </div>
      </div>
      <Cards
        items={[
          ['整体消耗', cash(item.cost)],
          [view.basisLabel + ' ROI · ' + verdict(item.status), fmt(item.roi, 4)],
          ['点击率', pct(item.clicks, item.shows, 2)],
        ]}
      />
      <div className="sticky top-0 z-[1] -mx-1 flex flex-col gap-2 bg-panel px-1 pb-2">
        {item.playbackUrl ? (
          <video
            ref={videoRef}
            controls
            muted
            playsInline
            preload="metadata"
            poster={shots[initialIndex]?.keyframeUrl || item.images?.[0] || undefined}
            src={item.playbackUrl}
            onTimeUpdate={onTime}
            onError={() => setVideoError(true)}
            className="max-h-[42vh] w-full rounded-lg bg-black object-contain"
          />
        ) : (
          <Notice tone="warning">原片地址未就绪；分镜与元素仍可查看。</Notice>
        )}
        {videoError && <Notice tone="warning">原片未加载，请刷新以更新播放链接。分镜和口播仍可查看。</Notice>}
        <div className="rounded-lg border border-line-soft bg-panel-soft/50 p-3 text-xs">
          {shot ? (
            <>
              <b className="block text-gold-deep">
                镜头 {shot.index} {sec(shot.startSec)} – {sec(shot.endSec)} {shot.segment || '待标注'}
              </b>
              <ExpandableLine label="卖点" text={shot.sellingPoint || '未标注'} />
              <ExpandableLine label="口播" text={shot.line || '该镜头无转写'} />
              <button
                type="button"
                className="mt-2 text-meta text-gold-deep hover:underline"
                disabled={!shot.version}
                onClick={() =>
                  openView({
                    type: 'editor',
                    target: {
                      reportId: item.reportId,
                      shotIndex: shot.index,
                      version: shot.version ?? '',
                      initialValues: shot.values ?? [],
                      baseValues: shot.base ?? [],
                      context: {
                        imageUrl: shot.keyframeUrl,
                        title: '编号 ' + item.n + ' · ' + (item.title || '未命名'),
                        line: shot.line,
                        sellingPoint: shot.sellingPoint,
                        caption: shot.caption,
                        timeRange: sec(shot.startSec) + '–' + sec(shot.endSec),
                      },
                    },
                  })
                }
              >
                复核镜头 {shot.index} 的元素 ›
              </button>
            </>
          ) : (
            <span className="text-ink-mute">没有镜头数据。</span>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">逐镜头回看</h3>
        <span className="text-meta text-ink-mute">点标签跳播 · AI 标注待核对</span>
      </div>
      <div>
        {groups.map((g, gi) => (
          <div key={gi}>
            <div className="mt-2 text-xs font-semibold text-ink">
              {g.segment}
              <small className="ml-1.5 font-normal text-ink-mute">{sec(g.start)} 起</small>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {g.items.map(({ shot: s, idx }) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => playShot(idx)}
                  className={
                    'rounded-md border px-2.5 py-1.5 text-left text-meta transition-colors ' +
                    (idx === active
                      ? 'border-gold bg-gold/10 text-gold-deep'
                      : 'border-line-soft bg-panel-soft/40 text-ink-soft hover:border-gold')
                  }
                >
                  <span className="block">
                    {s.index} · {(s.functionTags ?? [])[0] || '待标注'}
                  </span>
                  <small className="block text-ink-mute">
                    {sec(s.startSec)} – {sec(s.endSec)}
                  </small>
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
      <Cards
        items={[
          ['整体成交金额', cash(item.pay)],
          ['净成交金额', cash(item.net)],
          ['成交订单', fmt(item.orders, 0)],
          ['展现', fmt(item.shows, 0)],
          ['点击', fmt(item.clicks, 0)],
          ['净成交 ROI', fmt(netRoi, 3)],
        ]}
      />
      <a
        href={'/teardown/items/' + item.id + (item.reportId ? '?report=' + encodeURIComponent(item.reportId) : '')}
        target="_blank"
        rel="noopener noreferrer"
        className="self-start text-meta text-gold-deep hover:underline"
      >
        查看完整拆解与标签 ↗
      </a>
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：逐镜查看 */

function ElementProofRow({
  hit,
  shot,
  view,
  openView,
}: {
  hit: { itemId: string; reportId: string; n: number; title?: string };
  shot: TeardownPerformanceShotOut;
  view: Extract<DrawerView, { type: 'element' }>;
  openView: (v: DrawerView) => void;
}) {
  const vals = Array.isArray(shot.values) ? shot.values : [];
  const tags: string[] = [];
  const take = (idx: number, target: string) => {
    const raw = vals[idx];
    if (Array.isArray(raw)) {
      if (raw.some((v) => String(v) === target) && !tags.includes(target)) tags.push(target);
    } else if (String(raw ?? '') === target && !tags.includes(target)) {
      tags.push(target);
    }
  };
  take(view.rowDim, view.cell.r);
  if (view.colDim !== view.rowDim || view.cell.c !== view.cell.r) take(view.colDim, view.cell.c);
  if (!tags.length) tags.push(view.cell.r, view.cell.c);
  return (
    <div className="mt-3 grid grid-cols-[85px_minmax(0,1fr)] items-start gap-3.5 text-meta">
      <button
        type="button"
        onClick={() =>
          openView({
            type: 'clip',
            itemId: hit.itemId,
            n: hit.n,
            startSec: shot.startSec,
            basis: view.basis,
            basisLabel: view.basisLabel,
            threshold: view.threshold,
          })
        }
        className="relative overflow-hidden rounded-md border border-line-soft bg-panel-soft text-left transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
      >
        {shot.keyframeUrl ? (
          <img
            src={shot.keyframeUrl}
            alt={'编号 ' + hit.n + ' 镜头 ' + shot.index + ' 关键帧'}
            loading="lazy"
            decoding="async"
            className="aspect-[4/5] w-full object-cover"
          />
        ) : (
          <span className="block aspect-[4/5] w-full bg-panel-soft" />
        )}
        <span className="absolute bottom-6 left-1 rounded bg-black/60 px-1 py-0.5 text-[10px] text-white">
          ▶ {sec(shot.startSec)}
        </span>
        <span className="block truncate px-1 py-1 text-center text-[11px] text-ink-mute">镜头 {shot.index}</span>
      </button>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="flex flex-wrap gap-1">
            {tags.map((t) => (
              <span key={t} className="rounded-xs border border-line bg-panel-soft px-1.5 py-0.5 font-medium text-ink-soft">
                {t}
              </span>
            ))}
          </span>
          <button
            type="button"
            className="shrink-0 text-meta text-gold-deep hover:underline"
            disabled={!shot.version}
            onClick={() =>
              openView({
                type: 'editor',
                target: {
                  reportId: hit.reportId,
                  shotIndex: shot.index,
                  version: shot.version ?? '',
                  initialValues: shot.values ?? [],
                  baseValues: shot.base ?? [],
                  context: {
                    imageUrl: shot.keyframeUrl,
                    title: '编号 ' + hit.n + ' · ' + (hit.title || '未命名'),
                    line: shot.line,
                    sellingPoint: shot.sellingPoint,
                    caption: shot.caption,
                    timeRange: sec(shot.startSec) + '–' + sec(shot.endSec),
                  },
                },
              })
            }
          >
            {shot.reviewed ? '已复核 · 修改' : '复核元素'}
          </button>
        </div>
        <p className="mt-1 text-ink-mute">
          {sec(shot.startSec)}–{sec(shot.endSec)} · {shot.segment || '待标注'} ·{' '}
          {(shot.functionTags ?? []).join(' / ') || '待标注'}
        </p>
        <ExpandableLine label="卖点" text={shot.sellingPoint || '未标注'} />
        <ExpandableLine label="口播" text={shot.line || '无对应转写'} />
      </div>
    </div>
  );
}

function ElementView({
  view,
  openView,
}: {
  view: Extract<DrawerView, { type: 'element' }>;
  openView: (v: DrawerView) => void;
}) {
  const q = usePerformancePivotCell({ ...view.params, row: view.cell.r, col: view.cell.c }, true);
  const [filter, setFilter] = useState<'all' | 'pass' | 'fail'>('all');
  const [visible, setVisible] = useState(15);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const hits = q.data?.items ?? [];
  const filtered = hits.filter((h) => filter === 'all' || h.status === filter);
  const shown = filtered.slice(0, visible);
  const hasMore = visible < filtered.length;
  const range = String(view.params.range ?? 'all');
  const mode = String(view.params.mode ?? 'shot');

  useEffect(() => {
    setVisible(15);
  }, [view.cell.r, view.cell.c, filter]);

  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || !hasMore) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          setVisible((v) => Math.min(filtered.length, v + 15));
        }
      },
      { rootMargin: '240px' },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [hasMore, filtered.length, visible]);

  const passCount = hits.filter((h) => h.status === 'pass').length;
  const failCount = hits.filter((h) => h.status === 'fail').length;
  const header =
    view.basisLabel +
    ' ROI ≥ ' +
    fmt(view.threshold, 2) +
    ' · ' +
    (RANGE_LABELS[range] ?? range) +
    ' · ' +
    (mode === 'video' ? '同片出现' : '同镜出现');

  return (
    <div className="flex flex-col gap-3">
      {q.isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : q.isError ? (
        <ErrorState title="明细加载失败" error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          <p className="text-meta text-ink-mute">
            {header} · {q.data?.metrics?.count ?? 0} 条素材 · {q.data?.events ?? 0} 镜
          </p>
          <FactsGrid facts={statsFacts(q.data?.metrics, q.data?.events, q.data?.length)} />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-ink">命中证据</h3>
            <div className="flex gap-1 rounded-lg border border-line bg-panel-soft/50 p-0.5">
              {(
                [
                  ['all', '全部 ' + hits.length],
                  ['pass', '达标 ' + passCount],
                  ['fail', '未达标 ' + failCount],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setFilter(key)}
                  className={
                    'rounded-md px-2.5 py-1 text-meta transition-colors ' +
                    (filter === key ? 'bg-primary text-white' : 'text-ink-mute hover:text-ink')
                  }
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          {filtered.length === 0 ? (
            <p className="py-6 text-center text-xs text-ink-mute">没有该状态的素材。</p>
          ) : (
            shown.map((hit) => {
              const shots = hit.shots ?? [];
              const first = shots[0];
              const len = shots.reduce(
                (n, s) => n + Math.max(0, (s.endSec ?? 0) - (s.startSec ?? 0)),
                0,
              );
              return (
                <article key={hit.itemId} className="border-t border-line-soft pt-3.5">
                  <h3 className="flex flex-wrap items-baseline gap-2 text-xs font-semibold text-ink">
                    编号 {hit.n}
                    <span className="font-mono font-medium text-ink-soft">{cash(hit.cost)}</span>
                    <span
                      className={
                        'font-mono font-medium ' + (hit.status === 'pass' ? 'text-ok' : 'text-ink-mute')
                      }
                    >
                      ROI {fmt(hit.roi, 4)} · {verdict(hit.status)}
                    </span>
                  </h3>
                  <p className="mt-1 text-meta text-ink-mute">
                    {hit.title || '未命名'} · 首次命中 {sec(first?.startSec)} · {shots.length} 镜 · 镜长{' '}
                    {fmt(len, 1)}s
                  </p>
                  {shots.map((shot) => (
                    <ElementProofRow
                      key={shot.index}
                      hit={hit}
                      shot={shot}
                      view={view}
                      openView={openView}
                    />
                  ))}
                </article>
              );
            })
          )}
          {hasMore && <div ref={sentinelRef} className="h-4" />}
        </>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：复核元素 */

function normalizeValues(values: unknown[] | undefined, count: number): (string | string[])[] {
  const out: (string | string[])[] = [];
  for (let i = 0; i < count; i += 1) {
    const raw = values?.[i];
    if (Array.isArray(raw)) out.push(raw.map(String));
    else out.push(typeof raw === 'string' ? raw : '');
  }
  return out;
}

function valuesText(values: unknown[] | undefined): string {
  return (values ?? [])
    .map((v) => (Array.isArray(v) ? v.join('、') : String(v ?? '')))
    .filter(Boolean)
    .join(' / ');
}

function EditorView({
  view,
  terms,
  canManage,
  closeAll,
}: {
  view: Extract<DrawerView, { type: 'editor' }>;
  terms: string[][];
  canManage: boolean;
  closeAll: () => void;
}) {
  const target = view.target;
  const count = DIMENSIONS.length;
  const [values, setValues] = useState<(string | string[])[]>([]);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const historyQ = usePerformanceReviews({
    reportId: target.reportId,
    shotIndex: target.shotIndex,
    version: target.version,
  });
  const create = useCreatePerformanceReview();

  useEffect(() => {
    setValues(normalizeValues(target.initialValues ?? target.baseValues, count));
    setNote('');
    setError('');
  }, [target, count]);

  const history = useMemo(
    () => (historyQ.data?.items ?? []).filter((h) => (h.elementVersion ?? '') === target.version),
    [historyQ.data, target.version],
  );
  const latestRev = useMemo(() => history.reduce((max, h) => Math.max(max, h.rev), 0), [history]);

  const toggleMulti = (dim: number, value: string) => {
    if (!canManage) return;
    const current = Array.isArray(values[dim]) ? [...(values[dim] as string[])] : [];
    let next: string[];
    if (current.includes(value)) {
      if (current.length <= 1) {
        setError('卖点 / 口播至少保留一项');
        return;
      }
      next = current.filter((v) => v !== value);
    } else if (UNKNOWN_SET.has(value)) {
      next = [value];
    } else if (current.some((v) => UNKNOWN_SET.has(v))) {
      next = [value];
    } else {
      next = [...current, value];
    }
    setError('');
    setValues((prev) => prev.map((v, i) => (i === dim ? next : v)));
  };

  const save = () => {
    setError('');
    if (!canManage) return;
    create.mutate(
      {
        reportId: target.reportId,
        shotIndex: target.shotIndex,
        version: target.version,
        rev: latestRev,
        values,
        note: note.trim(),
      },
      {
        onSuccess: () => {
          toast('元素复核已保存（第 ' + (latestRev + 1) + ' 版）', 'success');
          closeAll();
        },
        onError: (e) => {
          setError(e instanceof Error ? e.message : '复核保存失败');
          void historyQ.refetch();
        },
      },
    );
  };

  const ctx = target.context;
  return (
    <div className="flex flex-col gap-4">
      {ctx && (
        <div className="grid grid-cols-[85px_minmax(0,1fr)] items-start gap-3.5 text-meta">
          {ctx.imageUrl ? (
            <img
              src={ctx.imageUrl}
              alt={'镜头 ' + target.shotIndex + ' 复核上下文关键帧'}
              className="aspect-[4/5] w-full rounded-md object-cover"
            />
          ) : (
            <span className="block aspect-[4/5] w-full rounded-md bg-panel-soft" />
          )}
          <div className="min-w-0">
            <b className="block text-xs text-ink">{ctx.title || '镜头 ' + target.shotIndex}</b>
            <p className="mt-1 text-ink-mute">
              {ctx.timeRange || '镜头 ' + target.shotIndex}
            </p>
            <ExpandableLine label="卖点" text={ctx.sellingPoint} />
            <ExpandableLine label="口播" text={ctx.line} />
            <ExpandableLine label="画面文字" text={ctx.caption} />
          </div>
        </div>
      )}
      <p className="text-meta text-ink-mute">仅修改看板元素值，不改报告正文。</p>
      {historyQ.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        <div className="flex flex-col">
          {DIMENSIONS.map((name, dim) => {
            const choices = terms[dim] ?? [];
            const multi = dim === 3 || dim === 4;
            const value = values[dim];
            const currentList = Array.isArray(value) ? value : [];
            const currentSingle = typeof value === 'string' ? value : '';
            const singleChoices =
              choices.includes(currentSingle) || !currentSingle ? choices : [currentSingle, ...choices];
            return (
              <div
                key={name}
                className="grid grid-cols-[65px_minmax(0,1fr)] items-start gap-2.5 border-b border-line-soft py-3"
              >
                <b className="text-xs leading-7 text-ink">{name}</b>
                {multi ? (
                  <div className="flex flex-wrap gap-1.5">
                    {choices.map((choice) => {
                      const active = currentList.includes(choice);
                      return (
                        <button
                          key={choice}
                          type="button"
                          disabled={!canManage}
                          aria-pressed={active}
                          onClick={() => toggleMulti(dim, choice)}
                          className={
                            'rounded-md border px-2 py-1 text-meta transition-colors disabled:cursor-not-allowed ' +
                            (active
                              ? 'border-gold bg-gold/15 text-gold-deep'
                              : 'border-line bg-panel-soft/40 text-ink-soft hover:border-gold')
                          }
                        >
                          {choice}
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {singleChoices.map((choice) => {
                      const active = currentSingle === choice;
                      return (
                        <button
                          key={choice}
                          type="button"
                          disabled={!canManage}
                          aria-pressed={active}
                          onClick={() => {
                            if (!canManage) return;
                            setValues((prev) => prev.map((v, i) => (i === dim ? choice : v)));
                            setError('');
                          }}
                          className={
                            'rounded-md border px-2 py-1 text-meta transition-colors disabled:cursor-not-allowed ' +
                            (active
                              ? 'border-gold bg-gold/15 text-gold-deep'
                              : 'border-line bg-panel-soft/40 text-ink-soft hover:border-gold')
                          }
                        >
                          {choice}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
      <div>
        <span className="text-meta text-ink-mute">复核备注（选填）</span>
        <input
          aria-label="复核备注（选填）"
          value={note}
          disabled={!canManage}
          onChange={(e) => setNote(e.target.value)}
          maxLength={300}
          placeholder="例如：人工核对为商品为主"
          className="mt-1 h-9 w-full rounded-lg border border-line bg-panel px-3 text-xs text-ink focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/70"
        />
      </div>
      <details className="rounded-lg border border-line-soft">
        <summary className="cursor-pointer border-b border-line-soft bg-panel-soft/40 px-3 py-2 text-meta font-medium text-ink-mute">
          复核记录 · {history.length} 次
        </summary>
        <div className="flex max-h-40 flex-col gap-1 overflow-y-auto p-2.5">
          <p className="text-meta text-ink-mute">初始 {valuesText(target.baseValues)}</p>
          {history.length === 0 ? (
            <p className="text-meta text-ink-mute">还没有复核记录。</p>
          ) : (
            history.map((h) => (
              <div key={h.rev} className="text-meta text-ink-soft">
                <span className="font-mono text-gold-deep">第 {h.rev} 版</span>
                {' · '}
                {new Date(h.createdAt).toLocaleString('zh-CN')}
                {h.note ? ' · ' + h.note : ''}
                <div className="mt-0.5 text-ink-mute">{valuesText(h.values)}</div>
              </div>
            ))
          )}
        </div>
      </details>
      {!canManage && <Notice tone="info">只读成员可查看复核历史，复核需要管理权限（teardown:manage）。</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-soft pt-3">
        <button
          type="button"
          disabled={!canManage}
          onClick={() => {
            setValues(normalizeValues(target.baseValues, count));
            setError('');
          }}
          className="mr-auto text-meta text-gold-deep hover:underline disabled:cursor-default disabled:text-ink-mute disabled:no-underline"
        >
          填入初始标注
        </button>
        {canManage && (
          <Button
            size="sm"
            variant="primary"
            loading={create.isPending}
            disabled={historyQ.isLoading}
            onClick={save}
          >
            确认并保存到共享库
          </Button>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：两组元素对比 */

function ContrastView({
  view,
  openView,
}: {
  view: Extract<DrawerView, { type: 'contrast' }>;
  openView: (v: DrawerView) => void;
}) {
  const idsB = new Set(view.b.itemIds ?? []);
  const common = (view.a.itemIds ?? []).filter((id) => idsB.has(id));
  const range = String(view.params.range ?? 'all');
  const mode = String(view.params.mode ?? 'shot');
  const header =
    view.basisLabel +
    ' ROI ≥ ' +
    fmt(view.threshold, 2) +
    ' · ' +
    (RANGE_LABELS[range] ?? range) +
    ' · ' +
    (mode === 'video' ? '同片出现' : '同镜出现');
  return (
    <div className="flex flex-col gap-3">
      <p className="text-meta text-ink-mute">{header}</p>
      <div className="rounded-lg bg-primary/10 px-3 py-2 text-meta text-ink-soft">
        共用 {common.length} 条片，合并去重后 {(view.a.metrics?.count ?? 0) + (view.b.metrics?.count ?? 0) - common.length} 条。
        {common.length > 0 && '两组消耗不可直接相加。'}
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {([view.a, view.b] as const).map((cell, i) => {
          const valid = cell.metrics?.valid;
          const rows: [string, string][] = [
            ['达标 / 有效', valid ? (cell.metrics?.hits ?? 0) + ' / ' + valid : '—'],
            ...statsFacts(cell.metrics, cell.events, cell.length),
          ];
          return (
            <div key={i} className="min-w-0">
              <h3 className="text-xs font-semibold text-ink">
                {i === 0 ? 'A' : 'B'} · {cell.r} × {cell.c}
              </h3>
              <PairList rows={rows} />
              <button
                type="button"
                className="mt-3 text-meta text-gold-deep hover:underline"
                onClick={() =>
                  openView({
                    type: 'element',
                    cell: { r: cell.r, c: cell.c },
                    params: view.params,
                    rowDim: view.rowDim,
                    colDim: view.colDim,
                    rowName: view.rowName,
                    colName: view.colName,
                    basis: view.basis,
                    basisLabel: view.basisLabel,
                    threshold: view.threshold,
                  })
                }
              >
                查看命中镜头 ›
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：两组表现对照 */

function CompareView({
  view,
  openView,
}: {
  view: Extract<DrawerView, { type: 'compare' }>;
  openView: (v: DrawerView) => void;
}) {
  const [a, b] = view.groups;
  const qa = usePerformanceGroupDetail({ ...view.params, key: a?.key ?? '' }, Boolean(a?.key));
  const qb = usePerformanceGroupDetail({ ...view.params, key: b?.key ?? '' }, Boolean(b?.key));
  const topA = qa.data?.items?.find((it) => it.id === a?.bigId) ?? qa.data?.items?.[0];
  const topB = qb.data?.items?.find((it) => it.id === b?.bigId) ?? qb.data?.items?.[0];
  return (
    <div className="flex flex-col gap-3">
      <p className="text-meta text-ink-mute">使用相同的时长筛选和样本口径，两组素材不重复。</p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {view.groups.map((g, i) => {
          const top = i === 0 ? topA : topB;
          const rows: [string, string][] = [
            ['达标消耗', cash(g.qualified)],
            ['达标条数', g.valid ? (g.hits ?? 0) + ' / ' + g.valid : '—'],
            ['达标率', pct(g.hits, g.valid)],
            ['整组 ROI', fmt(g.all, 3)],
            ['去头部 ROI', fmt(g.trim, 3)],
            ['达标最大单片占比', pct(g.bigCost, g.qualified)],
            ['整组点击率', g.ctr == null ? '—' : fmt(g.ctr * 100, 2) + '%'],
          ];
          const title = g.bigId ? '达标消耗最高' : g.valid ? '未达标 · 消耗最高' : '样例素材';
          const itemId = top?.id ?? g.bigId ?? '';
          return (
            <div key={g.key ?? i} className="min-w-0">
              <div className="text-xs font-semibold text-ink">{i === 0 ? 'A' : 'B'} 组</div>
              <div className="mt-2 min-h-[42px]">
                <Chain frame={top?.frame ?? g.frame} />
              </div>
              <PairList rows={rows} />
              <div className="mt-3">
                <h3 className="text-xs font-semibold text-ink">{title}</h3>
                <button
                  type="button"
                  disabled={!itemId}
                  onClick={() => {
                    if (!itemId) return;
                    openView({
                      type: 'clip',
                      itemId,
                      n: top?.n ?? g.bigN ?? undefined,
                      initialItem: top?.id === itemId ? top : undefined,
                      basis: view.basis,
                      basisLabel: view.basisLabel,
                      threshold: view.threshold,
                    });
                  }}
                  className="mt-2 block w-full text-left text-meta text-ink hover:text-gold-deep disabled:cursor-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  {top?.images?.[0] || g.bigImages?.[0] ? (
                    <img
                      src={top?.images?.[0] || g.bigImages?.[0]}
                      alt={'编号 ' + (top?.n ?? g.bigN ?? '—') + ' 代表片'}
                      loading="lazy"
                      decoding="async"
                      className="mb-2 h-32 w-full rounded-md object-cover"
                    />
                  ) : null}
                  编号 {top?.n ?? g.bigN ?? '—'} {cash(top?.cost ?? g.bigCost)} ›
                </button>
              </div>
            </div>
          );
        })}
      </div>
      <p className="text-xs leading-relaxed text-ink-soft">
        消耗受投放计划、预算和人群影响。请结合样本量及去头部后的变化，选择值得复测的开头或手法。
      </p>
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：底线调整影响 */

function LossView({
  view,
  openView,
  closeAll,
}: {
  view: Extract<DrawerView, { type: 'loss' }>;
  openView: (v: DrawerView) => void;
  closeAll: () => void;
}) {
  const { outlook } = view;
  const current = (outlook.qualified ?? 0) + (outlook.loss ?? 0);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs leading-relaxed text-ink-soft">
        {view.basisLabel} ROI 从 {fmt(view.threshold, 2)} 提高到 {fmt(outlook.threshold, 2)}，以下{' '}
        {outlook.count ?? 0} 条将退出达标范围。
      </p>
      <Cards
        items={[
          ['当前达标消耗', cash(current)],
          ['减少消耗', cash(outlook.loss)],
          ['调整后达标消耗', cash(outlook.qualified)],
        ]}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">按历史消耗排序</h3>
        <Button
          size="sm"
          variant="primary"
          onClick={() => {
            view.onApply(outlook.threshold ?? view.threshold);
            closeAll();
          }}
        >
          应用 {fmt(outlook.threshold, 2)} 底线
        </Button>
      </div>
      <div className="flex flex-col">
        {(outlook.items ?? []).map((it) => (
          <MovieRow
            key={it.itemId}
            item={movieFromOutlook(it)}
            showCtr
            onClick={() =>
              openView({
                type: 'clip',
                itemId: it.itemId,
                n: it.n,
                basis: view.basis,
                basisLabel: view.basisLabel,
                threshold: view.threshold,
              })
            }
          />
        ))}
        {(outlook.items ?? []).length === 0 && (
          <p className="py-6 text-center text-xs text-ink-mute">当前范围没有受影响的素材。</p>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：口径说明 / 透视说明 */

function MethodView({ context }: { context?: string }) {
  const q = usePerformanceMethodology(true);
  const data = q.data;
  if (q.isLoading) return <Skeleton className="h-48 w-full" />;
  if (q.isError) return <ErrorState title="口径加载失败" error={q.error} onRetry={() => void q.refetch()} />;
  if (!data) return <Notice tone="warning">暂无口径说明</Notice>;
  return (
    <div className="flex flex-col gap-4 text-xs leading-relaxed text-ink-soft">
      {context && <p className="text-meta text-ink-mute">{context}</p>}
      <p className="text-ink-mute">
        版本 {data.version}；{data.disclaimer}
      </p>
      {(data.sections ?? []).map((s) => (
        <section key={s.key}>
          <h3 className="mb-1 text-sm font-semibold text-ink">{s.title}</h3>
          <p className="whitespace-pre-wrap">{s.body}</p>
        </section>
      ))}
      <section>
        <h3 className="mb-2 text-sm font-semibold text-ink">计算公式</h3>
        <div className="overflow-x-auto rounded-lg border border-line-soft">
          <table className="w-full min-w-[420px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                <th className="px-3 py-2 font-medium">指标</th>
                <th className="px-3 py-2 font-medium">算法</th>
              </tr>
            </thead>
            <tbody>
              {(data.formulas ?? []).map((f) => (
                <tr key={f.key} className="border-b border-line-soft last:border-b-0">
                  <td className="px-3 py-2 text-ink">{f.label}</td>
                  <td className="px-3 py-2 text-ink-soft">{f.formula}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {(data.deferred ?? []).length > 0 && (
        <Notice tone="warning" title="暂缓口径">
          {(data.deferred ?? []).map((d) => (
            <p key={d.key} className="mt-1 text-xs leading-relaxed">
              {d.label}：{d.reason} 计划：{d.planned}
            </p>
          ))}
        </Notice>
      )}
    </div>
  );
}

function PivotHelpView() {
  return (
    <div className="flex flex-col gap-3 text-xs leading-relaxed text-ink-soft">
      <div>
        <h3 className="mb-1 text-sm font-semibold text-ink">先看范围，再读每一格</h3>
        <p>
          顶部数字是商品、样本、片长与结构筛选后的整片总览。矩阵再按镜头范围、限定元素、复核状态和最少片数筛选。行和列可互换，点行名可查看该元素的整组结果。
        </p>
      </div>
      <div>
        <h3 className="mb-1 text-sm font-semibold text-ink">标签怎么来</h3>
        <p>
          主体、场景、动作和人物细分来自本库关键帧的模型解读，需人工核对。卖点和讲法按画面解读与口播分类。无法确定时保留待确认。
        </p>
        <p className="mt-2">
          一个镜头以一个关键帧为主，不能覆盖段内每个动作。前 3 秒和自定范围按时间相交取镜头，命中镜长仅算交集。画面标签沿用原镜头，若镜头仅部分落入范围，口播讲法按相交的带时间字词重新匹配，不套用整镜讲法。开头、中段、结尾沿用工作台段落。
        </p>
      </div>
      <div>
        <h3 className="mb-1 text-sm font-semibold text-ink">金额与重复</h3>
        <p>
          同格按独立片去重。单片过线后才计入达标消耗，ROI 用成交额合计除以消耗合计。整组 ROI 包含未过线片。去头部 ROI 排除整组消耗最大的一片，去头部达标消耗排除达标片中最大的一片。热度反映当前指标的相对大小，深浅经平方根缩放。横线表示无样本或无法计算。
        </p>
        <p className="mt-2">
          同镜要求两个标签在同一镜头；同片允许分别出现，明细列出各自证据。一个镜头或素材可以出现在多格，不能加总。疑似复用按多帧相似度检索，不合并独立投放。复用区间中的编号为候选对序号，箭头两侧为内部编号。复用与段落交叉按匹配的镜头归类，仅看双方都在样本中的候选，仍需回原片核实。
        </p>
      </div>
      <div>
        <h3 className="mb-1 text-sm font-semibold text-ink">怎样改标</h3>
        <p>
          选格子 → 逐镜查看 → 复核元素。保存后更新本批共享透视，不改动原片、模型底稿或历史投放。段落、功能标签仍从原拆解详情修改。用“只看已复核镜头”可排除团队尚未确认的镜头。
        </p>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 视图：疑似复用两段对照 */

function ReuseView({
  view,
  openView,
}: {
  view: Extract<DrawerView, { type: 'reuse' }>;
  openView: (v: DrawerView) => void;
}) {
  const { pair } = view;
  const refA = useRef<HTMLVideoElement>(null);
  const refB = useRef<HTMLVideoElement>(null);
  const syncingRef = useRef(false);
  const [status, setStatus] = useState('');

  const stop = () => {
    syncingRef.current = false;
    refA.current?.pause();
    refB.current?.pause();
    setStatus('已暂停');
  };

  useEffect(() => {
    const videoA = refA.current;
    const videoB = refB.current;
    return () => {
      videoA?.pause();
      videoB?.pause();
    };
  }, []);

  const onTime = () => {
    if (!syncingRef.current) return;
    const a = refA.current;
    const b = refB.current;
    const endA = pair.endA ?? 0;
    const endB = pair.endB ?? 0;
    if (
      (a && endA > 0 && a.currentTime >= endA - 0.03) ||
      (b && endB > 0 && b.currentTime >= endB - 0.03)
    ) {
      stop();
    }
  };

  const seekReady = (video: HTMLVideoElement, target: number) =>
    new Promise<void>((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        resolve();
      };
      const seek = () => {
        video.currentTime = target;
        if (Math.abs(video.currentTime - target) < 0.2) finish();
      };
      if (video.readyState >= 1) seek();
      else video.addEventListener('loadedmetadata', seek, { once: true });
      video.addEventListener('seeked', finish, { once: true });
      window.setTimeout(finish, 8000);
    });

  const together = async () => {
    stop();
    const a = refA.current;
    const b = refB.current;
    if (!a || !b) return;
    setStatus('正在加载两个时间点…');
    try {
      await Promise.all([seekReady(a, pair.startA ?? 0), seekReady(b, pair.startB ?? 0)]);
      await Promise.all([a.play(), b.play()]);
      syncingRef.current = true;
      setStatus('已从匹配时间点同时起播');
    } catch {
      setStatus('视频加载较慢，请重试或分开回看。');
    }
  };

  const sides = [
    { side: pair.a, start: pair.startA, end: pair.endA, ref: refA },
    { side: pair.b, start: pair.startB, end: pair.endB, ref: refB },
  ] as const;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-meta text-ink-mute">按各自命中时间起播，到较短片段结束时一起暂停。两侧金额为整片消耗。</p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {sides.map(({ side, start, end, ref }, i) => (
          <div key={i} className="min-w-0">
            <h3 className="text-xs font-semibold text-ink">
              编号 {side.n} {sec(start)}–{sec(end)}
            </h3>
            <p className="mt-1 text-meta text-ink-soft">
              {cash(side.cost)} {view.basisLabel} ROI {fmt(side.roi, 3)}
            </p>
            {side.playbackUrl ? (
              <video
                ref={ref}
                muted
                controls
                playsInline
                preload="metadata"
                poster={side.cover || undefined}
                src={side.playbackUrl}
                onTimeUpdate={onTime}
                onEnded={stop}
                className="mt-2 w-full rounded-lg bg-black"
              />
            ) : (
              <Notice tone="warning">原片地址未就绪，请稍后刷新。</Notice>
            )}
            <p className="mt-1 truncate text-meta text-ink-mute">{side.title || '未命名'}</p>
            <button
              type="button"
              disabled={!side.itemId}
              onClick={() =>
                openView({
                  type: 'clip',
                  itemId: side.itemId,
                  n: side.n,
                  startSec: start,
                  basis: view.basis,
                  basisLabel: view.basisLabel,
                  threshold: 0,
                })
              }
              className="mt-1 text-meta text-gold-deep hover:underline disabled:cursor-default disabled:text-ink-mute disabled:no-underline"
            >
              逐镜回看 ›
            </button>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-soft pt-3">
        <Button size="sm" variant="primary" onClick={() => void together()}>
          同步播放片段
        </Button>
        <button type="button" onClick={stop} className="text-meta text-gold-deep hover:underline">
          全部暂停
        </button>
      </div>
      {status && <p className="text-right text-meta text-ink-mute">{status}</p>}
    </div>
  );
}

/* ------------------------------------------------------------------ 抽屉容器 */

interface HostProps {
  stack: DrawerView[];
  setStack: (updater: (prev: DrawerView[]) => DrawerView[]) => void;
  terms: string[][];
  canManage: boolean;
}

function drawerTitle(view: DrawerView): string {
  switch (view.type) {
    case 'group':
      return view.title;
    case 'clip':
      return '原片复盘 · 编号 ' + (view.n ?? view.initialItem?.n ?? '…');
    case 'element':
      return view.cell.r + ' × ' + view.cell.c;
    case 'editor':
      return '复核元素 · 镜头 ' + view.target.shotIndex;
    case 'contrast':
      return '两组元素对比';
    case 'compare':
      return '两组对照 · ' + view.basisLabel + ' ROI ≥ ' + fmt(view.threshold, 2);
    case 'loss':
      return '底线调整 · 受影响的素材';
    case 'method':
      return '数据口径';
    case 'pivotHelp':
      return '元素透视 · 统计说明';
    case 'reuse':
      return '疑似复用 · 两段原片对照';
  }
}

export function DrawerHost({ stack, setStack, terms, canManage }: HostProps) {
  const view = stack[stack.length - 1];
  const bodyRef = useRef<HTMLDivElement>(null);
  const open = Boolean(view);
  const openView = (next: DrawerView) => setStack((prev) => [...prev, next]);
  const closeAll = () => setStack(() => []);
  const back = () => setStack((prev) => prev.slice(0, -1));

  useEffect(() => {
    if (!open) return;
    bodyRef.current?.scrollTo({ top: 0 });
  }, [open, stack.length]);

  useEffect(() => {
    if (!open) return undefined;
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setStack(() => []);
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener('keydown', onKey);
    };
  }, [open, setStack]);

  if (!view) return null;
  const title = drawerTitle(view);
  let body: ReactNode = null;
  switch (view.type) {
    case 'group':
      body = <GroupView view={view} openView={openView} />;
      break;
    case 'clip':
      body = <ClipView view={view} openView={openView} />;
      break;
    case 'element':
      body = <ElementView view={view} openView={openView} />;
      break;
    case 'editor':
      body = <EditorView view={view} terms={terms} canManage={canManage} closeAll={closeAll} />;
      break;
    case 'contrast':
      body = <ContrastView view={view} openView={openView} />;
      break;
    case 'compare':
      body = <CompareView view={view} openView={openView} />;
      break;
    case 'loss':
      body = <LossView view={view} openView={openView} closeAll={closeAll} />;
      break;
    case 'method':
      body = <MethodView context={view.context} />;
      break;
    case 'pivotHelp':
      body = <PivotHelpView />;
      break;
    case 'reuse':
      body = <ReuseView view={view} openView={openView} />;
      break;
  }

  return createPortal(
    <div className="fixed inset-0 z-[200] flex justify-end bg-black/45 backdrop-blur-[2px]">
      <button
        type="button"
        aria-label="关闭抽屉"
        tabIndex={-1}
        onClick={closeAll}
        className="absolute inset-0 h-full w-full cursor-default"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="relative flex h-full w-[min(680px,100vw)] flex-col border-l border-line bg-panel shadow-2xl"
      >
        <div className="flex items-center gap-2 border-b border-line px-5 py-3.5">
          {stack.length > 1 && (
            <button
              type="button"
              aria-label="返回"
              onClick={back}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-soft transition-colors hover:bg-panel-soft hover:text-ink"
            >
              <ArrowLeft size={16} />
            </button>
          )}
          <h2 className="min-w-0 flex-1 truncate text-base font-semibold text-ink">{title}</h2>
          <button
            type="button"
            aria-label="关闭"
            onClick={closeAll}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-soft transition-colors hover:bg-panel-soft hover:text-ink"
          >
            <X size={17} />
          </button>
        </div>
        <div ref={bodyRef} className="flex-1 overflow-y-auto overscroll-contain p-5">
          {body}
        </div>
      </aside>
    </div>,
    document.body,
  );
}

export type { Basis };
