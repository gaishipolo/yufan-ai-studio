import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { Activity, Film, Layers, Link2, Plug, Share2, Sparkles, Tags, Trash2, Upload } from 'lucide-react';
import {
  Button,
  Chip,
  ConfirmDialog,
  CoverImage,
  EmptyState,
  ErrorState,
  FormField,
  Modal,
  MultiSelect,
  PageHeader,
  Panel,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan, useSubject } from '@/shared/access';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import {
  useBackfillCreative,
  useCompetitors,
  useCreateYouyouLink,
  useCreativeLibrary,
  useDeleteCreative,
  useJobs,
  useProducts,
  useTagGroups,
} from '@app/entities/teardown/api/teardown.queries';
import {
  DEFAULT_LIBRARY_FILTER,
  ORIGIN_OPTIONS,
  OWNERSHIP_OPTIONS,
  awaitsCreativeSource,
  creativeDownloadState,
  techniqueTagNames,
  type LibraryFilter,
  type LibrarySort,
} from '@app/entities/teardown/model/selectors';
import { STATUS_META, formatClock, formatDate } from '@app/entities/teardown/model/format';
import type {
  CreativeCompare,
  CreativeFacets,
  CreativeItemView,
  CreativeLibraryParams,
} from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import {
  type DetailLocationState,
  type LibraryLocationState,
  type LibraryViewSnapshot,
} from './libraryViewSnapshot';
import { BatchAnalyzeModal } from '@app/features/teardown/ui/BatchAnalyzeModal';
import { CaptureDevicesModal } from '@app/features/teardown/ui/CaptureDevicesModal';
import { BatchClassifyModal } from '@app/features/teardown/ui/BatchClassifyModal';
import { LibraryComparePanel } from '@app/features/teardown/ui/LibraryComparePanel';
import { ShareLinksModal } from '@app/features/teardown/ui/ShareLinksModal';

const SORT_OPTIONS: { value: LibrarySort; label: string }[] = [
  { value: 'default', label: '默认排序' },
  { value: 'cost', label: '消耗从高到低' },
  { value: 'roi', label: 'ROI 从高到低' },
];

const PAGE_SIZE = 20;
const EMPTY_FACETS: CreativeFacets = {
  total: 0,
  product: {},
  competitor: {},
  form: {},
  technique: {},
  custom: {},
};
const EMPTY_COMPARE: CreativeCompare = { product: [], ownership: [], competitor: [] };

/** 列表行封面：加载失败（含旧条目不存在的封面）由 CoverImage 自动回退渐变色占位。 */
function LibraryRowCover({ item }: { item: CreativeItemView }) {
  return (
    <CoverImage
      src={item.coverUrl}
      seed={item.coverSeed}
      alt={'视频封面：' + item.title}
      className="h-[60px] w-11 shrink-0 rounded-md border border-line-soft"
    />
  );
}

