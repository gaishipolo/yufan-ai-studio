import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { BarChart3, RefreshCw } from 'lucide-react';
import { Button, EmptyState, ErrorState, Pager, Panel, SearchInput, Select, Skeleton } from '@/shared/ui';
import { useCan } from '@/shared/access';
import type { TeardownPerformanceGroupOut, TeardownPerformanceItemOut } from '@/shared/api/schema';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import {
  usePerformanceData,
  usePerformanceGroupDetail,
} from '@app/entities/teardown/api/teardown.queries';
import { cash, fmt, money, pct } from './performanceFormat';
import { PivotPanel } from './PivotPanel';
import { MetricsImportModal } from './MetricsImportModal';
import { VocabModal } from './VocabModal';
import { Cards, DrawerHost, MovieRow } from './PerformanceDrawer';
import { movieFromItem, movieFromOutlook } from './performanceMovie';
import type { Basis, DrawerView } from './drawerTypes';

type Tab = 'analysis' | 'pivot' | 'threshold' | 'materials';
type ByKey = 'frame' | 'start' | 'mid' | 'end';
type SortKey = 'qualified' | 'hit' | 'all' | 'trim' | 'ctr' | 'ratio';

const TABS: { value: Tab; label: string }[] = [
  { value: 'analysis', label: '表现分析' },
  { value: 'pivot', label: '元素透视' },
  { value: 'threshold', label: '阈值复盘' },
  { value: 'materials', label: '素材明细' },
];
const BY_OPTIONS: { value: ByKey; label: string }[] = [
  { value: 'frame', label: '框架组合' },
  { value: 'start', label: '首镜' },
  { value: 'mid', label: '中段' },
  { value: 'end', label: '末镜' },
];
const BY_TITLES: Record<ByKey, string> = {
  frame: '首镜 → 中段 → 末镜',
  start: '首镜功能',
  mid: '中段实测',
  end: '末镜功能',
};
const SORT_COLUMNS: { key: SortKey; label: string; note: string }[] = [
  { key: 'qualified', label: '达标消耗', note: '仅合计过线素材的消耗' },
  { key: 'hit', label: '达标 / 有效', note: '以达标率排序' },
  { key: 'all', label: '整组 ROI', note: '全组成交金额 ÷ 全组消耗' },
  { key: 'trim', label: '去头部 ROI', note: '剔除全组消耗最高的一条后重算' },
  { key: 'ctr', label: '点击率', note: '总点击 ÷ 总展现' },
  { key: 'ratio', label: '最大单片占比', note: '最大达标单片消耗 ÷ 组内达标消耗' },
];

function normalizeCut(value: number): number {
  if (!Number.isFinite(value)) return 2.5;
  return Math.max(0, Math.min(999, Math.round(value * 20) / 20));
}

