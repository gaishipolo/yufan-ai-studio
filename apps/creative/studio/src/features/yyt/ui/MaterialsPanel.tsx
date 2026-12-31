import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ExternalLink, Film, Loader2, Play } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Modal,
  MultiSelect,
  Notice,
  Pager,
  Panel,
  PanelHeader,
  ProtectedCoverImage,
  Segmented,
  Select,
  Skeleton,
  type ChipTone,
  type SegmentedOption,
} from '@/shared/ui';
import { yytApi } from '@app/entities/yyt/api/yyt.api';
import { API_BASE_URL } from '@/shared/config/app';
import { cn } from '@/shared/lib/cn';
import {
  useYytMaterials,
  useYytOrgOptions,
  useYytTags,
} from '@app/entities/yyt/api/yyt.queries';
import { formatYytNumber } from '@app/entities/yyt/model/format';
import type { YytMaterialRow, YytOrgOption } from '@app/entities/yyt/model/types';
import { useYytBatchTeardown } from '@app/entities/teardown/api/teardown.queries';
import type { YytBatchTeardownResult } from '@app/entities/teardown/model/types';
import { useCan } from '@/shared/access';

type Dim = '1' | '2' | '3';

const DIM_OPTIONS: SegmentedOption<Dim>[] = [
  { value: '1', label: '团队' },
  { value: '2', label: '小组' },
  { value: '3', label: '成员' },
];

const DIM_LABEL: Record<Dim, string> = { '1': '团队', '2': '小组', '3': '成员' };
const DIM_OPTIONS_KEY = { '1': 'teams', '2': 'groups', '3': 'users' } as const;

const SORT_OPTIONS = [
  { value: 'stat_cost', label: '按消耗排序' },
  { value: 'pay_order_amount', label: '按成交金额排序' },
  { value: 'roi', label: '按 ROI 排序' },
  { value: 'pay_order_count', label: '按成交订单数排序' },
];

const PAGE_SIZE = 20;

/** 封面走本服务代理接口（带登录态取字节），避免浏览器直连柚柚兔静态域名。 */
function coverSrc(row: YytMaterialRow): string | undefined {
  if (!row.coverPath) return undefined;
  return API_BASE_URL + '/yyt/materials/cover?path=' + encodeURIComponent(row.coverPath);
}

function launchTone(status: number | null): ChipTone {
  if (status === 1) return 'ok';
  if (status === 2) return 'warn';
  if (status === 3) return 'danger';
  return 'default';
}

function Metric({ label, value, unit }: { label: string; value: string; unit?: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg border border-line-soft bg-panel-soft px-3 py-2">
      <span className="text-meta text-ink-mute">{label}</span>
      <span className="font-mono text-xs font-medium tabular-nums text-ink">
        {value}
        {unit ? <span className="ml-1 text-micro font-normal text-ink-mute">{unit}</span> : null}
      </span>
    </div>
  );
}

