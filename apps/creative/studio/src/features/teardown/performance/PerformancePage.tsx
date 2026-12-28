import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Database,
  Info,
  ListFilter,
  RefreshCw,
  Settings2,
} from 'lucide-react';
import {
  Button,
  EmptyState,
  ErrorState,
  Modal,
  Notice,
  PageHeader,
  Pager,
  Panel,
  SearchInput,
  Select,
  Skeleton,
  Tabs,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import type {
  TeardownPerformanceGroupOut,
  TeardownPerformanceItemOut,
  TeardownPerformanceOutlookItemOut,
  TeardownPerformanceShotOut,
  TeardownPerformanceStatsOut,
} from '@/shared/api/schema';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import {
  usePerformanceData,
  usePerformanceGroupDetail,
} from '@app/entities/teardown/api/teardown.queries';
import {
  DIMENSIONS,
  OWNER_LABELS,
  cash,
  fmt,
  money,
  pct,
  sec,
  verdict,
} from './performanceFormat';
import { PivotPanel } from './PivotPanel';
import { ReviewEditorModal, type ReviewContext } from './ReviewEditorModal';
import { MetricsImportModal } from './MetricsImportModal';
import { VocabModal } from './VocabModal';
import { MethodologyModal } from './MethodologyModal';

type Tab = 'analysis' | 'pivot' | 'threshold' | 'materials';
type ByKey = 'frame' | 'start' | 'mid' | 'end';
type SortKey = 'qualified' | 'hit' | 'all' | 'trim' | 'ctr' | 'ratio';

const BY_OPTIONS: { value: ByKey; label: string }[] = [
  { value: 'frame', label: '框架组合' },
  { value: 'start', label: '首镜' },
  { value: 'mid', label: '中段' },
  { value: 'end', label: '末镜' },
];
const SORT_COLUMNS: { key: SortKey; label: string; note: string }[] = [
  { key: 'qualified', label: '达标消耗', note: '仅合计过线素材的消耗' },
  { key: 'hit', label: '达标 / 有效', note: '以达标率排序' },
  { key: 'all', label: '整组 ROI', note: '全组成交金额 ÷ 全组消耗' },
  { key: 'trim', label: '去头部 ROI', note: '剔除全组消耗最高的一条后重算' },
  { key: 'ctr', label: '点击率', note: '总点击 ÷ 总展现' },
  { key: 'ratio', label: '最大单片占比', note: '最大达标单片消耗 ÷ 组内达标消耗' },
];

interface ReviewTarget {
  reportId: string;
  shotIndex: number;
  version: string;
  initialValues: unknown[];
  baseValues: unknown[];
  context?: ReviewContext;
}

function normalizeCut(value: number): number {
  if (!Number.isFinite(value)) return 2.5;
  return Math.max(0, Math.min(999, Math.round(value * 20) / 20));
}

function valueText(values: unknown[] | undefined): string {
  return (values ?? [])
    .map((v, i) => DIMENSIONS[i] + '：' + (Array.isArray(v) ? v.join('、') : String(v ?? '—')))
    .join(' · ');
}

export default function PerformancePage() {
  const navigate = useNavigate();
  const canManage = useCan('teardown:manage');
  const [tab, setTab] = useState<Tab>('analysis');
  const [basis, setBasis] = useState<'pay' | 'net'>('pay');
  const [duration, setDuration] = useState('all');
  const [scope, setScope] = useState('normal');
  const [productId, setProductId] = useState('');
  const [owner, setOwner] = useState('');
  const [brand, setBrand] = useState('');
  const [firstTag, setFirstTag] = useState('');
  const [midTag, setMidTag] = useState('');
  const [lastTag, setLastTag] = useState('');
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
  const [selectedId, setSelectedId] = useState('');
  const [reviewTarget, setReviewTarget] = useState<ReviewTarget | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [groupDetail, setGroupDetail] = useState<{ key: string; frame: string[] } | null>(null);
  const [metricsOpen, setMetricsOpen] = useState(false);
  const [vocabOpen, setVocabOpen] = useState(false);
  const [methodOpen, setMethodOpen] = useState(false);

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
  const selectedItem = pageItems.find((item) => item.id === selectedId) ?? null;
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / 24));
  const netAvailable =
    stats?.net != null || pageItems.some((item) => item.net != null);
  const basisLabel = basis === 'pay' ? '支付' : '净成交';
  const lastTagFacets = facets?.lastTags ?? [];
  // tang 用「引导直播间」；本项目拆解词表对应末镜功能为「口播引导」，优先用真实存在的标签
  const guideTag = lastTagFacets.includes('引导直播间')
    ? '引导直播间'
    : lastTagFacets.includes('口播引导')
      ? '口播引导'
      : '';
  const presetAvailable =
    (facets?.midTags ?? []).includes('含实测') && Boolean(guideTag);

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

  const refetchAll = () => {
    void dataQ.refetch();
  };

  const openItem = (itemId: string) => {
    if (itemId && pageItems.some((item) => item.id === itemId)) {
      setSelectedId(itemId);
    } else if (itemId) {
      navigate('/teardown/items/' + itemId);
    }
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

  const chosenGroups = groups.filter((g) => pick.includes(g.key ?? ''));

  return (
    <TeardownShell>
      <PageHeader
        title="表现分析"
        meta={
          <span>
            {data
              ? '独立素材 ' + (stats?.count ?? 0) + ' 条 · 可算 ROI ' + (stats?.valid ?? 0) + ' 条 · 口径版本 ' + (data.version ?? '') +
                ((facets?.periods ?? []).length
                  ? ' · 统计期 ' + ((facets?.periods ?? []).length > 2
                      ? (facets?.periods ?? []).slice(0, 2).join('、') + ' 等 ' + (facets?.periods ?? []).length + ' 期'
                      : (facets?.periods ?? []).join('、'))
                  : '') +
                ((facets?.sources ?? []).length ? ' · 来源 ' + (facets?.sources ?? []).join(' / ') : '')
              : '加载中…'}
          </span>
        }
        actions={
          <>
            <Button size="sm" icon={<Database size={13} />} onClick={() => setMetricsOpen(true)}>
              投放数据
            </Button>
            <Button size="sm" icon={<Settings2 size={13} />} onClick={() => setVocabOpen(true)}>
              元素词表
            </Button>
            <Button size="sm" icon={<Info size={13} />} onClick={() => setMethodOpen(true)}>
              数据口径
            </Button>
            <Button size="sm" variant="ghost" icon={<RefreshCw size={13} />} onClick={refetchAll}>
              刷新
            </Button>
          </>
        }
      />

      <Panel className="flex flex-col gap-3">
        <div className="flex flex-wrap items-end gap-2">
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            口径
            <Select
              aria-label="ROI 口径"
              value={basis}
              title={netAvailable ? undefined : '暂无净成交金额，净成交 ROI 待核对'}
              onChange={(e) => {
                const next = e.target.value as 'pay' | 'net';
                if (next === 'net' && !netAvailable) return;
                setBasis(next);
              }}
              options={[
                { value: 'pay', label: '支付 ROI' },
                { value: 'net', label: netAvailable ? '净成交 ROI' : '净成交 ROI（待核对）' },
              ]}
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            时长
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
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            样本
            <Select
              aria-label="样本口径"
              value={scope}
              onChange={(e) => setScope(e.target.value)}
              options={[
                { value: 'normal', label: '标准样本' },
                { value: 'strict', label: '严格样本（去重）' },
              ]}
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            素材归类 · 产品
            <Select
              aria-label="对应产品"
              value={productId}
              onChange={(e) => setProductId(e.target.value)}
              options={productOptions}
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            归属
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
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            竞品品牌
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
          </div>
          <Button size="sm" variant="ghost" icon={<RefreshCw size={13} />} onClick={resetFilters}>
            恢复初始设置
          </Button>
          <Button size="sm" variant="ghost" onClick={() => navigate('/teardown/library')}>
            去创意库归类 ›
          </Button>
        </div>
        <div className="flex flex-wrap items-end gap-2 border-t border-line-soft pt-2.5">
          <span className="mb-2 flex items-center gap-1 text-meta text-ink-mute">
            <ListFilter size={12} /> 结构条件
          </span>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            首镜功能
            <Select
              aria-label="首镜功能"
              value={firstTag}
              onChange={(e) => setFirstTag(e.target.value)}
              options={[{ value: '', label: '不限' }, ...(facets?.firstTags ?? []).map((t) => ({ value: t, label: t }))]}
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            中段实测
            <Select
              aria-label="中段实测"
              value={midTag}
              onChange={(e) => setMidTag(e.target.value)}
              options={[{ value: '', label: '不限' }, ...(facets?.midTags ?? []).map((t) => ({ value: t, label: t }))]}
            />
          </div>
          <div className="flex flex-col gap-1 text-meta text-ink-mute">
            末镜功能
            <Select
              aria-label="末镜功能"
              value={lastTag}
              onChange={(e) => setLastTag(e.target.value)}
              options={[{ value: '', label: '不限' }, ...(facets?.lastTags ?? []).map((t) => ({ value: t, label: t }))]}
            />
          </div>
          {presetAvailable ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setMidTag('含实测');
                setLastTag(guideTag);
                setBy('start');
                setMinSample(1);
                setSort('qualified');
                setDir(-1);
              }}
            >
              {guideTag === '引导直播间' ? '固定实测和直播间，比较开头' : '固定实测和口播引导，比较开头'}
            </Button>
          ) : (
            <Button size="sm" variant="ghost" onClick={() => setMidTag('含实测')}>
              固定中段实测
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setFirstTag('');
              setMidTag('');
              setLastTag('');
            }}
          >
            清空结构条件
          </Button>
          <button
            type="button"
            onClick={() => setMethodOpen(true)}
            className="ml-auto mb-1.5 text-meta text-ink-mute underline-offset-2 hover:text-ink hover:underline"
          >
            {data ? '当前 ' + (stats?.count ?? 0) + ' 条素材 · ' + (stats?.valid ?? 0) + ' 条可算 ROI ›' : ''}
          </button>
        </div>
      </Panel>

      <Tabs
        items={[
          { value: 'analysis', label: '表现分析' },
          { value: 'pivot', label: '元素透视' },
          { value: 'threshold', label: '阈值复盘' },
          { value: 'materials', label: '素材明细' },
        ]}
        value={tab}
        onChange={(v) => setTab(v as Tab)}
      />

      {tab === 'pivot' ? (
        <PivotPanel
          baseFilters={baseFilters}
          threshold={threshold}
          terms={data?.terms ?? []}
          canManage={canManage}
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
          <ErrorState title="表现分析加载失败" error={dataQ.error} onRetry={() => void dataQ.refetch()} />
        </Panel>
      ) : tab === 'analysis' ? (
        <>
          <Panel className="flex flex-col gap-4">
            <div className="flex flex-wrap items-end gap-4">
              <div className="flex flex-col gap-1">
                <span className="text-meta text-ink-mute">{basisLabel} ROI 底线</span>
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    aria-label="降低底线 0.05"
                    disabled={threshold <= 0}
                    onClick={() => setThreshold((v) => normalizeCut(v - 0.05))}
                  >
                    −
                  </Button>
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
                    className="h-8 w-24 rounded-lg border border-line bg-panel px-2.5 font-mono text-xs tabular-nums text-ink focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/70"
                  />
                  <Button
                    size="sm"
                    aria-label="提高底线 0.05"
                    disabled={threshold >= 999}
                    onClick={() => setThreshold((v) => normalizeCut(v + 0.05))}
                  >
                    +
                  </Button>
                </div>
              </div>
              <div className="flex flex-1 flex-wrap gap-x-8 gap-y-3">
                <div className="flex flex-col gap-0.5">
                  <span className="text-meta text-ink-mute">达标素材消耗</span>
                  <strong className="font-mono text-lead font-medium tabular-nums text-ok">{money(stats?.qualified)}</strong>
                  <small className="text-meta text-ink-mute">占样本消耗 {pct(stats?.qualified, stats?.cost)}</small>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-meta text-ink-mute">单片达标率</span>
                  <strong className="font-mono text-lead font-medium tabular-nums text-ink">{pct(stats?.hits, stats?.valid)}</strong>
                  <small className="text-meta text-ink-mute">
                    {stats?.valid ? (stats.hits ?? 0) + ' / ' + stats.valid + ' 条素材达标' : '待匹配'}
                  </small>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-meta text-ink-mute">达标组{basisLabel} ROI</span>
                  <strong className="font-mono text-lead font-medium tabular-nums text-ink">{fmt(stats?.weighted, 3)}</strong>
                  <small className="text-meta text-ink-mute">全部样本 {fmt(stats?.all, 3)}</small>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-meta text-ink-mute">达标组最大单片占比</span>
                  <strong className={'font-mono text-lead font-medium tabular-nums ' + ((stats?.ratio ?? 0) >= 0.5 ? 'text-warn' : 'text-ink')}>
                    {pct(stats?.bigCost, stats?.qualified)}
                  </strong>
                  <button
                    type="button"
                    className="text-left text-meta text-ink-mute underline-offset-2 hover:text-ink hover:underline disabled:cursor-default disabled:no-underline"
                    disabled={!stats?.bigId}
                    onClick={() => stats?.bigId && openItem(stats.bigId)}
                  >
                    {stats?.bigId ? '编号 ' + (stats.bigN ?? '—') + ' · ' + money(stats.bigCost) + ' ›' : stats?.valid ? '暂无达标素材' : '待匹配'}
                  </button>
                </div>
              </div>
            </div>
            {(stats?.valid ?? 0) === 0 && (
              <Notice tone="warning" title="当前范围内暂无投放数据">
                没有可计算 ROI 的素材（或筛选后为空）。请先在「投放数据」里拉取柚柚兔接口或导入 Excel 报表，再回来复盘。
              </Notice>
            )}
          </Panel>

          {(stats?.valid ?? 0) > 0 && (
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1.4fr_1fr]">
              <Panel className="flex flex-col gap-3">
                <div className="flex items-baseline justify-between gap-2">
                  <h2 className="text-lead font-semibold text-ink">底线与达标消耗</h2>
                  <span className="text-meta text-ink-mute">点击曲线或拖动底线调整</span>
                </div>
                <ThresholdCurve points={data?.curve ?? []} threshold={threshold} onPick={(v) => setThreshold(normalizeCut(v))} />
                <p className="text-xs text-ink-soft">
                  {!data?.outlook
                    ? ''
                    : (data.outlook.count ?? 0) > 0
                      ? '底线提高至 ' + fmt(data.outlook.threshold, 2) + '，达标消耗减少 ' + money(data.outlook.loss) + '。'
                      : '底线提高至 ' + fmt(data.outlook.threshold, 2) + '，达标素材不变。'}
                  {(data?.outlook?.count ?? 0) > 0 && (
                    <button
                      type="button"
                      className="ml-2 text-xs text-gold-deep underline-offset-2 hover:underline"
                      onClick={() => setTab('threshold')}
                    >
                      查看这 {data?.outlook?.count} 条 ›
                    </button>
                  )}
                </p>
              </Panel>
              <Panel className="flex flex-col gap-3">
                <div className="flex items-baseline justify-between gap-2">
                  <h2 className="text-lead font-semibold text-ink">
                    达标消耗第一的{by === 'frame' ? '框架' : by === 'start' ? '首镜' : by === 'mid' ? '中段' : '末镜'}
                  </h2>
                  {leader && (
                    <button
                      type="button"
                      className="text-meta text-gold-deep hover:underline"
                      onClick={() => setGroupDetail({ key: leader.key ?? '', frame: leader.frame ?? [] })}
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
                    <div className="flex flex-wrap items-center gap-1.5">
                      {(leader.frame ?? []).map((f, i) => (
                        <span key={i} className="rounded-xs border border-line bg-panel-soft px-2 py-1 text-meta text-ink-soft">
                          {f}
                        </span>
                      ))}
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div className="flex flex-col">
                        <span className="text-meta text-ink-mute">组内达标消耗</span>
                        <b className="font-mono text-xs tabular-nums text-ok">{money(leader.qualified)}</b>
                      </div>
                      <div className="flex flex-col">
                        <span className="text-meta text-ink-mute">达标 / 有效</span>
                        <b className="font-mono text-xs tabular-nums text-ink">{leader.hits ?? 0} / {leader.valid ?? 0}</b>
                      </div>
                      <div className="flex flex-col">
                        <span className="text-meta text-ink-mute">整组 ROI</span>
                        <b className="font-mono text-xs tabular-nums text-ink">{fmt(leader.all, 3)}</b>
                      </div>
                    </div>
                    <p className="text-meta leading-relaxed text-ink-soft">
                      组内达标消耗最高：{leader.bigTitle || '编号 ' + (leader.bigN ?? '—')}
                      {(leader.hits ?? 0) === 1 ? '，仅此 1 条达标，建议补样。' : '，占本组达标消耗 ' + pct(leader.bigCost, leader.qualified) + '。'}
                      {(leader.ratio ?? 0) >= 0.5 ? '注意单片影响较大。' : ''}
                    </p>
                    {(leader.bigImages ?? []).length > 0 && (
                      <div className="flex gap-2">
                        {(leader.bigImages ?? []).slice(0, 3).map((src, i) => (
                          <button
                            key={i}
                            type="button"
                            title={leader.bigTitle || '编号 ' + (leader.bigN ?? '—')}
                            onClick={() => leader.bigId && openItem(leader.bigId ?? '')}
                            className="overflow-hidden rounded-lg border border-line-soft hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                          >
                            <img
                              src={src}
                              alt={'达标消耗最高素材关键帧 ' + (i + 1)}
                              className="h-16 w-24 object-cover"
                            />
                          </button>
                        ))}
                      </div>
                    )}
                    {leader.bigId && (
                      <Button size="sm" onClick={() => openItem(leader.bigId ?? '')}>
                        看原片 · 编号 {leader.bigN}
                      </Button>
                    )}
                  </>
                )}
              </Panel>
            </div>
          )}

          <Panel className="flex flex-col gap-3 overflow-hidden p-0">
            <div className="flex flex-wrap items-center gap-2 px-4.5 pt-4.5">
              <h2 className="text-lead font-semibold text-ink">表现排行</h2>
              <div className="flex flex-wrap gap-1.5">
                {BY_OPTIONS.map((opt) => (
                  <Button
                    key={opt.value}
                    size="sm"
                    variant={by === opt.value ? 'primary' : 'secondary'}
                    onClick={() => setBy(opt.value)}
                  >
                    {opt.label}
                  </Button>
                ))}
              </div>
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <div className="text-meta text-ink-mute">
                  样本下限{' '}
                  <Select
                    aria-label="分组样本下限"
                    value={String(minSample)}
                    onChange={(e) => setMinSample(Number(e.target.value))}
                    options={[1, 2, 3, 5].map((n) => ({ value: String(n), label: n === 1 ? '不限' : '至少 ' + n + ' 条' }))}
                  />
                </div>
                <Button
                  size="sm"
                  variant="primary"
                  disabled={pick.length !== 2}
                  onClick={() => setCompareOpen(true)}
                >
                  对比所选 {pick.length}/2
                </Button>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] border-collapse text-left">
                <thead>
                  <tr className="border-y border-line bg-panel-soft/60 text-meta text-ink-mute">
                    <th className="w-10 px-3 py-2.5" />
                    <th className="px-2 py-2.5 font-medium">
                      {by === 'frame' ? '首镜 → 中段 → 末镜' : BY_OPTIONS.find((o) => o.value === by)?.label}
                    </th>
                    {SORT_COLUMNS.map((col) => (
                      <th key={col.key} className="px-2 py-2.5 font-medium">
                        <button type="button" title={col.note} className="hover:text-ink" onClick={() => toggleSort(col.key)}>
                          {col.label}
                          {sort === col.key ? (dir === 1 ? ' ↑' : ' ↓') : ''}
                        </button>
                      </th>
                    ))}
                    <th className="px-3 py-2.5 font-medium">明细</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="px-4 py-6 text-center text-xs text-ink-mute">
                        当前筛选条件没有匹配分组，请调低样本量下限。
                      </td>
                    </tr>
                  ) : (
                    groups.map((g, index) => {
                      const key = g.key ?? '';
                      const checked = pick.includes(key);
                      return (
                        <tr key={key} className="border-b border-line-soft last:border-b-0 hover:bg-panel-soft/40">
                          <td className="px-3 py-3">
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
                              <span className="font-mono text-meta text-ink-mute">{String(index + 1).padStart(2, '0')}</span>
                              {(g.frame ?? []).map((f, i) => (
                                <span key={i} className="rounded-xs border border-line bg-panel-soft px-1.5 py-0.5 text-meta text-ink-soft">
                                  {f}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink">{money(g.qualified)}</td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                            {g.valid ? (g.hits ?? 0) + ' / ' + g.valid : '—'}
                          </td>
                          <td className={'px-2 py-3 font-mono text-xs tabular-nums ' + ((g.all ?? 0) * 100 >= threshold * 100 ? 'text-ok' : 'text-ink-soft')}>
                            {fmt(g.all, 3)}
                          </td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">{fmt(g.trim, 3)}</td>
                          <td className="px-2 py-3 font-mono text-xs tabular-nums text-ink-soft">
                            {g.ctr == null ? '—' : fmt(g.ctr * 100, 2) + '%'}
                          </td>
                          <td className={'px-2 py-3 font-mono text-xs tabular-nums ' + ((g.ratio ?? 0) > 0.5 ? 'text-warn' : 'text-ink-soft')}>
                            {g.ratio == null ? '—' : fmt(g.ratio * 100, 1) + '%'}
                          </td>
                          <td className="px-3 py-3">
                            <button type="button" className="text-meta text-gold-deep hover:underline" onClick={() => setGroupDetail({ key: g.key ?? '', frame: g.frame ?? [] })}>
                              明细 ›
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
            <p className="px-4.5 pb-3 text-meta text-ink-mute">
              共 {groups.length} 组 · 勾选两组对比。达标消耗只计过线单片，整组 ROI 包含未达标素材，去头部 ROI 剔除本组消耗最高的一条。
            </p>
          </Panel>
        </>
      ) : tab === 'threshold' ? (
        <div className="flex flex-col gap-4">
          <Panel className="flex flex-col gap-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div className="flex flex-col gap-1">
                <h2 className="text-lead font-semibold text-ink">阈值复盘</h2>
                <p className="text-meta text-ink-mute">
                  比较当前底线与底线 +0.1 下会掉出达标的素材；历史消耗按单片 ROI 筛选，不能用于预测新增预算回报。
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="text-meta text-ink-mute">底线</span>
                <Button size="sm" aria-label="降低底线 0.05" onClick={() => setThreshold((v) => normalizeCut(v - 0.05))}>−</Button>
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
                  className="h-8 w-24 rounded-lg border border-line bg-panel px-2.5 font-mono text-xs tabular-nums text-ink"
                />
                <Button size="sm" aria-label="提高底线 0.05" onClick={() => setThreshold((v) => normalizeCut(v + 0.05))}>+</Button>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                <span className="text-meta text-ink-mute">当前底线 {fmt(threshold, 2)}</span>
                <b className="mt-1 block font-mono text-lead font-medium tabular-nums text-ok">{money(stats?.qualified)}</b>
                <small className="text-meta text-ink-mute">达标 {(stats?.hits ?? 0)} / 有效 {(stats?.valid ?? 0)}</small>
              </div>
              <div className="rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                <span className="text-meta text-ink-mute">底线提高至 {fmt(data?.outlook?.threshold ?? threshold + 0.1, 2)}</span>
                <b className="mt-1 block font-mono text-lead font-medium tabular-nums text-ink">{money(data?.outlook?.qualified)}</b>
                <small className="text-meta text-ink-mute">达标消耗将减少 {money(data?.outlook?.loss)}</small>
                <button
                  type="button"
                  className="mt-1.5 block text-meta text-gold-deep underline-offset-2 hover:underline"
                  onClick={() => setThreshold(normalizeCut(data?.outlook?.threshold ?? threshold + 0.1))}
                >
                  应用此底线 ›
                </button>
              </div>
              <div className="rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                <span className="text-meta text-ink-mute">受影响素材</span>
                <b className="mt-1 block font-mono text-lead font-medium tabular-nums text-ink">{data?.outlook?.count ?? 0} 条</b>
                <small className="text-meta text-ink-mute">当前达标、上调后不达标</small>
              </div>
            </div>
          </Panel>
          {(stats?.valid ?? 0) > 0 && (
            <Panel className="flex flex-col gap-2">
              <h2 className="text-lead font-semibold text-ink">底线与达标消耗</h2>
              <ThresholdCurve points={data?.curve ?? []} threshold={threshold} onPick={(v) => setThreshold(normalizeCut(v))} />
            </Panel>
          )}
          <Panel className="overflow-hidden p-0">
            <div className="border-b border-line-soft px-4.5 py-3 text-xs font-semibold text-ink">
              受影响的素材（{data?.outlook?.count ?? 0} 条）
            </div>
            {(data?.outlook?.items ?? []).length === 0 ? (
              <div className="p-5 text-center text-xs text-ink-mute">
                底线提高 0.1 后达标素材不变，没有素材掉出达标。
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] border-collapse text-left">
                  <thead>
                    <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                      <th className="px-4 py-2.5 font-medium">编号</th>
                      <th className="px-3 py-2.5 font-medium">标题</th>
                      <th className="px-3 py-2.5 font-medium">消耗</th>
                      <th className="px-3 py-2.5 font-medium">成交金额</th>
                      <th className="px-3 py-2.5 font-medium">ROI</th>
                      <th className="px-3 py-2.5 font-medium">当前状态</th>
                      <th className="px-3 py-2.5 font-medium">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(data?.outlook?.items ?? []).map((item: TeardownPerformanceOutlookItemOut) => (
                      <tr key={item.itemId} className="border-b border-line-soft last:border-b-0 hover:bg-panel-soft/40">
                        <td className="px-4 py-2.5 font-mono text-xs text-ink">{item.n}</td>
                        <td className="max-w-[260px] truncate px-3 py-2.5 text-xs text-ink">{item.title}</td>
                        <td className="px-3 py-2.5 font-mono text-xs tabular-nums text-ink-soft">{cash(item.cost)}</td>
                        <td className="px-3 py-2.5 font-mono text-xs tabular-nums text-ink-soft">{cash(item.pay)}</td>
                        <td className="px-3 py-2.5 font-mono text-xs tabular-nums text-ink-soft">{fmt(item.roi, 3)}</td>
                        <td className="px-3 py-2.5 text-xs text-ok">{verdict(item.status)}</td>
                        <td className="px-3 py-2.5">
                          <button type="button" className="text-meta text-gold-deep hover:underline" onClick={() => openItem(item.itemId)}>
                            查看 ›
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <Panel className="flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-col gap-1">
              <h2 className="text-lead font-semibold text-ink">
                {data ? '素材明细 · ' + (data.total ?? 0) + ' 条' : '素材明细'}
              </h2>
              <span className="text-meta text-ink-mute">
                {stats?.valid ? '按消耗排序 · 可算 ROI ' + stats.valid + ' 条' : '暂无投放数据，按消耗排序'}
              </span>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <SearchInput
                aria-label="搜索素材、标签或素材 ID"
                placeholder="搜索片名、标签、素材 ID"
                value={qInput}
                onChange={(e) => setQInput(e.target.value)}
                wrapperClassName="w-64"
              />
              <div className="flex flex-col gap-1 text-meta text-ink-mute">
                达标筛选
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
          </Panel>
          {dataQ.isFetching && <span className="text-meta text-ink-mute">更新中…</span>}
          {pageItems.length === 0 ? (
            <Panel>
              <EmptyState title="当前条件没有符合的素材" description="请调整搜索词、达标筛选或上方筛选条件。" />
            </Panel>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
              {pageItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedId(item.id)}
                  className="flex flex-col gap-2.5 rounded-card border border-line-soft bg-panel p-3 text-left transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  <div className="flex gap-3">
                    {item.images?.[0] ? (
                      <img
                        src={item.images[0]}
                        alt={'编号 ' + item.n + ' 关键帧'}
                        className="h-20 w-32 shrink-0 rounded-lg bg-panel-soft object-cover"
                      />
                    ) : (
                      <div className="flex h-20 w-32 shrink-0 items-center justify-center rounded-lg bg-panel-soft text-ink-mute">
                        <BarChart3 size={20} />
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <h3 className="truncate text-xs font-semibold text-ink">{item.title || '未命名素材'}</h3>
                      <p className="mt-0.5 truncate text-meta text-ink-mute">
                        {['编号 ' + item.n, item.product || '未关联产品', OWNER_LABELS[item.owner ?? 'unknown'] ?? '待确认', item.brand]
                          .filter(Boolean)
                          .join(' · ')}
                      </p>
                      <p className="mt-0.5 truncate text-meta text-ink-mute">
                        {sec(item.dur)} · {(item.shots ?? []).length} 镜头 · {item.source || '待匹配'}
                        {item.duplicate ? ' · 重复文件' : ''}
                      </p>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {(item.frame ?? []).map((f, i) => (
                          <span key={i} className="rounded-xs border border-line bg-panel-soft px-1.5 py-0.5 text-meta text-ink-soft">
                            {f}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-end justify-between gap-2 border-t border-line-soft pt-2">
                    <div className="flex flex-col">
                      <span className="text-meta text-ink-mute">消耗</span>
                      <b className="font-mono text-xs tabular-nums text-ink">{cash(item.cost)}</b>
                    </div>
                    <div className="flex flex-col">
                      <span className="text-meta text-ink-mute">点击率</span>
                      <b className="font-mono text-xs tabular-nums text-ink-soft">{item.clicks != null && item.shows ? fmt((item.clicks / item.shows) * 100, 2) + '%' : '—'}</b>
                    </div>
                    <div className="flex flex-col items-end">
                      <span className="text-meta text-ink-mute">ROI · {verdict(item.status)}</span>
                      <b className={'font-mono text-xs tabular-nums ' + (item.status === 'pass' ? 'text-ok' : 'text-ink-mute')}>
                        {fmt(item.roi, 3)}
                      </b>
                    </div>
                  </div>
                </button>
              ))}
            </div>
          )}
          <Pager page={page} totalPages={totalPages} busy={dataQ.isFetching} onChange={setPage} />
        </div>
      )}

      {(data?.notices ?? []).length > 0 && (
        <Panel className="flex flex-col gap-1.5">
          {(data?.notices ?? []).map((notice, i) => (
            <p key={i} className="text-meta leading-relaxed text-ink-mute">
              {notice}
            </p>
          ))}
          <button
            type="button"
            className="self-start text-meta text-gold-deep underline-offset-2 hover:underline"
            onClick={() => setMethodOpen(true)}
          >
            查看数据口径 ›
          </button>
        </Panel>
      )}

      {selectedItem && (
        <ItemModal
          item={selectedItem}
          basisLabel={basisLabel}
          canManage={canManage}
          onClose={() => setSelectedId('')}
          onReview={(target) => setReviewTarget(target)}
          onGoDetail={() => navigate('/teardown/items/' + selectedItem.id)}
        />
      )}

      {reviewTarget && (
        <ReviewEditorModal
          open
          onClose={() => setReviewTarget(null)}
          reportId={reviewTarget.reportId}
          shotIndex={reviewTarget.shotIndex}
          version={reviewTarget.version}
          initialValues={reviewTarget.initialValues}
          baseValues={reviewTarget.baseValues}
          terms={data?.terms ?? []}
          dimensions={DIMENSIONS}
          canManage={canManage}
          title={'元素复核 · 镜头 ' + reviewTarget.shotIndex}
          context={reviewTarget.context}
          onSaved={() => void dataQ.refetch()}
        />
      )}

      {groupDetail && (
        <GroupDetailModal
          group={groupDetail}
          params={{ ...baseFilters, by, threshold, basis }}
          basisLabel={basisLabel}
          onClose={() => setGroupDetail(null)}
          onOpenItem={(itemId) => {
            setGroupDetail(null);
            openItem(itemId);
          }}
        />
      )}

      {compareOpen && chosenGroups.length === 2 && (
        <Modal open onClose={() => setCompareOpen(false)} title="两组对比" width={720}>
          <div className="flex flex-col gap-3 p-4.5">
            <div className="grid grid-cols-2 gap-3">
              {chosenGroups.map((g, i) => (
                <div key={g.key ?? i} className="flex gap-2.5 rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
                  {g.bigImages?.[0] ? (
                    <button
                      type="button"
                      disabled={!g.bigId}
                      onClick={() => {
                        if (g.bigId) {
                          setCompareOpen(false);
                          openItem(g.bigId);
                        }
                      }}
                      className="shrink-0 overflow-hidden rounded border border-line-soft hover:border-primary disabled:cursor-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                    >
                      <img src={g.bigImages[0]} alt={(i === 0 ? 'A' : 'B') + ' 组代表片关键帧'} className="h-16 w-24 object-cover" />
                    </button>
                  ) : (
                    <div className="flex h-16 w-24 shrink-0 items-center justify-center rounded bg-panel-soft text-meta text-ink-mute">
                      暂无代表片
                    </div>
                  )}
                  <div className="min-w-0 flex-1 text-meta">
                    <div className="font-medium text-ink">{i === 0 ? 'A' : 'B'} · {g.frame?.join(' → ') || g.key}</div>
                    <div className="mt-0.5 truncate text-ink-mute">{g.bigTitle || '编号 ' + (g.bigN ?? '—')}</div>
                    <div className="mt-0.5 text-ink-soft">达标消耗 {money(g.qualified)} · ROI {fmt(g.all, 3)}</div>
                  </div>
                </div>
              ))}
            </div>
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-line text-meta text-ink-mute">
                  <th className="py-2 pr-2 font-medium">指标</th>
                  <th className="px-2 py-2 font-medium">A · {chosenGroups[0].key}</th>
                  <th className="px-2 py-2 font-medium">B · {chosenGroups[1].key}</th>
                </tr>
              </thead>
              <tbody>
                {compareRows(chosenGroups[0], chosenGroups[1]).map(([label, a, b]) => (
                  <tr key={label} className="border-b border-line-soft last:border-b-0">
                    <td className="py-2 pr-2 text-ink-mute">{label}</td>
                    <td className="px-2 py-2 font-mono tabular-nums text-ink">{a}</td>
                    <td className="px-2 py-2 font-mono tabular-nums text-ink">{b}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="flex justify-end border-t border-line-soft pt-3">
              <Button size="sm" variant="ghost" onClick={() => setCompareOpen(false)}>
                关闭
              </Button>
            </div>
          </div>
        </Modal>
      )}

      <MetricsImportModal open={metricsOpen} onClose={() => setMetricsOpen(false)} canManage={canManage} />
      <VocabModal open={vocabOpen} onClose={() => setVocabOpen(false)} canManage={canManage} />
      <MethodologyModal open={methodOpen} onClose={() => setMethodOpen(false)} />
    </TeardownShell>
  );
}

function GroupDetailModal({
  group,
  params,
  basisLabel,
  onClose,
  onOpenItem,
}: {
  group: { key: string; frame: string[] };
  params: Record<string, unknown>;
  basisLabel: string;
  onClose: () => void;
  onOpenItem: (itemId: string) => void;
}) {
  const q = usePerformanceGroupDetail({ ...params, key: group.key }, true);
  const [filter, setFilter] = useState<'all' | 'pass' | 'fail'>('all');
  const stats = q.data?.stats;
  const items = q.data?.items ?? [];
  const shown = items.filter((item) => filter === 'all' || item.status === filter);
  return (
    <Modal
      open
      onClose={onClose}
      title={'分组明细 · ' + (group.frame.length ? group.frame.join(' → ') : group.key)}
      width={760}
    >
      <div className="flex max-h-[78vh] flex-col gap-3 overflow-y-auto p-4.5">
        <div className="flex flex-wrap gap-1.5">
          {group.frame.map((f, i) => (
            <span key={i} className="rounded-xs border border-line bg-panel-soft px-2 py-1 text-meta text-ink-soft">
              {f}
            </span>
          ))}
        </div>
        {q.isLoading ? (
          <Skeleton className="h-28 w-full" />
        ) : q.isError ? (
          <ErrorState title="分组明细加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : (
          <>
            <GroupStats grid stats={stats} />
            <div className="flex flex-wrap items-center gap-1.5">
              {(['all', 'pass', 'fail'] as const).map((f) => {
                const count =
                  f === 'all' ? items.length : items.filter((item) => item.status === f).length;
                return (
                  <Button
                    key={f}
                    size="sm"
                    variant={filter === f ? 'primary' : 'secondary'}
                    onClick={() => setFilter(f)}
                  >
                    {(f === 'all' ? '全部' : f === 'pass' ? '达标' : '未达标') + ' ' + count}
                  </Button>
                );
              })}
              <span className="ml-auto text-meta text-ink-mute">按消耗排序</span>
            </div>
            {shown.length === 0 ? (
              <EmptyState title="该筛选下没有素材" description="切换全部 / 达标 / 未达标查看组内素材。" />
            ) : (
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {shown.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onOpenItem(item.id)}
                    className="flex gap-2.5 rounded-lg border border-line-soft bg-panel p-2.5 text-left transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                  >
                    {item.images?.[0] ? (
                      <img
                        src={item.images[0]}
                        alt={'编号 ' + item.n + ' 关键帧'}
                        className="h-16 w-24 shrink-0 rounded object-cover"
                      />
                    ) : (
                      <div className="flex h-16 w-24 shrink-0 items-center justify-center rounded bg-panel-soft text-ink-mute">
                        <BarChart3 size={18} />
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-semibold text-ink">
                        {item.title || '未命名素材'}
                      </div>
                      <div className="mt-0.5 truncate text-meta text-ink-mute">
                        编号 {item.n} · {item.product || '未关联产品'}
                        {item.brand ? ' · ' + item.brand : ''}
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-meta">
                        <span className="text-ink-mute">
                          消耗 <b className="font-mono tabular-nums text-ink">{cash(item.cost)}</b>
                        </span>
                        <span className="text-ink-mute">
                          {basisLabel} ROI{' '}
                          <b className={'font-mono tabular-nums ' + (item.status === 'pass' ? 'text-ok' : 'text-ink')}>
                            {fmt(item.roi, 3)}
                          </b>
                        </span>
                        <span className={item.status === 'pass' ? 'text-ok' : 'text-ink-mute'}>
                          {verdict(item.status)}
                        </span>
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            )}
            <div className="flex justify-end gap-2 border-t border-line-soft pt-3">
              {stats?.bigId && (
                <Button size="sm" onClick={() => onOpenItem(stats.bigId ?? '')}>
                  看原片 · 编号 {stats.bigN}
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={onClose}>
                关闭
              </Button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}

function compareRows(a: TeardownPerformanceGroupOut, b: TeardownPerformanceGroupOut): [string, string, string][] {
  return [
    ['样本 / 有效', (a.count ?? 0) + ' / ' + (a.valid ?? 0), (b.count ?? 0) + ' / ' + (b.valid ?? 0)],
    ['达标 / 有效', (a.hits ?? 0) + ' / ' + (a.valid ?? 0), (b.hits ?? 0) + ' / ' + (b.valid ?? 0)],
    ['达标消耗', money(a.qualified), money(b.qualified)],
    ['单片达标率', pct(a.hits, a.valid), pct(b.hits, b.valid)],
    ['整组 ROI', fmt(a.all, 3), fmt(b.all, 3)],
    ['去头部 ROI', fmt(a.trim, 3), fmt(b.trim, 3)],
    ['点击率', a.ctr == null ? '—' : fmt(a.ctr * 100, 2) + '%', b.ctr == null ? '—' : fmt(b.ctr * 100, 2) + '%'],
    ['最大单片占比', a.ratio == null ? '—' : fmt(a.ratio * 100, 1) + '%', b.ratio == null ? '—' : fmt(b.ratio * 100, 1) + '%'],
    ['单片消耗中位数', money(a.median), money(b.median)],
    ['达标最大片', a.bigTitle || ('编号 ' + (a.bigN ?? '—')), b.bigTitle || ('编号 ' + (b.bigN ?? '—'))],
  ];
}

function GroupStats({ grid, stats }: { grid?: boolean; stats?: TeardownPerformanceStatsOut }) {
  const g = stats ?? {};
  const rows: [string, string][] = [
    ['样本 / 有效', (g.count ?? 0) + ' / ' + (g.valid ?? 0)],
    ['达标 / 有效', (g.hits ?? 0) + ' / ' + (g.valid ?? 0)],
    ['达标素材消耗', money(g.qualified)],
    ['单片达标率', pct(g.hits, g.valid)],
    ['整组 ROI', fmt(g.all, 3)],
    ['达标组 ROI', fmt(g.weighted, 3)],
    ['去头部 ROI', fmt(g.trim, 3)],
    ['最大单片占比', g.ratio == null ? '—' : fmt(g.ratio * 100, 1) + '%'],
    ['单片消耗中位数', money(g.median)],
    ['整组点击率', g.ctr == null ? '—' : fmt(g.ctr * 100, 2) + '%'],
    ['达标最大片', g.bigTitle || ('编号 ' + (g.bigN ?? '—'))],
  ];
  return (
    <div className={grid ? 'grid grid-cols-2 gap-x-4 gap-y-2' : 'flex flex-col gap-1'}>
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-2 text-xs">
          <span className="shrink-0 whitespace-nowrap text-ink-mute">{label}</span>
          <b className="min-w-0 text-right font-mono tabular-nums text-ink">{value}</b>
        </div>
      ))}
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
  const validPoints = points.filter((p) => typeof p.threshold === 'number' && typeof p.qualified === 'number') as { threshold: number; qualified: number }[];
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
  const areaPath = path + ' L' + X(maxX).toFixed(1) + ' ' + (H - B) + ' L' + X(minX).toFixed(1) + ' ' + (H - B) + ' Z';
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
        <text key={i} x={X(t)} y={H - 8} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} className="fill-ink-mute text-meta">
          {fmt(t, 1)}
        </text>
      ))}
      <line x1={markerX} y1={T} x2={markerX} y2={H - B} stroke="rgb(var(--c-primary))" strokeWidth={1.4} strokeDasharray="4 3" />
      <circle cx={markerX} cy={markerY} r={5} fill="rgb(var(--c-primary))" stroke="rgb(var(--c-panel))" strokeWidth={2} />
      <text x={Math.min(W - 64, Math.max(L + 8, markerX + 8))} y={Math.max(T + 12, markerY - 8)} className="fill-ink text-meta">
        {fmt(nearest.threshold, 2)} · {money(nearest.qualified)}
      </text>
    </svg>
  );
}

function ItemModal({
  item,
  basisLabel,
  canManage,
  onClose,
  onReview,
  onGoDetail,
}: {
  item: TeardownPerformanceItemOut;
  basisLabel: string;
  canManage: boolean;
  onClose: () => void;
  onReview: (target: ReviewTarget) => void;
  onGoDetail: () => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [currentSec, setCurrentSec] = useState(0);
  const seekShot = (shot: TeardownPerformanceShotOut) => {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = shot.startSec ?? 0;
    void video.play().catch(() => undefined);
  };
  return (
    <Modal open onClose={onClose} title={'原片复盘 · 编号 ' + item.n} width={980}>
      <div className="flex max-h-[78vh] flex-col gap-4 overflow-y-auto p-4.5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-lead font-semibold text-ink">{item.title || '未命名素材'}</h3>
            <p className="mt-0.5 text-meta text-ink-mute">
              素材 ID {item.vid || '—'} · {sec(item.dur)} · {(item.shots ?? []).length} 镜头 · {item.source || '待匹配'}
              {item.period ? ' · ' + item.period : ''}
              {item.duplicate ? ' · 重复文件待复核' : ''}
            </p>
            <div className="mt-1.5 flex flex-wrap gap-1">
              {(item.frame ?? []).map((f, i) => (
                <span key={i} className="rounded-xs border border-line bg-panel-soft px-1.5 py-0.5 text-meta text-ink-soft">
                  {f}
                </span>
              ))}
            </div>
          </div>
          <Button size="sm" variant="ghost" onClick={onGoDetail}>
            打开拆解详情 ›
          </Button>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <ModalStat label="整体消耗" value={cash(item.cost)} />
          <ModalStat label={basisLabel + ' ROI · ' + verdict(item.status)} value={fmt(item.roi, 4)} tone={item.status === 'pass' ? 'good' : undefined} />
          <ModalStat label="点击率" value={pct(item.clicks, item.shows, 2)} />
          <ModalStat label="成交金额" value={cash(item.pay)} />
          <ModalStat label="净成交金额" value={cash(item.net)} />
          <ModalStat label="成交订单" value={fmt(item.orders, 0)} />
          <ModalStat label="展现" value={fmt(item.shows, 0)} />
          <ModalStat label="点击" value={fmt(item.clicks, 0)} />
        </div>
        {item.playbackUrl ? (
          <video
            ref={videoRef}
            controls
            muted
            playsInline
            preload="metadata"
            poster={item.images?.[0] || undefined}
            src={item.playbackUrl}
            onTimeUpdate={(e) => setCurrentSec(e.currentTarget.currentTime)}
            className="max-h-[46vh] w-full rounded-lg bg-black object-contain"
          />
        ) : (
          <Notice tone="warning">原片地址未就绪；分镜与元素仍可查看。</Notice>
        )}
        <div className="flex flex-col gap-2">
          <div className="flex items-baseline justify-between gap-2">
            <h4 className="text-xs font-semibold text-ink">逐镜头元素与复核</h4>
            <span className="text-meta text-ink-mute">
              {canManage ? '复核只改看板元素，不改报告正文' : '只读成员可查看复核历史'}
            </span>
          </div>
          {(item.shots ?? []).map((shot: TeardownPerformanceShotOut) => {
            const active =
              Boolean(item.playbackUrl) &&
              currentSec >= (shot.startSec ?? 0) &&
              currentSec < (shot.endSec ?? Number.POSITIVE_INFINITY);
            return (
            <article
              key={shot.index}
              className={
                'rounded-lg border p-3 transition-colors ' +
                (active ? 'border-primary bg-primary/5' : 'border-line-soft bg-panel-soft/30')
              }
            >
              <div className="flex flex-wrap items-start gap-3">
                <button
                  type="button"
                  disabled={!item.playbackUrl}
                  onClick={() => seekShot(shot)}
                  className="flex min-w-0 flex-1 items-start gap-3 text-left disabled:cursor-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  {shot.keyframeUrl ? (
                    <img src={shot.keyframeUrl} alt={'镜头 ' + shot.index + ' 关键帧'} className="h-16 w-28 shrink-0 rounded object-cover" />
                  ) : (
                    <div className="flex h-16 w-28 shrink-0 items-center justify-center rounded bg-panel-soft text-ink-mute">
                      <BarChart3 size={16} />
                    </div>
                  )}
                  <span className="min-w-0 flex-1">
                    <span className="block text-meta text-ink-soft">
                      <span className="font-mono text-gold-deep">镜头 {shot.index}</span> · {sec(shot.startSec)}–{sec(shot.endSec)}
                      {shot.segment ? ' · ' + shot.segment : ''}
                      {(shot.functionTags ?? []).length ? ' · ' + (shot.functionTags ?? []).join(' / ') : ''}
                      {shot.reviewed ? ' · 已复核' : ''}
                    </span>
                    <span className="mt-1 block text-meta leading-relaxed text-ink-mute">{valueText(shot.values)}</span>
                    {shot.sellingPoint && <span className="mt-0.5 block text-meta text-ink-soft">卖点举证：{shot.sellingPoint}</span>}
                    {shot.line && <span className="mt-0.5 block text-meta text-ink-soft">口播：{shot.line}</span>}
                  </span>
                </button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    onReview({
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
                    })
                  }
                >
                  {shot.reviewed ? '再复核' : canManage ? '复核' : '复核历史'}
                </Button>
              </div>
            </article>
            );
          })}
        </div>
        {!canManage && <Notice tone="info">当前账号只读；复核需要管理权限。</Notice>}
      </div>
    </Modal>
  );
}

function ModalStat({ label, value, tone }: { label: string; value: string; tone?: 'good' }) {
  return (
    <div className="rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
      <span className="block text-meta text-ink-mute">{label}</span>
      <b className={'mt-0.5 block font-mono text-xs tabular-nums ' + (tone === 'good' ? 'text-ok' : 'text-ink')}>{value}</b>
    </div>
  );
}