function formatCost(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return '¥' + v.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

function formatRoi(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return '—';
  return v.toFixed(2);
}

function toggleIn(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((x) => x !== value) : [...list, value];
}

function FilterCheck({
  label,
  count,
  checked,
  onToggle,
}: {
  label: string;
  count: number;
  checked: boolean;
  onToggle: () => void;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2 rounded-md px-1.5 py-1 text-xs text-ink-soft hover:bg-panel-soft">
      <input type="checkbox" className="h-3.5 w-3.5 accent-cta" checked={checked} onChange={onToggle} />
      <span className="min-w-0 flex-1 truncate" title={label}>
        {label}
      </span>
      <span className="font-mono text-meta tabular-nums text-ink-mute">{count}</span>
    </label>
  );
}

export default function LibraryPage() {
  const navigate = useNavigate();
  const location = useLocation();
  /** 从拆解详情返回时带回的视图快照（仅首次挂载读取一次） */
  const [restoreSnapshot] = useState<LibraryViewSnapshot | null>(() => {
    const state = location.state as LibraryLocationState | null;
    return state?.librarySnapshot ?? null;
  });
  const canAnalyze = useCan('teardown:analyze');
  const canManage = useCan('teardown:manage');
  const subject = useSubject();
  const [params, setParams] = useSearchParams();
  const [searchInput, setSearchInput] = useState(restoreSnapshot?.searchInput ?? '');
  const debouncedQ = useDebouncedValue(searchInput.trim(), 300);
  const [sort, setSort] = useState<LibrarySort>(restoreSnapshot?.sort ?? 'default');
  const [pageState, setPageState] = useState<{ key: string; page: number }>(() =>
    restoreSnapshot
      ? { key: restoreSnapshot.pageKey, page: restoreSnapshot.page }
      : { key: '', page: 0 },
  );
  const [classifyOpen, setClassifyOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const productsQ = useProducts();
  const jobsQ = useJobs();
  const activeJobs = (jobsQ.data?.items ?? []).filter(
    (j) => j.status === 'queued' || j.status === 'running',
  );
  // 任务列表接口最多返回 50 条且混有失败任务：数量不能数列表里的条数（会被截到 50，
  // 失败任务还会把名额挤掉），要用 counts 里 queued + running 的全量。
  const jobCounts = jobsQ.data?.counts;
  const activeJobCount = jobCounts
    ? (jobCounts.queued ?? 0) + (jobCounts.running ?? 0)
    : activeJobs.length;
  const competitorsQ = useCompetitors();
  const tagGroupsQ = useTagGroups();
  const deleteItem = useDeleteCreative();
  const backfill = useBackfillCreative();
  const backfillInputRef = useRef<HTMLInputElement | null>(null);
  const backfillTargetRef = useRef<CreativeItemView | null>(null);

  const [filter, setFilter] = useState<LibraryFilter>(() =>
    restoreSnapshot
      ? restoreSnapshot.filter
      : {
          ...DEFAULT_LIBRARY_FILTER,
          productIds: params.get('productId') ? [params.get('productId') as string] : [],
          competitorIds: params.get('competitorId') ? [params.get('competitorId') as string] : [],
        },
  );
  const [selected, setSelected] = useState<Set<string>>(new Set());
  /** 已选条目的对象缓存：翻页后已选项不在当前页，仍可用于对比/分享/批量操作 */
  const selectedCacheRef = useRef(new Map<string, CreativeItemView>());
  const [pendingDelete, setPendingDelete] = useState<CreativeItemView | null>(null);
  const [batchOpen, setBatchOpen] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [linkUrl, setLinkUrl] = useState('');
  const [linkError, setLinkError] = useState('');
  const createYouyouLink = useCreateYouyouLink();
  const captureRequestParam = params.get('captureRequest');
  const [captureOpen, setCaptureOpen] = useState(Boolean(captureRequestParam));
  const [captureRequestId, setCaptureRequestId] = useState<string | null>(captureRequestParam);

  const closeCaptureModal = () => {
    setCaptureOpen(false);
    setCaptureRequestId(null);
    if (captureRequestParam) {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete('captureRequest');
          return next;
        },
        { replace: true },
      );
    }
  };

  /** 筛选/搜索/排序组合标识：条件一变页码自动回到第 1 页，不额外发一次旧页请求 */
  const filterKey = useMemo(
    () => JSON.stringify([debouncedQ, filter, sort]),
    [debouncedQ, filter, sort],
  );
  const page = pageState.key === filterKey ? pageState.page : 0;
  const setPage = (next: number) => setPageState({ key: filterKey, page: Math.max(0, next) });
  /** 进入拆解详情：带上当前筛选/分页/滚动位置，详情页「创意库」按钮返回时原样恢复 */
  const openItemDetail = (itemId: string) => {
    const snapshot: LibraryViewSnapshot = {
      searchInput,
      sort,
      filter,
      page,
      pageKey: filterKey,
      scrollTop: typeof window === 'undefined' ? 0 : window.scrollY || 0,
    };
    const state: DetailLocationState = { fromLibrary: snapshot };
    navigate('/teardown/items/' + itemId, { state });
  };

  const libraryParams = useMemo<CreativeLibraryParams>(
    () => ({
      ...(debouncedQ ? { q: debouncedQ } : {}),
      owner: filter.owner,
      productIds: filter.productIds,
      competitorIds: filter.competitorIds,
      ownership: filter.ownership,
      origin: filter.origin,
      formTags: filter.formTags,
      techniqueTags: filter.techniqueTags,
      customTags: filter.customTags,
      manualOnly: filter.manualOnly,
      sort,
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    }),
    [debouncedQ, filter, page, sort],
  );
  const libQ = useCreativeLibrary(libraryParams);
  // 消费完快照后清掉 history state，避免刷新或再次返回时拿到旧快照
  useEffect(() => {
    if ((location.state as LibraryLocationState | null)?.librarySnapshot) {
      navigate(location.pathname + location.search, { replace: true, state: null });
    }
  }, [location.pathname, location.search, location.state, navigate]);
  // 列表数据回来后恢复离开前的滚动位置（首帧可能仍在校验高度，多试几帧）
  const restoreScrollRef = useRef<number | null>(
    restoreSnapshot && restoreSnapshot.scrollTop > 0 ? restoreSnapshot.scrollTop : null,
  );
  const restoreTimerRef = useRef(0);
  useEffect(() => {
    const top = restoreScrollRef.current;
    if (top === null || !libQ.data) return undefined;
    // 数据回来后布局高度可能还没稳定（任务栏/筛选项稍后补上）：50ms 一次持续重试约 2 秒；
    // 真正滚到位或超时才清掉目标值（StrictMode 的模拟卸载重跑也不会丢）。
    const deadline = Date.now() + 2000;
    const apply = () => {
      window.scrollTo(0, top);
      const reached = Math.abs((window.scrollY || 0) - top) <= 2;
      if (reached || Date.now() >= deadline) {
        restoreScrollRef.current = null;
        return;
      }
      restoreTimerRef.current = window.setTimeout(apply, 50);
    };
    restoreTimerRef.current = window.setTimeout(apply, 0);
    return () => window.clearTimeout(restoreTimerRef.current);
  }, [libQ.data]);
  // 任务全部结束后刷新一次当前列表（分页后轮询只覆盖当前页，页外条目状态变化靠这里兜底）
  const prevActiveJobCountRef = useRef(activeJobCount);
  useEffect(() => {
    if (prevActiveJobCountRef.current > 0 && activeJobCount === 0) {
      void libQ.refetch();
    }
    prevActiveJobCountRef.current = activeJobCount;
  }, [activeJobCount, libQ]);
  const items = useMemo(() => libQ.data?.items ?? [], [libQ.data]);
  const total = libQ.data?.total ?? 0;
  const scopeTotal = libQ.data?.scopeTotal ?? 0;
  const facets = libQ.data?.facets ?? EMPTY_FACETS;
  const compare = libQ.data?.compare ?? EMPTY_COMPARE;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  useEffect(() => {
    if (libQ.data && page > 0 && page * PAGE_SIZE >= libQ.data.total && libQ.data.total > 0) {
      setPageState({ key: filterKey, page: totalPages - 1 });
    }
  }, [libQ.data, page, filterKey, totalPages]);
  /** 归属用户选项与计数（服务端按搜索词过滤后的全部条数统计） */
  const ownerOptions = useMemo(() => {
    const counts = libQ.data?.ownerCounts;
    const mine = counts?.me ?? 0;
    const users = counts?.users ?? [];
    return [
      {
        value: 'me',
        label: subject.name ? `当前用户（${subject.name}）（${mine}）` : `当前用户（${mine}）`,
      },
      { value: 'all', label: `全部用户（${counts?.all ?? 0}）` },
      ...users.map((u) => ({ value: u.id, label: `${u.name || '未知用户'}（${u.count}）` })),
    ];
  }, [libQ.data?.ownerCounts, subject.name]);
  const products = productsQ.data ?? [];
  const competitors = competitorsQ.data ?? [];
  const tagGroups = tagGroupsQ.data ?? [];
  const formGroup = tagGroups.find((g) => g.id === 'g-form');
  const customGroup = tagGroups.find((g) => g.id === 'g-custom');
  const techNames = techniqueTagNames(tagGroups);
  const formNames = formGroup?.tags.map((t) => t.name) ?? [];
  const customNames = customGroup?.tags.map((t) => t.name) ?? [];

  const activeFilterCount =
    filter.productIds.length +
    filter.competitorIds.length +
    (filter.ownership !== 'all' ? 1 : 0) +
    (filter.origin !== 'all' ? 1 : 0) +
    (filter.owner !== 'me' ? 1 : 0) +
    filter.formTags.length +
    filter.techniqueTags.length +
    filter.customTags.length +
    (filter.manualOnly ? 1 : 0);
  const clearSelection = () => {
    selectedCacheRef.current.clear();
    setSelected(new Set());
  };
  const allSelected = items.length > 0 && items.every((i) => selected.has(i.id));

  const toggleSelect = (item: CreativeItemView) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(item.id)) {
        next.delete(item.id);
        selectedCacheRef.current.delete(item.id);
      } else {
        next.add(item.id);
        selectedCacheRef.current.set(item.id, item);
      }
      return next;
    });
  };
  const toggleAll = () => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        items.forEach((i) => {
          next.delete(i.id);
          selectedCacheRef.current.delete(i.id);
        });
        return next;
      }
      items.forEach((i) => {
        next.add(i.id);
        selectedCacheRef.current.set(i.id, i);
      });
      return next;
    });
  };

  const selectedItems = [...selected]
    .map((id) => selectedCacheRef.current.get(id))
    .filter((item): item is CreativeItemView => Boolean(item));
  const canCompare = selected.size === 2 && selectedItems.every((i) => i.status === 'completed' && i.latestReportId);

  const goInsight = () => {
    if (!selected.size) return;
    if (selected.size > 30) {
      toast('AI 洞察最多选 30 条素材', 'warning');
      return;
    }
    const query = new URLSearchParams({ items: [...selected].join(',') });
    navigate('/teardown/ai-insight?' + query.toString());
  };

  const goCompare = () => {
    if (selectedItems.length !== 2) return;
    const [a, b] = selectedItems;
    if (!a.latestReportId || !b.latestReportId) {
      toast('只能对比已完成的视频，请先完成拆解', 'warning');
      return;
    }
    navigate('/teardown/compare?left=' + encodeURIComponent(a.latestReportId) + '&right=' + encodeURIComponent(b.latestReportId));
  };

  return (
    <TeardownShell>
      <PageHeader
        title="创意库"
        meta={
          <span>
            筛选结果 <span className="text-ink">{total}</span> 条 / 当前分类范围 {scopeTotal} 条
          </span>
        }
        actions={
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              icon={<Activity size={13} />}
              onClick={() => navigate('/teardown/jobs')}
            >
              任务进度
            </Button>
            {canManage && (
              <Button
                size="sm"
                variant="ghost"
                icon={<Share2 size={13} />}
                onClick={() => setShareOpen(true)}
              >
                分享
              </Button>
            )}
            {canManage && (
              <Button
                size="sm"
                variant="ghost"
                icon={<Link2 size={13} />}
                onClick={() => {
                  setLinkError('');
                  setLinkOpen(true);
                }}
              >
                单条采集
              </Button>
            )}
            {canManage && (
              <Button
                size="sm"
                variant="ghost"
                icon={<Plug size={13} />}
                onClick={() => {
                  setCaptureRequestId(null);
                  setCaptureOpen(true);
                }}
              >
                采集设备
              </Button>
            )}
            {activeFilterCount > 0 && (
              <Button size="sm" variant="ghost" onClick={() => { setFilter({ ...DEFAULT_LIBRARY_FILTER }); clearSelection(); }}>
                清空筛选（{activeFilterCount}）
              </Button>
            )}
          </div>
        }
      />

      {activeJobCount > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary-line bg-primary-soft/40 px-3 py-2 text-xs text-ink-soft">
          <Activity size={14} className="shrink-0 text-primary-deep" />
          <span className="min-w-0">
            库内有 {activeJobCount} 条任务正在进行
            {activeJobs.length > 0
              ? '（' +
                activeJobs
                  .slice(0, 2)
                  .map((j) => j.title || j.videoId || j.id)
                  .join('、') +
                (activeJobs.length > 2 ? ' 等' : '') +
                '）'
              : ''}
          </span>
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            onClick={() => navigate('/teardown/jobs')}
          >
            查看任务进度
          </Button>
        </div>
      )}

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        {/* 左侧筛选栏 */}
        <aside className="w-full shrink-0 rounded-card border border-line bg-panel p-3 lg:sticky lg:top-4 lg:w-60">
          <button
            type="button"
            onClick={() => setFilter({ ...DEFAULT_LIBRARY_FILTER })}
            className={cn(
              'flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs transition-colors',
              activeFilterCount === 0 ? 'bg-primary text-white' : 'text-ink-soft hover:bg-panel-soft',
            )}
          >
            <span>全部创意</span>
            <span className="font-mono tabular-nums">{scopeTotal}</span>
          </button>

          <div className="mt-3">
            <p className="px-1.5 text-meta font-medium text-ink-mute">产品标签 · 可多选</p>
            <div className="mt-1 max-h-56 overflow-y-auto">
              {products.map((p) => (
                <FilterCheck
                  key={p.id}
                  label={p.name}
                  count={facets.product[p.id] ?? 0}
                  checked={filter.productIds.includes(p.id)}
                  onToggle={() => setFilter((f) => ({ ...f, productIds: toggleIn(f.productIds, p.id) }))}
                />
              ))}
              {(facets.product['__none__'] ?? 0) > 0 && (
                <FilterCheck
                  label="未标产品"
                  count={facets.product['__none__'] ?? 0}
                  checked={filter.productIds.includes('__none__')}
                  onToggle={() => setFilter((f) => ({ ...f, productIds: toggleIn(f.productIds, '__none__') }))}
                />
              )}
            </div>
          </div>

          <div className="mt-3 border-t border-line-soft pt-3">
            <p className="px-1.5 text-meta font-medium text-ink-mute">竞品标签 · 可多选</p>
            <div className="mt-1 max-h-64 overflow-y-auto">
              {competitors
                .filter((c) => c.status === 'active' || (facets.competitor[c.id] ?? 0) > 0)
                .map((c) => (
                  <FilterCheck
                    key={c.id}
                    label={c.status === 'archived' ? c.name + '（已归档）' : c.name}
                    count={facets.competitor[c.id] ?? 0}
                    checked={filter.competitorIds.includes(c.id)}
                    onToggle={() => setFilter((f) => ({ ...f, competitorIds: toggleIn(f.competitorIds, c.id) }))}
                  />
                ))}
              {(facets.competitor['__none__'] ?? 0) > 0 && (
                <FilterCheck
                  label="未归属"
                  count={facets.competitor['__none__'] ?? 0}
                  checked={filter.competitorIds.includes('__none__')}
                  onToggle={() => setFilter((f) => ({ ...f, competitorIds: toggleIn(f.competitorIds, '__none__') }))}
                />
              )}
            </div>
          </div>
        </aside>

        {/* 主区 */}
        <div className="min-w-0 flex-1">
          <Panel className="p-3.5">
            <div className="mb-2.5 flex flex-wrap items-center gap-2">
              <TextInput
                aria-label="搜索创意"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="搜标题 / 编号 / 台词…"
                className="w-60"
              />
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-soft">
                <input
                  type="checkbox"
                  className="h-3.5 w-3.5 accent-cta"
                  checked={filter.manualOnly}
                  onChange={() => setFilter((f) => ({ ...f, manualOnly: !f.manualOnly }))}
                />
                已人工修改
              </label>
              <span className="ml-auto text-xs text-ink-mute">排序</span>
              <Select
                aria-label="排序方式"
                value={sort}
                options={SORT_OPTIONS}
                onChange={(e) => setSort(e.target.value as LibrarySort)}
              />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-ink-mute">内容归属</span>
              <Select
                aria-label="内容归属"
                value={filter.ownership}
                options={OWNERSHIP_OPTIONS}
                onChange={(e) => setFilter((f) => ({ ...f, ownership: e.target.value as LibraryFilter['ownership'] }))}
              />
              <span className="ml-1 text-xs text-ink-mute">采集来源</span>
              <Select
                aria-label="采集来源"
                value={filter.origin}
                options={ORIGIN_OPTIONS}
                onChange={(e) => setFilter((f) => ({ ...f, origin: e.target.value }))}
              />
              <span className="ml-1 text-xs text-ink-mute">手法</span>
              <MultiSelect
                ariaLabel="手法筛选"
                options={techNames.map((n) => ({ value: n, label: n }))}
                value={filter.techniqueTags}
                onChange={(v) => setFilter((f) => ({ ...f, techniqueTags: v }))}
                placeholder="挑一个手法…"
              />
              <span className="ml-1 text-xs text-ink-mute">归属用户</span>
              <Select
                aria-label="归属用户"
                value={filter.owner}
                options={ownerOptions}
                onChange={(e) => setFilter((f) => ({ ...f, owner: e.target.value }))}
              />
            </div>

            {formNames.length > 0 && (
              <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                <span className="mr-1 text-xs text-ink-mute">创意形式</span>
                {formNames.map((name) => {
                  const on = filter.formTags.includes(name);
                  const count = facets.form[name] ?? 0;
                  return (
                    <button
                      key={name}
                      type="button"
                      aria-pressed={on}
                      onClick={() => setFilter((f) => ({ ...f, formTags: toggleIn(f.formTags, name) }))}
                      className={cn(
                        'inline-flex h-7 items-center gap-1 rounded-pill border px-2.5 text-meta transition-colors',
                        on ? 'border-primary bg-primary text-white' : 'border-line bg-panel-soft text-ink-soft hover:border-primary/50 hover:text-ink',
                        count === 0 && !on && 'opacity-50',
                      )}
                    >
                      {name}
                      <span className="font-mono tabular-nums">{count}</span>
                    </button>
                  );
                })}
              </div>
            )}

            {customNames.length > 0 && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <span className="mr-1 text-xs text-ink-mute">自定义</span>
                {customNames.map((name) => {
                  const on = filter.customTags.includes(name);
                  const count = facets.custom[name] ?? 0;
                  return (
                    <button
                      key={name}
                      type="button"
                      aria-pressed={on}
                      onClick={() => setFilter((f) => ({ ...f, customTags: toggleIn(f.customTags, name) }))}
                      className={cn(
                        'inline-flex h-7 items-center gap-1 rounded-pill border px-2.5 text-meta transition-colors',
                        on ? 'border-gold-line bg-warn-soft text-warn-deep' : 'border-line bg-panel-soft text-ink-soft hover:border-gold-line hover:text-ink',
                      )}
                    >
                      {name}
                      <span className="font-mono tabular-nums">{count}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </Panel>

          <LibraryComparePanel compare={compare} total={total} />

          {selected.size > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-primary-line bg-panel px-3 py-2">
              <span className="text-xs text-ink-soft">已选 {selected.size} 条</span>
              <Button
                size="sm"
                variant="primary"
                disabled={!canCompare || !canAnalyze}
                title={!canAnalyze ? '需要拆解权限才能发起对比' : selected.size !== 2 ? '需恰好选择 2 条已完成的视频' : undefined}
                onClick={goCompare}
              >
                拆片对比
              </Button>
              {selected.size !== 2 && <span className="text-meta text-ink-mute">拆片对比需恰好选择 2 条已完成视频</span>}
              {canAnalyze && (
                <Button
                  size="sm"
                  icon={<Layers size={13} />}
                  onClick={() => setBatchOpen(true)}
                >
                  批量开始拆解（{selected.size}）
                </Button>
              )}
              {canAnalyze && (
                <Button
                  size="sm"
                  icon={<Sparkles size={13} />}
                  disabled={selected.size > 30}
                  title={selected.size > 30 ? 'AI 洞察一次最多选 30 条素材' : undefined}
                  onClick={goInsight}
                >
                  交给 AI 洞察（{selected.size}）
                </Button>
              )}
              {canManage && (
                <Button size="sm" icon={<Tags size={13} />} onClick={() => setClassifyOpen(true)}>
                  批量归类（{selected.size}）
                </Button>
              )}
              {selected.size > 30 && (
                <span className="text-meta text-warn-deep">AI 洞察最多选 30 条</span>
              )}
              <Button size="sm" variant="ghost" onClick={clearSelection}>
                取消选择
              </Button>
            </div>
          )}

          <Panel className="mt-3 overflow-hidden p-0">
            {libQ.isLoading ? (
              <div className="flex flex-col gap-2.5 p-4">
                {Array.from({ length: 5 }).map((_, i) => (
                  <Skeleton key={i} className="h-12 w-full" />
                ))}
              </div>
            ) : libQ.isError ? (
              <ErrorState title="创意库加载失败" error={libQ.error} onRetry={() => void libQ.refetch()} />
            ) : total === 0 ? (
              scopeTotal === 0 && activeFilterCount === 0 && !debouncedQ ? (
                <EmptyState
                  icon={<Film size={26} />}
                  title="还没有视频"
                  action={
                    canManage ? (
                      <Button variant="primary" onClick={() => document.getElementById('teardown-new-trigger')?.click()}>
                        新建拆解
                      </Button>
                    ) : undefined
                  }
                />
              ) : (
                <EmptyState
                  icon={<Film size={26} />}
                  title="没有符合条件的视频"
                  action={
                    <Button
                      onClick={() => {
                        setFilter({ ...DEFAULT_LIBRARY_FILTER });
                        clearSelection();
                      }}
                    >
                      清空筛选
                    </Button>
                  }
                />
              )
            ) : (
              <>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[1160px] border-collapse text-left">
                  <thead>
                    <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                      <th className="w-9 px-3 py-2.5">
                        <input
                          type="checkbox"
                          className="h-3.5 w-3.5 accent-cta"
                          aria-label="全选当前页"
                          disabled={!canAnalyze && !canManage}
                          checked={allSelected}
                          onChange={toggleAll}
                        />
                      </th>
                      <th className="min-w-[220px] px-2 py-2.5 font-medium">视频</th>
                      <th className="w-24 px-2 py-2.5 font-medium">竞品</th>
                      <th className="w-36 px-2 py-2.5 font-medium">来源 / 榜单数据</th>
                      <th className="w-20 px-2 py-2.5 font-medium">消耗</th>
                      <th className="w-16 px-2 py-2.5 font-medium">ROI</th>
                      <th className="w-14 px-2 py-2.5 font-medium">时长</th>
                      <th className="w-12 px-2 py-2.5 font-medium">镜头</th>
                      <th className="min-w-[170px] px-2 py-2.5 font-medium">标签</th>
                      <th className="min-w-[220px] px-2 py-2.5 font-medium">结构公式</th>
                      <th className="w-20 px-2 py-2.5 font-medium">状态</th>
                      <th className="w-10 px-2 py-2.5" />
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => {
                      const meta = STATUS_META[item.status];
                      const checked = selected.has(item.id);
                      const product = products.find((p) => p.id === item.productId);
                      const busy = item.status === 'analyzing' || item.status === 'importing';
                      const awaitsSource = awaitsCreativeSource(item);
                      const downloadState = creativeDownloadState(item);
                      const linkDownloading =
                        awaitsSource && (downloadState === 'queued' || downloadState === 'downloading');
                      const linkDownloadFailed = awaitsSource && downloadState === 'failed';
                      const statusLabel = linkDownloading
                        ? '下载中'
                        : linkDownloadFailed
                          ? '下载失败'
                          : awaitsSource
                            ? '待补片'
                            : meta.label;
                      return (
                        <tr
                          key={item.id}
                          className={cn(
                            'cursor-pointer border-b border-line-soft align-top transition-colors last:border-b-0',
                            checked ? 'bg-primary-soft/40' : 'hover:bg-panel-soft/50',
                          )}
                          onClick={() => openItemDetail(item.id)}
                        >
                          <td className="px-3 py-3" onClick={(e) => e.stopPropagation()}>
                            <input
                              type="checkbox"
                              className="h-3.5 w-3.5 accent-cta"
                              aria-label={'选择视频 ' + item.title}
                              disabled={!canAnalyze && !canManage}
                              checked={checked}
                              onChange={() => toggleSelect(item)}
                            />
                          </td>
                          <td className="px-2 py-3">
                            <div className="flex gap-2.5">
                              <LibraryRowCover item={item} />
                              <div className="min-w-0">
                                <button
                                  type="button"
                                  className="line-clamp-2 text-left text-xs font-medium leading-snug text-ink hover:underline"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    openItemDetail(item.id);
                                  }}
                                >
                                  {item.title}
                                </button>
                                <div className="mt-1 flex flex-wrap items-center gap-1">
                                  <Chip>{product?.name ?? '未标产品'}</Chip>
                                </div>
                                <p className="mt-1 text-meta text-ink-mute">
                                  <span className="font-mono tabular-nums">导入 {formatDate(item.createdAt)}</span>
                                  <span> · 归属用户 {item.ownerName || '未知用户'}</span>
                                </p>
                              </div>
                            </div>
                          </td>
                          <td className="px-2 py-3 text-xs text-ink-soft">
                            <span className={item.ownershipKind === 'self' ? 'font-medium text-primary-deep' : ''}>{item.competitorName}</span>
                          </td>
                          <td className="px-2 py-3 text-meta leading-relaxed text-ink-soft">
                            {item.origin === 'upload' ? (
                              <span className="text-ink-mute">—</span>
                            ) : (
                              <>
                                <p>{item.sourceLabel.replace('有米云·', '')}</p>
                                {item.sourceMeta.metrics && <p className="text-ink-mute">{item.sourceMeta.metrics}</p>}
                                {item.sourceMeta.ranking && <p className="text-gold-deep">{item.sourceMeta.ranking}</p>}
                              </>
                            )}
                          </td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                            {formatCost(item.cost)}
                          </td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                            {formatRoi(item.roi)}
                          </td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">{formatClock(item.durationSec)}</td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">{item.shotCount}</td>
                          <td className="px-2 py-3">
                            {item.tags.form.length === 0 && item.tags.technique.length === 0 && item.tags.custom.length === 0 ? (
                              <span className="text-meta text-ink-mute">—</span>
                            ) : (
                              <div className="flex flex-wrap gap-1">
                                {item.tags.form.map((t) => (
                                  <span key={t} className="inline-flex items-center rounded-xs border border-gold-line bg-warn-soft px-1.5 py-px text-meta leading-[16px] text-warn-deep">
                                    {t}
                                  </span>
                                ))}
                                {item.tags.custom.map((t) => (
                                  <span key={'c-' + t} className="inline-flex items-center rounded-xs border border-line bg-panel-soft px-1.5 py-px text-meta leading-[16px] text-ink-soft">
                                    {t}
                                  </span>
                                ))}
                                {item.tags.technique.length > 0 && (
                                  <span className="w-full text-meta leading-snug text-ink-mute">
                                    {item.tags.technique.slice(0, 2).join(' · ')}
                                    {item.tags.technique.length > 2 ? ' 等 ' + item.tags.technique.length + ' 个' : ''}
                                  </span>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="px-2 py-3 text-meta leading-relaxed text-ink-soft">
                            {item.structureFormula ? (
                              <p className="line-clamp-3" title={item.structureFormula}>
                                {item.structureFormula}
                              </p>
                            ) : (
                              <span className="text-ink-mute">—</span>
                            )}
                          </td>
                          <td className="px-2 py-3">
                            <div className="flex flex-col gap-1">
                              <span
                                title={linkDownloadFailed ? item.importError || '自动下载失败' : undefined}
                                className={cn(
                                  'inline-flex items-center gap-1.5 whitespace-nowrap text-meta',
                                  linkDownloading
                                    ? 'text-primary-deep'
                                    : linkDownloadFailed
                                      ? 'text-danger'
                                      : awaitsSource
                                        ? 'text-warn-deep'
                                        : meta.text,
                                )}
                              >
                                <span
                                  className={cn(
                                    'h-1.5 w-1.5 rounded-full',
                                    linkDownloading
                                      ? 'bg-primary'
                                      : linkDownloadFailed
                                        ? 'bg-danger'
                                        : awaitsSource
                                          ? 'bg-warn'
                                          : meta.dot,
                                    (item.status === 'analyzing' || linkDownloading) && 'animate-pulse',
                                  )}
                                />
                                {statusLabel}
                              </span>
                              {item.manualEdited && (
                                <span className="inline-flex w-fit items-center rounded-xs border border-gold-line bg-warn-soft px-1.5 py-px text-meta leading-[16px] text-warn-deep">
                                  人工改过
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-2 py-3" onClick={(e) => e.stopPropagation()}>
                            {canManage && awaitsSource && (
                              <button
                                type="button"
                                aria-label={'上传视频补片 ' + item.title}
                                disabled={backfill.isPending}
                                onClick={() => {
                                  backfillTargetRef.current = item;
                                  backfillInputRef.current?.click();
                                }}
                                className="mr-1 inline-flex h-7 items-center gap-1 rounded-md border border-primary-line px-2 text-meta text-primary-deep transition-colors hover:bg-primary-soft disabled:opacity-40"
                              >
                                <Upload size={13} />
                                补片
                              </button>
                            )}
                            {canManage && (
                            <button
                              type="button"
                              aria-label={'从创意库移除 ' + item.title}
                              disabled={busy || deleteItem.isPending}
                              title={busy ? '拆解或导入中不可移除' : '从创意库移除'}
                              onClick={() => setPendingDelete(item)}
                              className="inline-flex h-7 w-7 items-center justify-center rounded-full text-ink-mute transition-colors hover:bg-danger-soft hover:text-danger disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <Trash2 size={14} />
                            </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft px-3 py-2.5 text-xs text-ink-soft">
                <span>
                  共 <span className="font-mono tabular-nums text-ink">{total}</span> 条 · 本页{' '}
                  <span className="font-mono tabular-nums text-ink">{items.length}</span> 条 · 第{' '}
                  <span className="font-mono tabular-nums text-ink">{page + 1}</span> /{' '}
                  <span className="font-mono tabular-nums text-ink">{totalPages}</span> 页
                </span>
                <div className="flex items-center gap-1.5">
                  <Button size="sm" variant="ghost" disabled={page <= 0} onClick={() => setPage(page - 1)}>
                    上一页
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={page + 1 >= totalPages}
                    onClick={() => setPage(page + 1)}
                  >
                    下一页
                  </Button>
                </div>
              </div>
              </>
            )}
          </Panel>
        </div>
      </div>

      <input
        ref={backfillInputRef}
        type="file"
        accept="video/*"
        aria-label="选择补片视频文件"
        className="sr-only"
        onChange={(e) => {
          const file = e.target.files?.[0];
          const target = backfillTargetRef.current;
          e.target.value = '';
          if (!file || !target) return;
          backfill.mutate(
            { itemId: target.id, file },
            {
              onSuccess: () => toast('视频已补片，正在自动拆解', 'success'),
              onError: (err) =>
                toast(
                  err instanceof Error && err.message ? err.message : '补片失败，请稍后重试',
                  'error',
                ),
            },
          );
        }}
      />

      {shareOpen && (
        <ShareLinksModal
          open
          onClose={() => setShareOpen(false)}
          selectedItems={selectedItems}
          canManage={canManage}
        />
      )}

      <BatchClassifyModal
        open={classifyOpen}
        onClose={() => setClassifyOpen(false)}
        items={selectedItems}
        products={products}
        competitors={competitors}
        onDone={clearSelection}
      />

      <CaptureDevicesModal
        open={captureOpen}
        onClose={closeCaptureModal}
        requestId={captureRequestId}
      />

      <Modal open={linkOpen} onClose={() => setLinkOpen(false)} title="柚柚兔单条采集" width={540}>
        <div className="flex flex-col gap-3 p-4.5">
          <p className="text-meta leading-relaxed text-ink-soft">
            粘贴柚柚兔详情页链接（https://*.douyoyo.com/videoDetails?key=视频ID）。这里只建一条 detail 批次，
            之后在采集扩展的「我的批次」点开始，由扩展领取并解析详情页；原片由服务端下载，或由扩展中转入库。
          </p>
          <FormField label="详情页链接" htmlFor="youyou-detail-link" required error={linkError || undefined}>
            <TextInput
              id="youyou-detail-link"
              value={linkUrl}
              onChange={(e) => setLinkUrl(e.target.value)}
              placeholder="https://xxx.douyoyo.com/videoDetails?key=视频ID"
              maxLength={2000}
            />
          </FormField>
          <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
            <Button size="sm" variant="ghost" onClick={() => setLinkOpen(false)}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={createYouyouLink.isPending}
              onClick={() => {
                const url = linkUrl.trim();
                if (!url) {
                  setLinkError('请粘贴柚柚兔详情页链接');
                  return;
                }
                setLinkError('');
                createYouyouLink.mutate(url, {
                  onSuccess: (batch) => {
                    toast('已建单条批次：' + (batch.name || batch.id) + '，请到采集扩展「我的批次」点开始', 'success');
                    setLinkOpen(false);
                    setLinkUrl('');
                  },
                  onError: (e) => setLinkError(e instanceof Error ? e.message : '建批失败'),
                });
              }}
            >
              建单条批次
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="从创意库移除这条视频？"
        description="只移出创意库及其拆解报告入口，不会删除素材库中的原始文件。"
        details={pendingDelete ? [{ label: '视频', value: pendingDelete.title }, { label: '来源', value: pendingDelete.sourceLabel }] : undefined}
        confirmLabel="移除"
        confirmTone="danger"
        busy={deleteItem.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          const id = pendingDelete.id;
          deleteItem.mutate(id, {
            onSuccess: () => {
              toast('已从创意库移除', 'success');
              setPendingDelete(null);
              setSelected((prev) => {
                const next = new Set(prev);
                next.delete(id);
                return next;
              });
            },
            onError: (e) => toast(e instanceof Error ? e.message : '移除失败', 'error'),
          });
        }}
      />
      {batchOpen && (
        <BatchAnalyzeModal
          open={batchOpen}
          onClose={() => setBatchOpen(false)}
          itemIds={[...selected]}
          onStarted={clearSelection}
        />
      )}
    </TeardownShell>
  );
}