function DetailField({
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

/* 局域网是 http 非安全上下文：navigator.clipboard 取不到，回退到 execCommand 复制。 */
async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 继续走兜底
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-1000px';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

export function MaterialDetail({ row }: { row: YytMaterialRow }) {
  const owner = [row.teamName, row.groupName, row.authorName].filter(Boolean).join(' / ');
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoLoading, setVideoLoading] = useState(false);
  const [videoError, setVideoError] = useState(false);
  const [copyState, setCopyState] = useState<'idle' | 'ok' | 'fail'>('idle');
  const loadingRef = useRef(false);
  const mountedRef = useRef(true);
  const blobUrlRef = useRef<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    /* StrictMode 在开发环境会先跑一次 cleanup 再重跑 effect，这里要重新置 true。 */
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (!videoUrl) return;
    const el = videoRef.current;
    if (!el) return;
    /* 异步取回视频后主动播放，不依赖 autoPlay（下载耗时后浏览器可能不再视为用户手势）。 */
    const played = el.play();
    if (played) played.catch(() => undefined);
  }, [videoUrl]);

  /* 视频接口要 Bearer 令牌，<video src> 发不出这个头，先用带鉴权的请求取回字节再播放。 */
  const onPlay = () => {
    if (!row.videoPath || loadingRef.current) return;
    loadingRef.current = true;
    setVideoLoading(true);
    setVideoError(false);
    yytApi
      .materialVideo(row.videoPath)
      .then((blob) => {
        if (!mountedRef.current) return;
        const url = URL.createObjectURL(blob);
        blobUrlRef.current = url;
        setVideoUrl(url);
      })
      .catch(() => {
        if (mountedRef.current) setVideoError(true);
      })
      .finally(() => {
        loadingRef.current = false;
        if (mountedRef.current) setVideoLoading(false);
      });
  };

  return (
    <div className="flex flex-col gap-5 p-6">
      <div className="flex flex-col gap-6 sm:flex-row">
        <div className="flex shrink-0 justify-center sm:justify-start">
          {videoUrl ? (
            <video
              ref={videoRef}
              controls
              src={videoUrl}
              poster={coverSrc(row)}
              aria-label="素材视频"
              className="aspect-[9/16] w-60 rounded-lg bg-black object-contain"
            >
              {/* 广告素材没有字幕轨，空轨道只为满足 jsx-a11y/media-has-caption */}
              <track kind="captions" />
            </video>
          ) : (
            <div className="relative aspect-[9/16] w-60 shrink-0 overflow-hidden rounded-lg">
              <ProtectedCoverImage
                src={coverSrc(row)}
                seed={row.videoId}
                alt={row.fileName}
                className="h-full w-full"
              />
              {row.videoPath ? (
                <button
                  type="button"
                  onClick={onPlay}
                  disabled={videoLoading}
                  aria-label="播放视频"
                  className="absolute inset-0 grid place-items-center bg-black/35 text-white transition-colors hover:bg-black/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 disabled:cursor-progress"
                >
                  <span className="grid h-16 w-16 place-items-center rounded-full bg-black/60">
                    {videoLoading ? (
                      <Loader2 size={24} className="animate-spin" />
                    ) : (
                      <Play size={24} className="translate-x-px" fill="currentColor" />
                    )}
                  </span>
                </button>
              ) : null}
            </div>
          )}
        </div>

        <div className="flex min-w-0 flex-1 flex-col gap-4">
          <div className="grid grid-cols-1 content-start gap-x-6 gap-y-3 sm:grid-cols-2">
            <DetailField label="分类" className="sm:col-span-2">
              {row.category || '—'}
            </DetailField>
            <DetailField label="标签">
              {row.tags.length > 0 ? (
                <span className="flex flex-wrap gap-1">
                  {row.tags.map((tag) => (
                    <Chip key={tag}>{tag}</Chip>
                  ))}
                </span>
              ) : (
                '—'
              )}
            </DetailField>
            <DetailField label="归属">{owner || '—'}</DetailField>
            <DetailField label="上传时间">
              <span className="font-mono tabular-nums">{row.createTime || '—'}</span>
            </DetailField>
            <DetailField label="投放状态">
              <Chip tone={launchTone(row.launchStatus)}>{row.launchStatusText || '未知'}</Chip>
            </DetailField>
            {row.linkUrl ? (
              <DetailField label="柚柚兔">
                <a
                  href={row.linkUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline"
                >
                  在柚柚兔查看 <ExternalLink size={12} />
                </a>
              </DetailField>
            ) : null}
          </div>

          {videoError ? (
            <Notice tone="error">视频加载失败，请稍后重试；也可以点「在柚柚兔查看」。</Notice>
          ) : null}
          {row.auditReason ? (
            <Notice tone="warning" title="最新审核原因">
              {row.auditReason}
            </Notice>
          ) : null}

          <div className="grid grid-cols-2 gap-2.5 border-t border-line-soft pt-4 sm:grid-cols-3">
            <Metric label="消耗" value={formatYytNumber(row.statCost)} unit="元" />
            <Metric label="成交金额" value={formatYytNumber(row.payOrderAmount)} unit="元" />
            <Metric label="成交订单数" value={formatYytNumber(row.payOrderCount, 0)} unit="单" />
            <Metric label="订单 ROI" value={formatYytNumber(row.roi)} unit="倍" />
            <Metric label="展示次数" value={formatYytNumber(row.showCount, 0)} />
            <Metric label="点击次数" value={formatYytNumber(row.clickCount, 0)} />
            <Metric label="点击率" value={formatYytNumber(row.clickRate)} unit="%" />
            <Metric label="转化数" value={formatYytNumber(row.convertCount, 0)} />
            <Metric label="转化率" value={formatYytNumber(row.convertRate)} unit="%" />
            <Metric label="转化成本" value={formatYytNumber(row.convertCost)} unit="元" />
            <Metric label="订单成本" value={formatYytNumber(row.payOrderCost)} unit="元" />
            <Metric label="播放量" value={formatYytNumber(row.totalPlay, 0)} />
            <Metric label="完播率" value={formatYytNumber(row.playOverRate)} unit="%" />
            <Metric label="点赞" value={formatYytNumber(row.likeCount, 0)} />
            <Metric label="评论" value={formatYytNumber(row.commentCount, 0)} />
          </div>
        </div>
      </div>

      {row.materialIds.length > 0 || row.videoId ? (
        <div className="flex flex-wrap items-center gap-2 rounded-lg bg-panel-soft px-3 py-2">
          <p className="min-w-0 flex-1 break-all font-mono text-micro tabular-nums text-ink-mute">
            {row.materialIds.length > 0 ? '千川素材 ID：' + row.materialIds.join('、') + ' · ' : ''}
            系统视频 ID：{row.videoId}
          </p>
          {row.videoId ? (
            <button
              type="button"
              className="shrink-0 rounded-lg border border-line-soft px-2 py-0.5 text-meta text-ink-soft hover:bg-panel"
              onClick={() => {
                void copyToClipboard(row.videoId).then((ok) => {
                  setCopyState(ok ? 'ok' : 'fail');
                  window.setTimeout(() => setCopyState('idle'), 1500);
                });
              }}
            >
              {copyState === 'ok'
                ? '已复制'
                : copyState === 'fail'
                  ? '复制失败，请手动复制'
                  : '复制成片 ID'}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

const SELECTION_STORAGE_KEY = 'yyt.materials.selection';

interface SavedSelection {
  dim: Dim;
  targetId: string;
  sort: string;
  tagGroupId: string;
  tagIds: string[];
}

/** 记住上次选的维度 / 对象 / 排序 / 标签：再次进入可直接发素材请求，不用等筛选项列表回来。 */
function loadSelection(): SavedSelection {
  const fallback: SavedSelection = {
    dim: '1',
    targetId: '',
    sort: 'stat_cost',
    tagGroupId: '',
    tagIds: [],
  };
  try {
    const raw = window.localStorage.getItem(SELECTION_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<SavedSelection>;
    const dim: Dim = parsed.dim === '2' || parsed.dim === '3' ? parsed.dim : '1';
    const sort = SORT_OPTIONS.some((option) => option.value === parsed.sort)
      ? String(parsed.sort)
      : 'stat_cost';
    const targetId = typeof parsed.targetId === 'string' ? parsed.targetId : '';
    const tagGroupId = typeof parsed.tagGroupId === 'string' ? parsed.tagGroupId : '';
    const tagIds = Array.isArray(parsed.tagIds)
      ? parsed.tagIds.filter((id): id is string => typeof id === 'string')
      : [];
    return { dim, targetId, sort, tagGroupId, tagIds };
  } catch {
    return fallback;
  }
}

function LoadingRows({ label }: { label: string }) {
  return (
    <div className="flex flex-col gap-3 py-1" role="status" aria-live="polite">
      <p className="flex items-center gap-1.5 text-meta text-ink-mute">
        <Loader2 size={13} className="animate-spin" /> {label}
      </p>
      {[0, 1, 2, 3, 4].map((index) => (
        <div key={index} className="flex items-center gap-3">
          <Skeleton className="h-14 w-10 shrink-0 rounded-xs" />
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <Skeleton className="h-3 w-3/5" />
            <Skeleton className="h-2.5 w-1/3" />
          </div>
          <Skeleton className="hidden h-3 w-14 sm:block" />
          <Skeleton className="hidden h-3 w-14 sm:block" />
        </div>
      ))}
    </div>
  );
}

export interface MaterialsPanelProps {
  startDate: string;
  endDate: string;
  enabled: boolean;
  refreshNonce: number;
}

export function MaterialsPanel({ startDate, endDate, enabled, refreshNonce }: MaterialsPanelProps) {
  const [saved] = useState<SavedSelection>(loadSelection);
  const [dim, setDim] = useState<Dim>(saved.dim);
  const [targetId, setTargetId] = useState(saved.targetId);
  const [sort, setSort] = useState(saved.sort);
  const [tagGroupId, setTagGroupId] = useState(saved.tagGroupId);
  const [tagIds, setTagIds] = useState<string[]>(saved.tagIds);
  const [page, setPage] = useState(1);
  const [active, setActive] = useState<YytMaterialRow | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [batchResult, setBatchResult] = useState<YytBatchTeardownResult | null>(null);
  const canManage = useCan('teardown:manage');
  const batchTeardown = useYytBatchTeardown();

  const orgQ = useYytOrgOptions(enabled);
  const tagsQ = useYytTags(enabled);
  const options = useMemo<YytOrgOption[]>(() => {
    if (!orgQ.data) return [];
    return orgQ.data[DIM_OPTIONS_KEY[dim]] ?? [];
  }, [dim, orgQ.data]);
  const tagKey = tagIds.join(',');
  const tagGroups = tagsQ.data ?? [];
  const currentTagGroup = tagGroups.find((group) => group.id === tagGroupId);
  const tagOptions = (currentTagGroup?.tags ?? []).map((tag) => ({
    value: tag.id,
    label: tag.name,
  }));

  useEffect(() => {
    if (options.length === 0) {
      setTargetId('');
      return;
    }
    if (!options.some((option) => option.id === targetId)) {
      setTargetId(options[0].id);
    }
  }, [options, targetId]);

  useEffect(() => {
    if (!tagsQ.data) return;
    if (!tagGroupId) {
      if (tagIds.length > 0) setTagIds([]);
      return;
    }
    const group = tagsQ.data.find((item) => item.id === tagGroupId);
    if (!group) {
      setTagGroupId('');
      if (tagIds.length > 0) setTagIds([]);
      return;
    }
    const allowed = new Set(group.tags.map((tag) => tag.id));
    if (tagIds.some((id) => !allowed.has(id))) {
      setTagIds(tagIds.filter((id) => allowed.has(id)));
    }
  }, [tagsQ.data, tagGroupId, tagIds]);

  useEffect(() => {
    setPage(1);
    setSelected(new Set());
    setBatchResult(null);
  }, [dim, targetId, sort, tagKey, startDate, endDate, refreshNonce]);

  useEffect(() => {
    try {
      if (targetId) {
        const selection: SavedSelection = { dim, targetId, sort, tagGroupId, tagIds };
        window.localStorage.setItem(SELECTION_STORAGE_KEY, JSON.stringify(selection));
      }
    } catch {
      /* 无存储权限时忽略 */
    }
  }, [dim, targetId, sort, tagGroupId, tagIds]);

  const materialsQ = useYytMaterials(
    {
      authorType: Number(dim),
      authorId: targetId,
      startDate,
      endDate,
      sort,
      publicTag: tagKey || undefined,
      page,
      pageSize: PAGE_SIZE,
      refresh: refreshNonce > 0,
    },
    enabled && !!targetId,
  );

  if (!enabled) return null;

  const onDimChange = (next: Dim) => {
    setDim(next);
    const nextOptions = orgQ.data?.[DIM_OPTIONS_KEY[next]] ?? [];
    setTargetId(nextOptions[0]?.id ?? '');
    setPage(1);
  };

  const targetOptions = options.map((option) => ({ value: option.id, label: option.name }));
  const data = materialsQ.data;
  const rows = data?.rows ?? [];
  const selectedCount = selected.size;
  const allSelected = rows.length > 0 && rows.every((row) => selected.has(row.videoId));

  const toggleRow = (videoId: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(videoId)) next.delete(videoId);
      else next.add(videoId);
      return next;
    });
  };

  const toggleAll = () => {
    setSelected(allSelected ? new Set() : new Set(rows.map((row) => row.videoId)));
  };

  const submitBatchTeardown = () => {
    if (selectedCount === 0 || batchTeardown.isPending) return;
    const items = rows.filter((row) => selected.has(row.videoId));
    if (items.length === 0) return;
    setBatchResult(null);
    const authorName = options.find((option) => option.id === targetId)?.name ?? '';
    batchTeardown.mutate(
      { items, startDate, endDate, authorType: Number(dim), authorId: targetId, authorName },
      {
        onSuccess: (result) => {
          setBatchResult(result);
          setSelected(new Set());
        },
      },
    );
  };

  const batchSummary = batchResult
    ? [
        `新建 ${batchResult.created} 条`,
        `重跑 ${batchResult.retried} 条`,
        `跳过 ${batchResult.skipped} 条`,
        ...(batchResult.failed > 0 ? [`失败 ${batchResult.failed} 条`] : []),
      ].join('、')
    : '';
  const batchFailures = batchResult
    ? batchResult.items
        .filter((item) => item.status === 'failed' && item.message)
        .slice(0, 3)
        .map((item) => item.message)
        .join('；')
    : '';

  return (
    <Panel className="flex flex-col gap-3">
      <PanelHeader
        title="素材明细"
        meta={
          (data ? '共 ' + data.total + ' 条素材 · ' : '') + startDate + ' ~ ' + endDate
        }
      />
      <div className="flex flex-wrap items-center gap-2">
        <Segmented
          aria-label="素材下钻维度"
          options={DIM_OPTIONS}
          value={dim}
          onChange={onDimChange}
        />
        {orgQ.isPending ? (
          <Skeleton className="h-8 w-40" />
        ) : (
          <Select
            aria-label={'选择' + DIM_LABEL[dim]}
            value={targetId}
            options={targetOptions}
            onChange={(event) => setTargetId(event.target.value)}
          />
        )}
        <Select
          aria-label="素材排序"
          value={sort}
          options={SORT_OPTIONS}
          onChange={(event) => setSort(event.target.value)}
        />
        {tagsQ.isPending ? (
          <>
            <Skeleton className="h-8 w-28" />
            <Skeleton className="h-8 w-28" />
          </>
        ) : tagsQ.isError ? null : (
          <>
            <Select
              aria-label="标签组"
              value={tagGroupId}
              options={[
                { value: '', label: '全部标签组' },
                ...tagGroups.map((group) => ({ value: group.id, label: group.name })),
              ]}
              onChange={(event) => {
                setTagGroupId(event.target.value);
                setTagIds([]);
              }}
            />
            {tagGroupId ? (
              <MultiSelect
                ariaLabel="标签筛选"
                options={tagOptions}
                value={tagIds}
                onChange={setTagIds}
                placeholder="选择标签"
                searchable
                searchPlaceholder="搜索标签…"
              />
            ) : null}
          </>
        )}
        {materialsQ.isFetching && data ? (
          <span role="status" className="flex items-center gap-1 text-micro text-ink-mute">
            <Loader2 size={12} className="animate-spin" /> 更新中…
          </span>
        ) : null}
        {canManage ? (
          <Button
            size="sm"
            className="ml-auto"
            loading={batchTeardown.isPending}
            disabled={selectedCount === 0}
            onClick={submitBatchTeardown}
          >
            拆解选中{selectedCount > 0 ? `（${selectedCount}）` : ''}
          </Button>
        ) : null}
      </div>

      {batchTeardown.isError ? (
        <Notice tone="error" title="发起拆解失败">
          {batchTeardown.error instanceof Error ? batchTeardown.error.message : '请稍后重试'}
        </Notice>
      ) : null}
      {batchResult ? (
        <Notice tone={batchResult.failed > 0 ? 'warning' : 'success'} title="已发起拆解">
          {batchSummary}。{batchFailures ? `${batchFailures}。` : ''}
          <a
            href="/teardown/library"
            className="text-primary underline-offset-2 hover:underline"
          >
            去创意拆解查看
          </a>
        </Notice>
      ) : null}

      {orgQ.isError ? (
        <ErrorState
          title="筛选项加载失败"
          error={orgQ.error}
          onRetry={() => void orgQ.refetch()}
        />
      ) : orgQ.isPending && options.length === 0 ? (
        <LoadingRows label="正在加载团队 / 小组 / 成员…" />
      ) : !orgQ.isPending && options.length === 0 ? (
        <EmptyState
          icon={<Film size={28} />}
          title={'暂无可选' + DIM_LABEL[dim]}
          description="当前柚柚兔账号下没有可选的团队、小组或成员。"
        />
      ) : materialsQ.isPending && !!targetId ? (
        <LoadingRows label="正在加载素材明细…" />
      ) : materialsQ.isError ? (
        <ErrorState
          title="素材明细加载失败"
          error={materialsQ.error}
          onRetry={() => void materialsQ.refetch()}
        />
      ) : rows.length === 0 && materialsQ.isFetching ? (
        <LoadingRows label="正在加载素材明细…" />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<Film size={28} />}
          title="当前筛选下暂无素材投放数据"
          description="可以切换团队 / 小组 / 成员 / 标签，或调整上方的统计日期。"
        />
      ) : (
        <>
          <div
            className={
              materialsQ.isFetching
                ? 'overflow-x-auto opacity-60 transition-opacity'
                : 'overflow-x-auto'
            }
            aria-busy={materialsQ.isFetching || undefined}
          >
            <table className="w-full min-w-[856px] border-collapse text-xs">
              <thead>
                <tr className="border-b border-line text-left text-meta text-ink-mute">
                  <th className="w-8 py-2 pr-2 font-medium">
                    <input
                      type="checkbox"
                      aria-label="全选当前页"
                      checked={allSelected}
                      onChange={toggleAll}
                      className="h-3.5 w-3.5 align-middle accent-primary"
                    />
                  </th>
                  <th className="py-2 pr-3 font-medium">素材</th>
                  <th className="py-2 pr-3 font-medium">归属</th>
                  <th className="py-2 pr-3 text-right font-medium">消耗（元）</th>
                  <th className="py-2 pr-3 text-right font-medium">成交金额（元）</th>
                  <th className="py-2 pr-3 text-right font-medium">ROI</th>
                  <th className="py-2 pr-3 text-right font-medium">成交订单</th>
                  <th className="py-2 pr-3 text-right font-medium">播放</th>
                  <th className="py-2 pr-3 font-medium">投放状态</th>
                  <th className="py-2 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.videoId} className="border-b border-line-soft align-middle last:border-0">
                    <td className="py-2 pr-2">
                      <input
                        type="checkbox"
                        aria-label={`选择 ${row.fileName}`}
                        checked={selected.has(row.videoId)}
                        onChange={() => toggleRow(row.videoId)}
                        className="h-3.5 w-3.5 align-middle accent-primary"
                      />
                    </td>
                    <td className="py-2 pr-3">
                      <div className="flex items-center gap-2">
                        <ProtectedCoverImage
                          src={coverSrc(row)}
                          seed={row.videoId}
                          className="h-14 w-10 shrink-0 rounded-xs"
                        />
                        <div className="min-w-0">
                          <p className="max-w-[260px] truncate text-ink" title={row.fileName}>
                            {row.fileName}
                          </p>
                          {row.category ? (
                            <p className="max-w-[260px] truncate text-micro text-ink-mute">
                              {row.category}
                            </p>
                          ) : null}
                        </div>
                      </div>
                    </td>
                    <td className="py-2 pr-3 text-ink-soft">
                      <p className="whitespace-nowrap">
                        {row.teamName || '—'}
                        {row.groupName ? ' / ' + row.groupName : ''}
                      </p>
                      <p className="text-micro text-ink-mute">{row.authorName || '—'}</p>
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                      {formatYytNumber(row.statCost)}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                      {formatYytNumber(row.payOrderAmount)}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                      {formatYytNumber(row.roi)}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                      {formatYytNumber(row.payOrderCount, 0)}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono tabular-nums text-ink">
                      {formatYytNumber(row.totalPlay, 0)}
                    </td>
                    <td className="py-2 pr-3">
                      <Chip tone={launchTone(row.launchStatus)}>
                        {row.launchStatusText || '未知'}
                      </Chip>
                    </td>
                    <td className="py-2 text-right">
                      <Button
                        size="sm"
                        aria-label={'查看 ' + row.fileName + ' 详情'}
                        onClick={() => setActive(row)}
                      >
                        详情
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data ? (
            <Pager
              page={data.page}
              totalPages={data.totalPages}
              busy={materialsQ.isFetching}
              onChange={(next) => {
                setSelected(new Set());
                setPage(next);
              }}
            />
          ) : null}
        </>
      )}

      <Modal
        open={active !== null}
        onClose={() => setActive(null)}
        title={active ? active.fileName : '素材详情'}
        width={980}
      >
        {active ? <MaterialDetail row={active} /> : null}
      </Modal>
    </Panel>
  );
}