export default function PerformancePage() {
  const navigate = useNavigate();
  const canManage = useCan('teardown:manage');
  const [tab, setTab] = useState<Tab>('analysis');
  const [basis, setBasis] = useState<Basis>('pay');
  const [duration, setDuration] = useState('all');
  const [scope, setScope] = useState('normal');
  const [productId, setProductId] = useState('');
  const [owner, setOwner] = useState('');
  const [brand, setBrand] = useState('');
  const [firstTag, setFirstTag] = useState('');
  const [midTag, setMidTag] = useState('');
  const [lastTag, setLastTag] = useState('');
  const [structureOpen, setStructureOpen] = useState(false);
  const [threshold, setThreshold] = useState(2.5);
  const [by, setBy] = useState<ByKey>('frame');
  const [minSample, setMinSample] = useState(1);
  const [sort, setSort] = useState<SortKey>('qualified');
  const [dir, setDir] = useState<1 | -1>(-1);
  const [pick, setPick] = useState<string[]>([]);
  const [qInput, setQInput] = useState('');
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('all');
  const [page, setPage] = useState(1);
  const [drawerStack, setDrawerStack] = useState<DrawerView[]>([]);
  const [metricsOpen, setMetricsOpen] = useState(false);
  const [vocabOpen, setVocabOpen] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQ(qInput.trim());
      setPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [qInput]);

  useEffect(() => {
    setPage(1);
    setPick([]);
  }, [basis, duration, scope, productId, owner, brand, firstTag, midTag, lastTag]);

  const baseFilters = useMemo(() => {
    const params: Record<string, unknown> = { duration, scope, basis };
    if (productId) params.productId = productId;
    if (owner) params.owner = owner;
    if (brand) params.brand = brand;
    if (firstTag) params.firstTag = firstTag;
    if (midTag) params.midTag = midTag;
    if (lastTag) params.lastTag = lastTag;
    return params;
  }, [basis, duration, scope, productId, owner, brand, firstTag, midTag, lastTag]);

  const dataParams = useMemo(
    () => ({
      ...baseFilters,
      threshold,
      by,
      minSample,
      q,
      status,
      page,
      pageSize: 24,
    }),
    [baseFilters, threshold, by, minSample, q, status, page],
  );
  const dataQ = usePerformanceData(dataParams);
  const data = dataQ.data;
  const stats = data?.stats;
  const facets = data?.facets;
  const pageItems = data?.items ?? [];
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / 24));
  const netAvailable = stats?.net != null || pageItems.some((item) => item.net != null);
  const basisLabel = basis === 'pay' ? '支付' : '净成交';
  const lastTagFacets = facets?.lastTags ?? [];
  const guideTag = lastTagFacets.includes('引导直播间')
    ? '引导直播间'
    : lastTagFacets.includes('口播引导')
      ? '口播引导'
      : '';
  const presetAvailable = (facets?.midTags ?? []).includes('含实测') && Boolean(guideTag);
  const structureActive = [firstTag, midTag, lastTag].filter(Boolean).length;

  const productOptions = useMemo(() => {
    const list = ((facets?.products ?? []) as { id?: string; name?: string }[]).map((p) => ({
      value: p.id ?? '',
      label: p.name || '未关联产品',
    }));
    return [
      { value: '', label: '全部产品' },
      { value: '__none__', label: '未关联产品' },
      ...list.filter((p) => p.value),
    ];
  }, [facets]);

  const groups = useMemo(() => {
    const list = [...(data?.groups ?? [])];
    list.sort((a, b) => {
      const av = (a as unknown as Record<string, unknown>)[sort];
      const bv = (b as unknown as Record<string, unknown>)[sort];
      const aNum = typeof av === 'number' && Number.isFinite(av);
      const bNum = typeof bv === 'number' && Number.isFinite(bv);
      if (!aNum && !bNum) return 0;
      if (!aNum) return 1;
      if (!bNum) return -1;
      return dir * ((av as number) - (bv as number));
    });
    return list;
  }, [data?.groups, sort, dir]);

  const leader = useMemo(
    () => (data?.groups ?? []).find((g) => (g.hits ?? 0) > 0),
    [data?.groups],
  );
  const leaderDetailQ = usePerformanceGroupDetail(
    { ...baseFilters, by, threshold, key: leader?.key ?? '' },
    Boolean(leader?.key),
  );
  const leaderBig =
    leaderDetailQ.data?.items?.find((it) => it.id === leader?.bigId) ??
    leaderDetailQ.data?.items?.[0];

  const openView = (view: DrawerView) => setDrawerStack((prev) => [...prev, view]);
  const openClipItem = (item: TeardownPerformanceItemOut) =>
    openView({
      type: 'clip',
      itemId: item.id,
      n: item.n,
      initialItem: item,
      basis,
      basisLabel,
      threshold,
    });
  const openClipById = (itemId: string, n?: number) => {
    const found = pageItems.find((it) => it.id === itemId);
    openView({
      type: 'clip',
      itemId,
      n,
      initialItem: found,
      basis,
      basisLabel,
      threshold,
    });
  };
  const openGroup = (g: TeardownPerformanceGroupOut) =>
    openView({
      type: 'group',
      title: BY_TITLES[by] + ' · 组内素材',
      key: g.key ?? '',
      frame: g.frame ?? [],
      params: { ...baseFilters, by, threshold },
      basis,
      basisLabel,
      threshold,
    });
  const chosenGroups = groups.filter((g) => pick.includes(g.key ?? ''));
  const openCompare = () => {
    if (chosenGroups.length !== 2) return;
    openView({
      type: 'compare',
      groups: chosenGroups,
      params: { ...baseFilters, by, threshold },
      basis,
      basisLabel,
      threshold,
    });
  };

  const refetchAll = () => {
    void dataQ.refetch();
  };

  const toggleSort = (key: SortKey) => {
    if (sort === key) setDir((d) => (d === 1 ? -1 : 1));
    else {
      setSort(key);
      setDir(-1);
    }
  };

  const resetFilters = () => {
    setBasis('pay');
    setDuration('all');
    setScope('normal');
    setProductId('');
    setOwner('');
    setBrand('');
    setFirstTag('');
    setMidTag('');
    setLastTag('');
    setStructureOpen(false);
    setThreshold(2.5);
    setBy('frame');
    setMinSample(1);
    setSort('qualified');
    setDir(-1);
    setPick([]);
    setQInput('');
    setQ('');
    setStatus('all');
    setPage(1);
  };

  const maxQualified = Math.max(1, ...groups.map((g) => g.qualified ?? 0));
  const activeNotices = data?.notices ?? [];

  return (
    <TeardownShell>
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-2">
          <div className="flex flex-wrap items-center gap-5">
            {TABS.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => setTab(item.value)}
                className={
                  '-mb-[9px] border-b-2 px-1 py-2 text-sm transition-colors ' +
                  (tab === item.value
                    ? 'border-primary font-semibold text-ink'
                    : 'border-transparent text-ink-mute hover:text-ink')
                }
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-4 text-meta text-ink-mute">
            <button type="button" onClick={() => setMetricsOpen(true)} className="hover:text-gold-deep">
              投放数据
            </button>
            <button type="button" onClick={() => setVocabOpen(true)} className="hover:text-gold-deep">
              元素词表
            </button>
            <button type="button" onClick={refetchAll} className="inline-flex items-center gap-1 hover:text-gold-deep">
              <RefreshCw size={12} /> 刷新
            </button>
          </div>
        </div>

        {tab === 'threshold' ? (
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <h1 className="text-title font-semibold text-ink">阈值复盘</h1>
              <button
                type="button"
                onClick={() => setTab('analysis')}
                className="text-meta text-gold-deep hover:underline"
              >
                返回表现分析
              </button>
            </div>
            <Panel className="flex flex-col gap-3">
              {dataQ.isLoading && !data ? (
                <Skeleton className="h-48 w-full" />
              ) : dataQ.isError ? (
                <ErrorState
                  title="阈值复盘加载失败"
                  error={dataQ.error}
                  onRetry={() => void dataQ.refetch()}
                />
              ) : (
                <>
                  <h2 className="text-base font-semibold text-ink">
                    {basisLabel} ROI · {fmt(threshold, 2)} →{' '}
                    {fmt(data?.outlook?.threshold ?? threshold + 0.1, 2)}
                  </h2>
                  {!stats?.valid ? (
                    <p className="py-8 text-center text-xs text-ink-mute">暂无投放数据</p>
                  ) : (data?.outlook?.count ?? 0) === 0 ? (
                    <p className="py-8 text-center text-xs text-ink-mute">当前范围没有受影响的素材。</p>
                  ) : (
                    <>
                      <Cards
                        items={[
                          ['移出达标范围', (data?.outlook?.count ?? 0) + ' 条'],
                          ['涉及历史消耗', cash(data?.outlook?.loss)],
                        ]}
                      />
                      <div className="flex flex-col">
                        {(data?.outlook?.items ?? []).map((it) => (
                          <MovieRow
                            key={it.itemId}
                            item={movieFromOutlook(it)}
                            showCtr
                            onClick={() =>
                              openView({
                                type: 'clip',
                                itemId: it.itemId,
                                n: it.n,
                                basis,
                                basisLabel,
                                threshold: data?.outlook?.threshold ?? threshold + 0.1,
                              })
                            }
                          />
                        ))}
                      </div>
                    </>
                  )}
                </>
              )}
            </Panel>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="min-w-0">
                <h1 className="text-title font-semibold text-ink">表现分析</h1>
                <div className="mt-1.5 flex flex-wrap items-center gap-2 text-meta text-ink-mute">
                  {data ? (
                    <>
                      <b className="font-medium text-ink-soft">
                        独立素材 {stats?.count ?? 0} 条 · 可算 ROI {stats?.valid ?? 0} 条
                      </b>
                      {(facets?.periods ?? []).length > 0 && (
                        <span>
                          · 统计期{' '}
                          {(facets?.periods ?? []).length > 2
                            ? (facets?.periods ?? []).slice(0, 2).join('、') +
                              ' 等 ' +
                              (facets?.periods ?? []).length +
                              ' 期'
                            : (facets?.periods ?? []).join('、')}
                        </span>
                      )}
                      {(facets?.sources ?? []).length > 0 && (
                        <span>· 来源 {(facets?.sources ?? []).join(' / ')}</span>
                      )}
                      <span>· 口径版本 {data.version}</span>
                      <span>·</span>
                      <button
                        type="button"
                        onClick={() => openView({ type: 'method' })}
                        className="text-gold-deep hover:underline"
                      >
                        样本说明 · {stats?.count ?? 0} 条入选 · {stats?.valid ?? 0} 条可算 ROI ›
                      </button>
                    </>
                  ) : (
                    '加载中…'
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Select
                  aria-label="ROI 口径"
                  value={basis}
                  title={netAvailable ? undefined : '暂无净成交金额，净成交 ROI 待核对'}
                  onChange={(e) => {
                    const next = e.target.value as Basis;
                    if (next === 'net' && !netAvailable) return;
                    setBasis(next);
                  }}
                  options={[
                    { value: 'pay', label: '支付 ROI' },
                    { value: 'net', label: netAvailable ? '净成交 ROI' : '净成交 ROI（待核对）' },
                  ]}
                />
                <Select
                  aria-label="素材时长"
                  value={duration}
                  onChange={(e) => setDuration(e.target.value)}
                  options={[
                    { value: 'all', label: '全部时长' },
                    { value: 'short', label: '25 秒以下' },
                    { value: 'mid', label: '25–40 秒' },
                    { value: 'long', label: '40 秒以上' },
                  ]}
                />
                <Select
                  aria-label="样本口径"
                  value={scope}
                  onChange={(e) => setScope(e.target.value)}
                  options={[
                    { value: 'normal', label: '标准样本' },
                    { value: 'strict', label: '严格样本' },
                  ]}
                />
                <Button
                  size="sm"
                  variant="secondary"
                  aria-expanded={structureOpen}
                  onClick={() => setStructureOpen((v) => !v)}
                >
                  {structureActive ? '结构筛选 · ' + structureActive : '结构筛选'}
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  aria-label="恢复初始设置"
                  title="恢复初始设置"
                  icon={<RefreshCw size={13} />}
                  onClick={resetFilters}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-meta text-ink-mute">
              <b className="font-medium text-ink-soft">素材归类</b>
              <Select
                aria-label="对应产品"
                value={productId}
                onChange={(e) => setProductId(e.target.value)}
                options={productOptions}
              />
              <Select
                aria-label="素材归属"
                value={owner}
                onChange={(e) => {
                  setOwner(e.target.value);
                  if (e.target.value !== 'competitor') setBrand('');
                }}
                options={[
                  { value: '', label: '全部归属' },
                  { value: 'self', label: '自家' },
                  { value: 'competitor', label: '竞品' },
                  { value: 'unknown', label: '待确认' },
                ]}
              />
              <Select
                aria-label="竞品品牌"
                value={brand}
                onChange={(e) => {
                  setBrand(e.target.value);
                  if (e.target.value) setOwner('competitor');
                }}
                options={[
                  { value: '', label: '全部竞品品牌' },
                  ...(facets?.brands ?? []).map((b) => ({ value: b, label: b })),
                ]}
              />
              <span className="ml-auto">
                当前 {stats?.count ?? 0} 条素材 · {stats?.valid ?? 0} 条可算 ROI
              </span>
              <button
                type="button"
                onClick={() => navigate('/teardown/library')}
                className="text-gold-deep hover:underline"
              >
                去创意库归类 ›
              </button>
            </div>

            {structureOpen && (
              <Panel className="flex flex-wrap items-center gap-2 py-3">
                <span className="mr-1 text-meta text-ink-mute">固定条件</span>
                <Select
                  aria-label="首镜功能"
                  value={firstTag}
                  onChange={(e) => setFirstTag(e.target.value)}
                  options={[
                    { value: '', label: '全部首镜功能' },
                    ...(facets?.firstTags ?? []).map((t) => ({ value: t, label: t })),
                  ]}
                />
                <Select
                  aria-label="中段实测"
                  value={midTag}
                  onChange={(e) => setMidTag(e.target.value)}
                  options={[
                    { value: '', label: '全部中段实测' },
                    ...(facets?.midTags ?? []).map((t) => ({ value: t, label: t })),
                  ]}
                />
                <Select
                  aria-label="末镜功能"
                  value={lastTag}
                  onChange={(e) => setLastTag(e.target.value)}
                  options={[
                    { value: '', label: '全部末镜功能' },
                    ...(facets?.lastTags ?? []).map((t) => ({ value: t, label: t })),
                  ]}
                />
                {presetAvailable ? (
                  <button
                    type="button"
                    className="text-meta text-gold-deep hover:underline"
                    onClick={() => {
                      setMidTag('含实测');
                      setLastTag(guideTag);
                      setBy('start');
                      setMinSample(1);
                      setSort('qualified');
                      setDir(-1);
                      setStructureOpen(false);
                    }}
                  >
                    {guideTag === '引导直播间' ? '固定实测和直播间，比较开头' : '固定实测和口播引导，比较开头'}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="text-meta text-gold-deep hover:underline"
                    onClick={() => setMidTag('含实测')}
                  >
                    固定中段实测
                  </button>
                )}
                <button
                  type="button"
                  className="text-meta text-gold-deep hover:underline"
                  onClick={() => {
                    setFirstTag('');
                    setMidTag('');
                    setLastTag('');
                  }}
                >
                  清空结构条件
                </button>
              </Panel>
            )}

            <Panel className="grid grid-cols-2 gap-y-3 px-0 py-4 md:grid-cols-[1.12fr_1.15fr_1fr_1fr_1.1fr] md:items-center">
              <div className="col-span-2 flex flex-col gap-2 px-4 md:col-span-1 md:border-r md:border-line-soft md:px-5">
                <span className="text-xs font-medium text-gold-deep">{basisLabel} ROI 底线</span>
                <div className="flex h-10 items-center justify-between overflow-hidden rounded-lg border border-gold/40 bg-gold/5">
                  <button
                    type="button"
                    aria-label="降低底线 0.05"
                    disabled={threshold <= 0}
                    onClick={() => setThreshold((v) => normalizeCut(v - 0.05))}
                    className="h-full w-10 text-base text-gold-deep hover:bg-gold/10 disabled:opacity-40"
                  >
                    −
                  </button>
                  <input
                    aria-label="ROI 底线"
                    type="number"
                    min={0}
                    max={999}
                    step={0.05}
                    value={threshold}
                    onChange={(e) => {
                      const n = Number(e.target.value);
                      if (Number.isFinite(n)) setThreshold(normalizeCut(n));
                    }}
                    onFocus={(e) => e.target.select()}
                    className="h-full w-full min-w-0 border-0 bg-transparent text-center font-mono text-lg font-semibold tabular-nums text-gold-deep focus:outline-none"
                  />
                  <button
                    type="button"
                    aria-label="提高底线 0.05"
                    disabled={threshold >= 999}
                    onClick={() => setThreshold((v) => normalizeCut(v + 0.05))}
                    className="h-full w-10 text-base text-gold-deep hover:bg-gold/10 disabled:opacity-40"
                  >
                    +
                  </button>
                </div>
              </div>
              <MetricCell
                label="达标素材消耗"
                value={money(stats?.qualified)}
                tone="ok"
                small={'占样本消耗 ' + pct(stats?.qualified, stats?.cost)}
              />
              <MetricCell
                label="单片达标率"
                value={pct(stats?.hits, stats?.valid)}
                small={stats?.valid ? (stats.hits ?? 0) + ' / ' + stats.valid + ' 条素材达标' : '待匹配'}
              />
              <MetricCell
                label={'达标组' + basisLabel + ' ROI'}
                value={fmt(stats?.weighted, 3)}
                small={'全部样本 ' + fmt(stats?.all, 3)}
              />
              <div className="flex min-w-0 flex-col gap-1 px-4 md:px-5">
                <span className="text-xs text-ink-mute">达标组最大单片占比</span>
                <strong
                  className={
                    'font-mono text-2xl font-semibold tabular-nums ' +
                    ((stats?.ratio ?? 0) >= 0.5 ? 'text-warn' : 'text-ink')
                  }
                >
                  {pct(stats?.bigCost, stats?.qualified)}
                </strong>
                <button
                  type="button"
                  disabled={!stats?.bigId}
                  onClick={() => stats?.bigId && openClipById(stats.bigId, stats.bigN ?? undefined)}
                  className="self-start text-left text-meta text-ink-mute underline-offset-2 hover:text-gold-deep hover:underline disabled:cursor-default disabled:no-underline"
                >
                  {stats?.bigId
                    ? '编号 ' + (stats.bigN ?? '—') + ' · ' + money(stats.bigCost) + ' ›'
                    : stats?.valid
                      ? '暂无达标素材'
                      : '待匹配'}
                </button>
              </div>
            </Panel>

            {(stats?.valid ?? 0) === 0 && (
              <Panel>
                <EmptyState
                  title="当前范围内暂无投放数据"
                  description="没有可计算 ROI 的素材（或筛选后为空）。请先在「投放数据」里拉取柚柚兔接口或导入 Excel 报表，再回来复盘。"
                />
              </Panel>
            )}

            {tab === 'pivot' ? (
              <PivotPanel
                baseFilters={baseFilters}
                threshold={threshold}
                terms={data?.terms ?? []}
                canManage={canManage}
                basis={basis}
                basisLabel={basisLabel}
                openDrawer={openView}
              />
            ) : dataQ.isLoading && !data ? (
              <Panel>
                <div className="flex flex-col gap-2.5">
                  {Array.from({ length: 6 }).map((_, i) => (
                    <Skeleton key={i} className="h-12 w-full" />
                  ))}
                </div>
              </Panel>
            ) : dataQ.isError ? (
              <Panel>
                <ErrorState
                  title="表现分析加载失败"
                  error={dataQ.error}
                  onRetry={() => void dataQ.refetch()}
                />
              </Panel>
            ) : tab === 'analysis' ? (
              <div className="flex flex-col gap-4">
                <button
                  type="button"
                  onClick={() => setTab('threshold')}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line-soft bg-panel px-4 py-3 text-left transition-colors hover:border-gold"
                >
                  <span className="text-xs">
                    <b className="font-semibold text-ink">阈值复盘</b>
                    <span className="ml-2 text-ink-mute">查看底线变化影响的素材</span>
                  </span>
                  <strong className="text-meta font-medium text-gold-deep">逐镜对照 ›</strong>
                </button>

                <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.54fr)_minmax(340px,1fr)]">
                  <Panel className="flex flex-col gap-3">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-base font-semibold text-ink">底线与达标消耗</h2>
                      <span className="text-meta text-ink-mute">点击曲线或拖动底线调整</span>
                    </div>
                    <ThresholdCurve
                      points={data?.curve ?? []}
                      threshold={threshold}
                      onPick={(v) => setThreshold(normalizeCut(v))}
                    />
                    <p className="border-t border-line-soft pt-2.5 text-xs leading-relaxed text-ink-soft">
                      {!data?.outlook ? (
                        ''
                      ) : (data.outlook.count ?? 0) > 0 ? (
                        <>
                          底线提高至 <b className="text-ink">{fmt(data.outlook.threshold, 2)}</b>，达标消耗减少{' '}
                          <strong className="text-warn">{cash(data.outlook.loss)}</strong>
                          <button
                            type="button"
                            className="ml-2 text-gold-deep hover:underline"
                            onClick={() =>
                              openView({
                                type: 'loss',
                                outlook: data.outlook ?? {},
                                threshold: data.outlook?.threshold ?? threshold + 0.1,
                                basis,
                                basisLabel,
                                onApply: (v) => setThreshold(normalizeCut(v)),
                              })
                            }
                          >
                            查看这 {data.outlook.count} 条 ›
                          </button>
                        </>
                      ) : (
                        <>
                          底线提高至 <b className="text-ink">{fmt(data.outlook.threshold, 2)}</b>，达标素材不变。
                        </>
                      )}
                    </p>
                  </Panel>

                  <Panel className="flex flex-col gap-3">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-base font-semibold text-ink">
                        达标消耗第一的{by === 'frame' ? '框架' : by === 'start' ? '首镜' : by === 'mid' ? '中段' : '末镜'}
                      </h2>
                      {leader && (
                        <button
                          type="button"
                          className="text-meta text-gold-deep hover:underline"
                          onClick={() => openGroup(leader)}
                        >
                          查看组内 {leader.count} 条 ›
                        </button>
                      )}
                    </div>
                    {!leader ? (
                      <p className="text-xs text-ink-mute">
                        {groups.length ? '暂无达标素材，请调低 ROI 底线。' : '没有满足样本量条件的分组。'}
                      </p>
                    ) : (
                      <>
                        <div className="grid grid-cols-3 gap-2">
                          {[0, 1, 2].map((i) => {
                            const bigImages = leaderBig?.images ?? leader.bigImages ?? [];
                            const img = bigImages[i];
                            const frame = leaderBig?.frame ?? leader.frame ?? [];
                            const shots = leaderBig?.shots ?? [];
                            const shotIdx =
                              i === 0 ? 0 : i === 1 ? Math.floor(Math.max(0, shots.length - 1) / 2) : Math.max(0, shots.length - 1);
                            const shot = shots[shotIdx];
                            return (
                              <button
                                key={i}
                                type="button"
                                disabled={!leader.bigId}
                                onClick={() =>
                                  leader.bigId &&
                                  openView({
                                    type: 'clip',
                                    itemId: leader.bigId,
                                    n: leader.bigN ?? undefined,
                                    initialItem: leaderBig?.id === leader.bigId ? leaderBig : undefined,
                                    startSec: shot?.startSec,
                                    basis,
                                    basisLabel,
                                    threshold,
                                  })
                                }
                                className="relative overflow-hidden rounded-lg border border-line-soft bg-panel-soft text-left transition-colors hover:border-primary disabled:cursor-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                              >
                                {img ? (
                                  <img
                                    src={img}
                                    alt={frame[i] || '关键帧'}
                                    loading="lazy"
                                    decoding="async"
                                    className="h-24 w-full object-cover"
                                  />
                                ) : (
                                  <span className="flex h-24 w-full items-center justify-center text-ink-mute">
                                    <BarChart3 size={18} />
                                  </span>
                                )}
                                {shot && (
                                  <time className="absolute right-1.5 top-1.5 rounded bg-black/60 px-1.5 py-0.5 text-[10px] text-white">
                                    {fmt(shot.startSec, 1)}s
                                  </time>
                                )}
                                <span className="block truncate px-2 py-1.5 text-meta font-medium text-ink-soft">
                                  {frame[i] || '—'}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                        <div className="flex items-center justify-between gap-3 text-meta">
                          <div>
                            <span className="block text-meta text-ink-mute">组内达标消耗</span>
                            <b className="font-mono text-sm tabular-nums text-ok">{money(leader.qualified)}</b>
                          </div>
                          <div>
                            <span className="block text-meta text-ink-mute">达标 / 有效</span>
                            <b className="font-mono text-sm tabular-nums text-ink">
                              {leader.valid ? (leader.hits ?? 0) + ' / ' + leader.valid : '—'}
                            </b>
                          </div>
                          <div>
                            <span className="block text-meta text-ink-mute">整组 ROI</span>
                            <b className="font-mono text-sm tabular-nums text-ink">{fmt(leader.all, 3)}</b>
                          </div>
                          <button
                            type="button"
                            className="text-meta text-gold-deep hover:underline"
                            onClick={() => leader.bigId && openClipById(leader.bigId, leader.bigN ?? undefined)}
                          >
                            编号 {leader.bigN ?? '—'}
                          </button>
                        </div>
                        <p className="border-t border-line-soft pt-2.5 text-xs leading-relaxed text-ink-soft">
                          上图为组内达标消耗最高的素材，
                          {leader.hits === 1
                            ? '仅此 1 条达标，建议补样。'
                            : '占本组达标消耗 ' + pct(leader.bigCost, leader.qualified) + '。'}
                          {(leader.ratio ?? 0) >= 0.5 ? '注意单片影响。' : ''}
                        </p>
                      </>
                    )}
                  </Panel>
                </div>

                <Panel className="overflow-hidden p-0">
                  <div className="flex flex-wrap items-center gap-3 px-5 py-3.5">
                    <h2 className="text-base font-semibold text-ink">表现排行</h2>
                    <div className="flex gap-1 rounded-lg border border-line bg-panel-soft/50 p-0.5">
                      {BY_OPTIONS.map((opt) => (
                        <button
                          key={opt.value}
                          type="button"
                          onClick={() => {
                            setBy(opt.value);
                            setPick([]);
                            setSort('qualified');
                            setDir(-1);
                          }}
                          className={
                            'rounded-md px-2.5 py-1 text-meta transition-colors ' +
                            (by === opt.value
                              ? 'bg-primary font-medium text-white'
                              : 'text-ink-mute hover:text-ink')
                          }
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                    <div className="ml-auto flex flex-wrap items-center gap-2">
                      <Select
                        aria-label="分组样本下限"
                        value={String(minSample)}
                        onChange={(e) => setMinSample(Number(e.target.value))}
                        options={[1, 2, 3, 5].map((n) => ({
                          value: String(n),
                          label: n === 1 ? '不限样本量' : '至少 ' + n + ' 条',
                        }))}
                      />
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={pick.length !== 2}
                        onClick={openCompare}
                      >
                        对比所选
                      </Button>
                    </div>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[900px] border-collapse text-left">
                      <thead>
                        <tr className="border-y border-line bg-panel-soft/60 text-meta text-ink-mute">
                          <th className="w-10 px-4 py-2.5" />
                          <th className="px-2 py-2.5 font-medium">
                            {by === 'frame' ? '首镜 → 中段 → 末镜' : BY_OPTIONS.find((o) => o.value === by)?.label}
                          </th>
                          {SORT_COLUMNS.map((col) => (
                            <th key={col.key} className="px-2 py-2.5 font-medium">
                              <button
                                type="button"
                                title={col.note}
                                className="hover:text-ink"
                                onClick={() => toggleSort(col.key)}
                              >
                                {col.label}
                                {sort === col.key ? (dir === 1 ? ' ↑' : ' ↓') : ''}
                              </button>
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {groups.length === 0 ? (
                          <tr>
                            <td colSpan={8} className="px-4 py-6 text-center text-xs text-ink-mute">
                              当前筛选条件没有匹配分组，请调低样本量下限。
                            </td>
                          </tr>
                        ) : (
                          groups.map((g, index) => {
                            const key = g.key ?? '';
                            const checked = pick.includes(key);
                            return (
                              <tr
                                key={key}
                                onClick={() => openGroup(g)}
                                className="cursor-pointer border-b border-line-soft last:border-b-0 hover:bg-panel-soft/50"
                              >
                                <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                                  <input
                                    type="checkbox"
                                    aria-label={'对比 ' + key}
                                    checked={checked}
                                    disabled={!checked && pick.length >= 2}
                                    onChange={(e) => {
                                      if (e.target.checked) setPick((prev) => [...prev.slice(0, 1), key].slice(0, 2));
                                      else setPick((prev) => prev.filter((v) => v !== key));
                                    }}
                                  />
                                </td>
                                <td className="px-2 py-3">
                                  <div className="flex flex-wrap items-center gap-1">
                                    <span className="min-w-[18px] font-mono text-meta text-ink-mute">
                                      {String(index + 1).padStart(2, '0')}
                                    </span>
                                    {(g.frame ?? []).map((f, i) => (
                                      <span
                                        key={i}
                                        className="rounded-xs border border-line bg-panel-soft px-1.5 py-0.5 text-meta text-ink-soft"
                                      >
                                        {f}
                                      </span>
                                    ))}
                                  </div>
                                </td>
                                <td className="px-2 py-3">
                                  <div className="flex items-center gap-2">
                                    <span className="inline-block h-1.5 w-14 overflow-hidden rounded bg-panel-soft">
                                      <span
                                        className="block h-full rounded bg-ok"
                                        style={{
                                          width: Math.min(100, ((g.qualified ?? 0) / maxQualified) * 100) + '%',
                                        }}
                                      />
                                    </span>
                                    <b className="font-mono text-xs font-medium tabular-nums text-ink">
                                      {money(g.qualified)}
                                    </b>
                                  </div>
                                </td>
                                <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                                  {g.valid ? (g.hits ?? 0) + ' / ' + g.valid : '—'}
                                </td>
                                <td
                                  className={
                                    'px-2 py-3 font-mono text-xs tabular-nums ' +
                                    ((g.all ?? 0) >= threshold ? 'text-ok' : 'text-ink-soft')
                                  }
                                >
                                  {fmt(g.all, 3)}
                                </td>
                                <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                                  {fmt(g.trim, 3)}
                                </td>
                                <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                                  {g.ctr == null ? '—' : fmt(g.ctr * 100, 2) + '%'}
                                </td>
                                <td
                                  className={
                                    'px-2 py-3 font-mono text-xs tabular-nums ' +
                                    ((g.ratio ?? 0) > 0.5 ? 'text-warn' : 'text-ink-soft')
                                  }
                                >
                                  {g.ratio == null ? '—' : fmt(g.ratio * 100, 1) + '%'}
                                </td>
                              </tr>
                            );
                          })
                        )}
                      </tbody>
                    </table>
                  </div>
                  <p className="px-5 py-3 text-meta text-ink-mute">
                    共 {groups.length} 组 · 勾选两组对比。达标消耗只计过线单片，整组 ROI 包含未达标素材，去头部 ROI
                    剔除本组消耗最高的一条。
                  </p>
                </Panel>
              </div>
            ) : (
              <div className="flex flex-col gap-4">
                <Panel className="overflow-hidden p-0">
                  <div className="flex flex-wrap items-center gap-3 px-5 py-3.5">
                    <h2 className="text-base font-semibold text-ink">
                      {data ? '素材明细 · ' + (data.total ?? 0) + ' 条' : '素材明细'}
                    </h2>
                    <div className="ml-auto flex flex-wrap items-center gap-2">
                      <SearchInput
                        aria-label="搜索素材、标签或素材 ID"
                        placeholder="搜索片名、标签、素材 ID"
                        value={qInput}
                        onChange={(e) => setQInput(e.target.value)}
                        wrapperClassName="w-64"
                      />
                      <Select
                        aria-label="是否达标"
                        value={status}
                        onChange={(e) => {
                          setStatus(e.target.value);
                          setPage(1);
                        }}
                        options={[
                          { value: 'all', label: '全部素材' },
                          { value: 'pass', label: '只看达标' },
                          { value: 'fail', label: '只看未达标' },
                          { value: 'pending', label: '只看待匹配' },
                        ]}
                      />
                    </div>
                  </div>
                  {dataQ.isFetching && <span className="px-5 text-meta text-ink-mute">更新中…</span>}
                  {pageItems.length === 0 ? (
                    <EmptyState title="当前条件没有符合的素材" description="请调整搜索词、达标筛选或上方筛选条件。" />
                  ) : (
                    <div className="px-5 pb-2">
                      {pageItems.map((item) => (
                        <MovieRow
                          key={item.id}
                          item={movieFromItem(item)}
                          showCtr
                          onClick={() => openClipItem(item)}
                        />
                      ))}
                    </div>
                  )}
                </Panel>
                <Pager page={page} totalPages={totalPages} busy={dataQ.isFetching} onChange={setPage} />
              </div>
            )}

            <div className="flex flex-col gap-1.5 pb-4 text-center text-meta text-ink-mute">
              {activeNotices.map((notice, i) => (
                <p key={i}>{notice}</p>
              ))}
              <p>
                历史消耗按单片 ROI 筛选，不能用于预测新增预算的回报。
                <button
                  type="button"
                  onClick={() => openView({ type: 'method' })}
                  className="ml-1.5 text-gold-deep hover:underline"
                >
                  查看计算方法
                </button>
              </p>
            </div>
          </>
        )}

        <MetricsImportModal open={metricsOpen} onClose={() => setMetricsOpen(false)} canManage={canManage} />
        <VocabModal open={vocabOpen} onClose={() => setVocabOpen(false)} canManage={canManage} />
        <DrawerHost
          stack={drawerStack}
          setStack={setDrawerStack}
          terms={data?.terms ?? []}
          canManage={canManage}
        />
      </div>
    </TeardownShell>
  );
}

function MetricCell({
  label,
  value,
  small,
  tone,
}: {
  label: string;
  value: string;
  small: string;
  tone?: 'ok';
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1 px-4 md:px-5">
      <span className="text-xs text-ink-mute">{label}</span>
      <strong className={'font-mono text-2xl font-semibold tabular-nums ' + (tone === 'ok' ? 'text-ok' : 'text-ink')}>
        {value}
      </strong>
      <small className="text-meta text-ink-mute">{small}</small>
    </div>
  );
}

function ThresholdCurve({
  points,
  threshold,
  onPick,
}: {
  points: { threshold?: number; qualified?: number }[];
  threshold: number;
  onPick: (value: number) => void;
}) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [dragging, setDragging] = useState(false);
  const validPoints = points.filter(
    (p) => typeof p.threshold === 'number' && typeof p.qualified === 'number',
  ) as { threshold: number; qualified: number }[];
  if (validPoints.length === 0) {
    return <p className="text-xs text-ink-mute">暂无曲线数据</p>;
  }
  const W = 720;
  const H = 220;
  const L = 56;
  const R = 16;
  const T = 16;
  const B = 30;
  const minX = validPoints[0].threshold;
  const maxX = validPoints[validPoints.length - 1].threshold;
  const maxY = Math.max(1, ...validPoints.map((p) => p.qualified));
  const plotW = W - L - R;
  const X = (t: number) => L + (plotW * (t - minX)) / Math.max(1e-9, maxX - minX);
  const Y = (v: number) => H - B - ((H - T - B) * v) / maxY;
  const path = validPoints
    .map((p, i) => (i === 0 ? 'M' : 'L') + X(p.threshold).toFixed(1) + ' ' + Y(p.qualified).toFixed(1))
    .join(' ');
  const areaPath =
    path + ' L' + X(maxX).toFixed(1) + ' ' + (H - B) + ' L' + X(minX).toFixed(1) + ' ' + (H - B) + ' Z';
  const nearest = validPoints.reduce((best, p) =>
    Math.abs(p.threshold - threshold) < Math.abs(best.threshold - threshold) ? p : best,
  );
  const markerX = X(nearest.threshold);
  const markerY = Y(nearest.qualified);

  const pickAt = (clientX: number) => {
    const svg = svgRef.current;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const x = ((clientX - rect.left) * W) / rect.width;
    const ratio = Math.max(0, Math.min(1, (x - L) / plotW));
    onPick(minX + ratio * (maxX - minX));
  };

  return (
    <svg
      ref={svgRef}
      viewBox={'0 0 ' + W + ' ' + H}
      role="slider"
      tabIndex={0}
      aria-label="ROI 底线与达标消耗曲线"
      aria-valuemin={minX}
      aria-valuemax={maxX}
      aria-valuenow={threshold}
      className="h-auto w-full cursor-crosshair touch-none select-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        setDragging(true);
        pickAt(e.clientX);
      }}
      onPointerMove={(e) => {
        if (dragging) pickAt(e.clientX);
      }}
      onPointerUp={(e) => {
        setDragging(false);
        if (e.currentTarget.hasPointerCapture(e.pointerId)) {
          e.currentTarget.releasePointerCapture(e.pointerId);
        }
      }}
      onPointerCancel={() => setDragging(false)}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') {
          e.preventDefault();
          onPick(threshold - 0.05);
        } else if (e.key === 'ArrowRight' || e.key === 'ArrowUp') {
          e.preventDefault();
          onPick(threshold + 0.05);
        }
      }}
    >
      {[0, 1, 2, 3, 4].map((i) => {
        const value = (maxY * i) / 4;
        const y = Y(value);
        return (
          <g key={i}>
            <line x1={L} y1={y} x2={W - R} y2={y} stroke="rgb(var(--c-line))" strokeDasharray="3 4" />
            <text x={L - 8} y={y + 4} textAnchor="end" className="fill-ink-mute text-meta">
              {value >= 10000 ? fmt(value / 10000, 1) + '万' : fmt(value, 0)}
            </text>
          </g>
        );
      })}
      <path d={areaPath} fill="rgb(var(--c-ok))" opacity={0.12} />
      <path d={path} fill="none" stroke="rgb(var(--c-ok))" strokeWidth={2.2} strokeLinejoin="round" />
      {[minX, (minX + maxX) / 2, maxX].map((t, i) => (
        <text
          key={i}
          x={X(t)}
          y={H - 8}
          textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'}
          className="fill-ink-mute text-meta"
        >
          {fmt(t, 1)}
        </text>
      ))}
      <line
        x1={markerX}
        y1={T}
        x2={markerX}
        y2={H - B}
        stroke="rgb(var(--c-primary))"
        strokeWidth={1.4}
        strokeDasharray="4 3"
      />
      <circle cx={markerX} cy={markerY} r={5} fill="rgb(var(--c-primary))" stroke="rgb(var(--c-panel))" strokeWidth={2} />
      <text
        x={Math.min(W - 64, Math.max(L + 8, markerX + 8))}
        y={Math.max(T + 12, markerY - 8)}
        className="fill-ink text-meta"
      >
        {fmt(nearest.threshold, 2)} · {money(nearest.qualified)}
      </text>
    </svg>
  );
}
