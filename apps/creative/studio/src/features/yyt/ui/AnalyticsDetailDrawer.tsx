import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { ExternalLink, Film, Loader2, Play, X } from 'lucide-react';
import { Button, Chip, Select } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { yytApi } from '@app/entities/yyt/api/yyt.api';
import { formatYytNumber } from '@app/entities/yyt/model/format';
import type {
  YytAnalyticsDetailRow,
  YytAnalyticsTrendPoint,
  YytMetricValues,
} from '@app/entities/yyt/model/types';
import { AnalyticsTrendChart } from './AnalyticsTrendChart';
import { TREND_METRICS } from './trendMetrics';

type MetricKind = 'money' | 'count' | 'percent' | 'ratio';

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

const TREND_DATE_CLASS =
  'h-8 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft transition-colors duration-150 hover:border-gold-line hover:text-ink focus:border-gold focus:outline-none focus:ring-2 focus:ring-primary/70';

const TEARDOWN_STATUS_LABEL: Record<string, string> = {
  queued: '排队中',
  running: '拆解中',
  failed: '拆解失败',
};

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

function Field({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-0.5', className)}>
      <span className="text-micro text-ink-mute">{label}</span>
      <span className="break-words text-meta text-ink">{children}</span>
    </div>
  );
}

type PlayerPhase = 'idle' | 'loading' | 'loaded' | 'error';

function trackBlob(blob: Blob, bucket: string[]): string {
  const url = URL.createObjectURL(blob);
  bucket.push(url);
  return url;
}

/** 成片播放器：默认不拉取视频；已缓存的成片打开直接显示封面，未缓存的才显示「拉取视频」。
 *  - 已缓存（videoCached）：打开抽屉即从缓存接口取封面；点播放按钮时再从缓存取视频并播放；
 *  - 未缓存：点「拉取视频」后才下载视频与封面（后端同时落对象存储缓存）。
 */
function VideoPanel({ item }: { item: YytAnalyticsDetailRow }) {
  const cached = Boolean(item.videoCached);
  const [phase, setPhase] = useState<PlayerPhase>(cached ? 'loaded' : 'idle');
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [coverUrl, setCoverUrl] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [loadingVideo, setLoadingVideo] = useState(false);
  const [playerError, setPlayerError] = useState('');
  const mountedRef = useRef(true);
  const blobUrlsRef = useRef<string[]>([]);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      for (const url of blobUrlsRef.current) URL.revokeObjectURL(url);
      blobUrlsRef.current = [];
    };
  }, []);

  // 已缓存的成片：打开抽屉直接取封面（对象存储命中，不走上游）
  useEffect(() => {
    if (!cached || !item.coverPath) return undefined;
    let cancelled = false;
    yytApi
      .analyticsCover(item.videoId)
      .then((blob) => {
        if (cancelled || !mountedRef.current) return;
        setCoverUrl(trackBlob(blob, blobUrlsRef.current));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [cached, item.videoId, item.coverPath]);

  useEffect(() => {
    if (!playing || !videoUrl) return;
    const el = videoRef.current;
    if (!el) return;
    const played = el.play();
    if (played) played.catch(() => undefined);
  }, [playing, videoUrl]);

  const fetchVideo = () => {
    if (phase === 'loading') return;
    if (!item.videoPath) {
      setPhase('error');
      return;
    }
    setPhase('loading');
    setPlayerError('');
    void Promise.all([
      yytApi.analyticsVideo(item.videoId),
      item.coverPath
        ? yytApi.analyticsCover(item.videoId).catch(() => null)
        : Promise.resolve(null),
    ])
      .then(([videoBlob, coverBlob]) => {
        const nextVideo = URL.createObjectURL(videoBlob);
        if (!mountedRef.current) {
          URL.revokeObjectURL(nextVideo);
          return;
        }
        blobUrlsRef.current.push(nextVideo);
        setVideoUrl(nextVideo);
        if (coverBlob) setCoverUrl(trackBlob(coverBlob, blobUrlsRef.current));
        setPhase('loaded');
      })
      .catch(() => {
        if (mountedRef.current) setPhase('error');
      });
  };

  const startPlay = () => {
    if (loadingVideo || (!item.videoPath && !cached)) return;
    if (videoUrl) {
      setPlaying(true);
      return;
    }
    // 已缓存但尚未取回视频字节：点播放时从缓存接口取回再播放
    setLoadingVideo(true);
    setPlayerError('');
    void yytApi
      .analyticsVideo(item.videoId)
      .then((blob) => {
        if (!mountedRef.current) return;
        setVideoUrl(trackBlob(blob, blobUrlsRef.current));
        setPlaying(true);
      })
      .catch(() => {
        if (mountedRef.current) setPlayerError('视频加载失败，请重试');
      })
      .finally(() => {
        if (mountedRef.current) setLoadingVideo(false);
      });
  };

  return (
    <div className="relative aspect-[9/16] w-56 shrink-0 self-start overflow-hidden rounded-lg bg-black/85">
      {phase === 'idle' ? (
        <div className="flex h-full w-full flex-col items-center justify-center gap-3 px-4 text-center text-white">
          <Film size={28} className="opacity-60" aria-hidden="true" />
          {item.videoPath ? (
            <Button size="sm" variant="secondary" onClick={fetchVideo}>
              拉取视频
            </Button>
          ) : (
            <span className="text-meta opacity-70">无可用视频</span>
          )}
        </div>
      ) : null}
      {phase === 'loading' ? (
        <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-white">
          <Loader2 size={24} className="animate-spin" aria-hidden="true" />
          <span className="text-meta opacity-80">拉取中…</span>
        </div>
      ) : null}
      {phase === 'error' ? (
        <div className="flex h-full w-full flex-col items-center justify-center gap-2 px-4 text-center text-white">
          <span className="text-meta">视频拉取失败</span>
          {item.videoPath ? (
            <Button size="sm" variant="secondary" onClick={fetchVideo}>
              重试
            </Button>
          ) : null}
        </div>
      ) : null}
      {phase === 'loaded' && !playing ? (
        <>
          {coverUrl ? (
            <img
              src={coverUrl}
              alt={item.videoName + ' 封面'}
              className="h-full w-full object-cover"
            />
          ) : (
            <div className="flex h-full w-full items-center justify-center text-white/50">
              <Film size={28} aria-hidden="true" />
            </div>
          )}
          <button
            type="button"
            aria-label="播放视频"
            onClick={startPlay}
            disabled={loadingVideo}
            className="absolute inset-0 grid place-items-center bg-black/25 transition-colors hover:bg-black/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 disabled:cursor-progress"
          >
            <span className="grid h-14 w-14 place-items-center rounded-full bg-black/60 text-white">
              {loadingVideo ? (
                <Loader2 size={24} className="animate-spin" aria-hidden="true" />
              ) : (
                <Play
                  size={24}
                  className="translate-x-px"
                  fill="currentColor"
                  aria-hidden="true"
                />
              )}
            </span>
          </button>
          {playerError ? (
            <span className="pointer-events-none absolute inset-x-2 bottom-2 rounded bg-black/70 px-2 py-1 text-center text-micro text-white">
              {playerError}
            </span>
          ) : null}
        </>
      ) : null}
      {phase === 'loaded' && playing && videoUrl ? (
        <video
          ref={videoRef}
          controls
          src={videoUrl}
          poster={coverUrl ?? undefined}
          aria-label="成片视频"
          className="h-full w-full bg-black object-contain"
        >
          {/* 成片没有字幕轨，空轨道只为满足 jsx-a11y/media-has-caption */}
          <track kind="captions" />
        </video>
      ) : null}
    </div>
  );
}

/** 单个成片的逐日趋势：只做一个图表，用指标标签切换不同数据。 */
function TrendSection({
  videoId,
  startDate,
  endDate,
}: {
  videoId: string;
  startDate: string;
  endDate: string;
}) {
  const [metricKey, setMetricKey] = useState('stat_cost');
  const [rangeStart, setRangeStart] = useState(startDate);
  const [rangeEnd, setRangeEnd] = useState(endDate);
  const [points, setPoints] = useState<YytAnalyticsTrendPoint[]>([]);
  const [phase, setPhase] = useState<'loading' | 'loaded' | 'error'>('loading');
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    setRangeStart(startDate);
    setRangeEnd(endDate);
  }, [videoId, startDate, endDate]);

  const rangeError = !!rangeStart && !!rangeEnd && rangeEnd < rangeStart;

  useEffect(() => {
    if (!videoId || !rangeStart || !rangeEnd || rangeError) return undefined;
    let cancelled = false;
    setPhase('loading');
    yytApi
      .analyticsVideoTrend(videoId, { startDate: rangeStart, endDate: rangeEnd })
      .then((data) => {
        if (cancelled) return;
        setPoints(Array.isArray(data?.points) ? data.points : []);
        setPhase('loaded');
      })
      .catch(() => {
        if (!cancelled) setPhase('error');
      });
    return () => {
      cancelled = true;
    };
  }, [videoId, rangeStart, rangeEnd, rangeError, reloadKey]);

  const active = TREND_METRICS.find((metric) => metric.key === metricKey) ?? TREND_METRICS[0];

  return (
    <section className="mt-5 flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-meta font-medium text-ink-mute">趋势</h3>
        <div className="flex flex-wrap items-center gap-1.5">
          <Select
            aria-label="趋势指标"
            value={active.key}
            options={TREND_METRICS.map((metric) => ({ value: metric.key, label: metric.label }))}
            onChange={(event) => setMetricKey(event.target.value)}
          />
          <input
            type="date"
            aria-label="趋势开始日期"
            value={rangeStart}
            max={rangeEnd || undefined}
            onChange={(event) => setRangeStart(event.target.value)}
            className={TREND_DATE_CLASS}
          />
          <span className="text-micro text-ink-mute">至</span>
          <input
            type="date"
            aria-label="趋势结束日期"
            value={rangeEnd}
            min={rangeStart || undefined}
            onChange={(event) => setRangeEnd(event.target.value)}
            className={TREND_DATE_CLASS}
          />
        </div>
      </div>
      {rangeError ? (
        <div className="flex h-[180px] items-center justify-center rounded-lg border border-line-soft bg-panel-soft text-meta text-ink-mute">
          结束日期不能早于开始日期
        </div>
      ) : null}
      {!rangeError && phase === 'loading' ? (
        <div className="flex h-[180px] items-center justify-center rounded-lg border border-line-soft bg-panel-soft text-meta text-ink-mute">
          加载趋势…
        </div>
      ) : null}
      {!rangeError && phase === 'error' ? (
        <div className="flex h-[180px] flex-col items-center justify-center gap-2 rounded-lg border border-line-soft bg-panel-soft text-meta text-ink-mute">
          <span>趋势加载失败</span>
          <Button size="sm" variant="secondary" onClick={() => setReloadKey((n) => n + 1)}>
            重试
          </Button>
        </div>
      ) : null}
      {!rangeError && phase === 'loaded' ? (
        <AnalyticsTrendChart
          points={points}
          metricKey={active.key}
          kind={active.kind}
          label={active.label}
        />
      ) : null}
    </section>
  );
}

/** 明细侧栏：与表现分析的抽屉同款右侧滑层（遮罩 + aside + ESC/点遮罩关闭）。 */
export function AnalyticsDetailDrawer({
  item,
  startDate,
  endDate,
  onClose,
}: {
  item: YytAnalyticsDetailRow;
  startDate: string;
  endDate: string;
  onClose: () => void;
}) {
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener('keydown', onKey);
    };
  }, [onClose]);

  const owner = [item.teamName, item.groupName, item.authorName].filter(Boolean).join(' / ');
  const category = [item.cate1, item.cate2, item.cate3].filter(Boolean).join(' / ');
  const teardownHref = item.teardownItemId
    ? '/teardown/items/' +
      encodeURIComponent(item.teardownItemId) +
      (item.teardownReportId ? '?report=' + encodeURIComponent(item.teardownReportId) : '')
    : '';
  const teardownStatus = item.teardownReportStatus
    ? TEARDOWN_STATUS_LABEL[item.teardownReportStatus] ?? ''
    : '';

  return createPortal(
    <div className="fixed inset-0 z-[200] flex justify-end bg-black/45 backdrop-blur-[2px]">
      <button
        type="button"
        aria-label="关闭抽屉"
        tabIndex={-1}
        onClick={onClose}
        className="absolute inset-0 h-full w-full cursor-default"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={item.videoName}
        className="relative flex h-full w-[min(680px,100vw)] flex-col border-l border-line bg-panel shadow-2xl"
      >
        <div className="flex items-center gap-2 border-b border-line px-5 py-3.5">
          <h2
            className="min-w-0 flex-1 truncate text-base font-semibold text-ink"
            title={item.videoName}
          >
            {item.videoName}
          </h2>
          <button
            type="button"
            aria-label="关闭"
            onClick={onClose}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-soft transition-colors hover:bg-panel-soft hover:text-ink"
          >
            <X size={17} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto overscroll-contain p-5">
          <div className="flex flex-col gap-5 sm:flex-row">
            <VideoPanel item={item} />
            <div className="grid min-w-0 flex-1 grid-cols-2 content-start gap-x-4 gap-y-3">
              <Field label="统计日期">
                <span className="font-mono tabular-nums">{item.statDate}</span>
              </Field>
              <Field label="投放状态">{item.launchStatusText || '—'}</Field>
              <Field label="归属" className="col-span-2">
                {owner || '—'}
              </Field>
              <Field label="分类" className="col-span-2">
                {category || '—'}
              </Field>
              <Field label="标签" className="col-span-2">
                {item.tags.length > 0 ? (
                  <span className="flex flex-wrap gap-1">
                    {item.tags.map((tag) => (
                      <Chip key={tag.id}>{tag.name}</Chip>
                    ))}
                  </span>
                ) : (
                  '—'
                )}
              </Field>
              {item.linkUrl ? (
                <Field label="柚柚兔" className="col-span-2">
                  <a
                    href={item.linkUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline"
                  >
                    在柚柚兔查看 <ExternalLink size={12} />
                  </a>
                </Field>
              ) : null}
              {item.teardownItemId && teardownHref ? (
                <Field label="拆解" className="col-span-2">
                  <span className="inline-flex flex-wrap items-center gap-2">
                    <a
                      href={teardownHref}
                      className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline"
                    >
                      {item.teardownReportId ? '查看拆解报告' : '查看拆解素材'}{' '}
                      <ExternalLink size={12} />
                    </a>
                    {teardownStatus ? (
                      <span className="text-micro text-ink-mute">{teardownStatus}</span>
                    ) : null}
                  </span>
                </Field>
              ) : null}
            </div>
          </div>
          <TrendSection videoId={item.videoId} startDate={startDate} endDate={endDate} />
          <div className="mt-5 flex flex-col gap-4">
            {DETAIL_GROUPS.map((group) => (
              <section key={group.title} className="flex flex-col gap-2">
                <h3 className="text-meta font-medium text-ink-mute">{group.title}</h3>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 sm:grid-cols-3">
                  {group.keys.map(([key, label, kind]) => (
                    <div key={key} className="flex min-w-0 flex-col gap-0.5">
                      <dt className="text-micro text-ink-mute">{label}</dt>
                      <dd className="font-mono text-xs tabular-nums text-ink">
                        {formatMetric(metricValue(item.metrics, key), kind)}
                      </dd>
                    </div>
                  ))}
                </dl>
              </section>
            ))}
          </div>
        </div>
      </aside>
    </div>,
    document.body,
  );
}
