import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowLeftRight, GitCompareArrows, Play, RefreshCw, Sparkles } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Notice,
  PageHeader,
  Panel,
  PanelHeader,
  Select,
  Skeleton,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import {
  teardownKeys,
  useCompare,
  useCompareHistory,
  useCreateCompare,
  useCreativeItems,
  useLatestCompare,
  useRefreshCompare,
  useReport,
} from '@app/entities/teardown/api/teardown.queries';
import { useQueryClient } from '@tanstack/react-query';
import { formatDateTime, formatRange, stageBlockClass } from '@app/entities/teardown/model/format';
import type {
  ComparisonBlock,
  ComparisonStats,
  ComparisonStage,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';

const COMPARE_STATUS_LABEL: Record<'running' | 'succeeded' | 'failed', string> = {
  running: '生成中',
  succeeded: '成功',
  failed: '失败',
};

const STAGE_LABELS: Record<ComparisonStage, string> = {
  opening: '开头',
  middle: '中段',
  ending: '结尾',
  unmarked: '未标阶段',
};

function SideCard({ label, report }: { label: string; report: TeardownReportView }) {
  const res = report.result;
  if (!res) return null;
  return (
    <Panel className="min-w-0">
      <div className="mb-2 flex items-center gap-2">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-primary text-xs font-semibold text-white">{label}</span>
        <span className="truncate text-xs text-ink-mute">{report.templateName}</span>
      </div>
      <div className="flex flex-col gap-2">
        {res.videoFields.map((f) => (
          <div key={f.key} className="rounded-lg border border-line-soft bg-panel-soft/40 px-3 py-2">
            <p className="text-meta text-ink-mute">{f.label}</p>
            {f.value === null ? (
              <p className="mt-0.5 text-meta text-ink-mute">未识别</p>
            ) : Array.isArray(f.value) ? (
              <div className="mt-1 flex flex-wrap gap-1">
                {f.value.map((v, i) => (
                  <span key={i} className="inline-flex items-center gap-1 rounded-xs border border-line bg-panel px-1.5 py-px text-meta text-ink-soft">
                    <span className="font-mono text-gold-deep">{i + 1}</span>
                    {v}
                  </span>
                ))}
              </div>
            ) : (
              <p className="mt-0.5 text-meta leading-relaxed text-ink-soft">{f.value}</p>
            )}
          </div>
        ))}
        <div className="flex flex-wrap gap-1 pt-1">
          {res.videoTags.flatMap((g) => g.tags).length === 0 ? (
            <span className="text-meta text-ink-mute">暂无整条标签</span>
          ) : (
            res.videoTags.map((g) =>
              g.tags.map((t) => (
                <Chip key={g.groupId + '-' + t.tagId} tone={g.groupId === 'g-form' ? 'warn' : 'default'}>
                  {t.name}
                </Chip>
              )),
            )
          )}
        </div>
      </div>
    </Panel>
  );
}

function StatsSummary({ stats }: { stats: ComparisonStats }) {
  return (
    <div className="mb-2 rounded-lg border border-line-soft bg-panel-soft/40 px-2.5 py-2">
      <div className="flex flex-wrap gap-x-3 gap-y-0.5 font-mono text-meta tabular-nums text-ink-soft">
        <span>总时长 {stats.totalDurationSec.toFixed(1)}s</span>
        <span>{stats.shotCount} 镜</span>
        <span>{stats.blockCount} 块</span>
        <span>
          覆盖 {stats.coveredSec.toFixed(1)}s（{Math.round(stats.coverageRatio * 100)}%）
        </span>
        <span>平均块长 {stats.avgBlockDurationSec.toFixed(1)}s</span>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 font-mono text-meta tabular-nums text-ink-mute">
        {stats.stageStats.map((st) => (
          <span key={st.stage}>
            {st.label} {st.durationSec.toFixed(1)}s · {Math.round(st.ratio * 100)}% · {st.blockCount} 块
          </span>
        ))}
      </div>
    </div>
  );
}

function BlockColumn({
  label,
  blocks,
  stats,
  itemId,
  reportId,
  onOpen,
}: {
  label: string;
  blocks: ComparisonBlock[];
  stats: ComparisonStats;
  itemId: string;
  reportId: string;
  onOpen: (itemId: string, reportId: string, block: ComparisonBlock) => void;
}) {
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex items-center gap-2">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-primary text-xs font-semibold text-white">{label}</span>
      </div>
      <StatsSummary stats={stats} />
      {blocks.length === 0 ? (
        <p className="rounded-lg border border-line-soft bg-panel-soft/30 px-3 py-2 text-meta text-ink-mute">
          该侧没有可对照的镜头块
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {blocks.map((block) => (
            <article key={block.id} className="rounded-lg border border-line-soft bg-panel-soft/30 p-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-meta tabular-nums text-ink-mute">{block.id}</span>
                <span
                  className={cn(
                    'inline-flex items-center rounded-xs border px-1.5 py-px text-meta',
                    stageBlockClass(block.stage === 'unmarked' ? null : block.stage),
                  )}
                >
                  {STAGE_LABELS[block.stage]}
                </span>
                <span className="text-xs font-medium text-ink">{block.label || '未命名'}</span>
                <button
                  type="button"
                  onClick={() => onOpen(itemId, reportId, block)}
                  aria-label={`${label} ${block.id} 回看原片 ${block.startSec.toFixed(1)} 秒`}
                  className="ml-auto inline-flex items-center gap-1 rounded-xs border border-line-soft bg-panel px-1.5 py-0.5 font-mono text-meta tabular-nums text-primary-deep transition hover:border-primary-line hover:bg-primary-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  <Play size={11} />
                  {formatRange(block.startSec, block.endSec)}
                </button>
              </div>
              {block.functionTags.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {block.functionTags.map((t) => (
                    <Chip key={t}>{t}</Chip>
                  ))}
                </div>
              )}
              <p className="mt-1 font-mono text-meta tabular-nums text-ink-mute">
                时长 {block.durationSec.toFixed(1)}s
                {Math.abs(block.coveredSec - block.durationSec) > 0.05
                  ? ` · 有效覆盖 ${block.coveredSec.toFixed(1)}s`
                  : ''}
              </p>
              <ol className="mt-2 flex flex-col gap-1.5">
                {block.shots.map((shot) => (
                  <li key={shot.index} className="border-l-2 border-line-soft pl-2">
                    <p className="flex flex-wrap items-center gap-1.5 font-mono text-meta tabular-nums text-ink-mute">
                      <span>#{shot.index}</span>
                      <span>{formatRange(shot.startSec, shot.endSec)}</span>
                    </p>
                    {shot.transcript && (
                      <p className="mt-0.5 text-meta leading-relaxed text-ink-soft">{shot.transcript}</p>
                    )}
                    {shot.provenSellingPoints && (
                      <p className="mt-0.5 text-meta leading-relaxed text-gold-deep">
                        卖点：{shot.provenSellingPoints}
                      </p>
                    )}
                    {shot.onScreenText.length > 0 && (
                      <p className="mt-0.5 text-meta leading-relaxed text-ink-mute">
                        画面文字：{shot.onScreenText.join(' / ')}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ComparePage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const canAnalyze = useCan('teardown:analyze');
  const [params, setParams] = useSearchParams();
  const itemsQ = useCreativeItems();
  const [left, setLeft] = useState(params.get('left') ?? '');
  const [right, setRight] = useState(params.get('right') ?? '');
  const [createdId, setCreatedId] = useState<string | null>(null);
  const [historyId, setHistoryId] = useState<string | null>(null);
  const requestedRef = useRef('');

  const completed = useMemo(() => (itemsQ.data ?? []).filter((i) => i.status === 'completed' && i.latestReportId), [itemsQ.data]);
  const options = useMemo(
    () => [
      { value: '', label: '选择视频' },
      ...completed.map((i) => ({ value: i.latestReportId as string, label: i.title })),
    ],
    [completed],
  );

  const leftReportQ = useReport(left || undefined);
  const rightReportQ = useReport(right || undefined);
  const leftReport = leftReportQ.data;
  const rightReport = rightReportQ.data;
  const bothReady = Boolean(left && right && left !== right && leftReport?.status === 'succeeded' && rightReport?.status === 'succeeded');

  const latestQ = useLatestCompare(left, right);
  const historyQ = useCompareHistory();
  const history = historyQ.data ?? [];
  const create = useCreateCompare();
  const activeId = historyId ?? createdId ?? latestQ.data?.id ?? null;
  const compareQ = useCompare(activeId ?? undefined);
  const refresh = useRefreshCompare();
  const comparison =
    compareQ.data ?? (activeId && latestQ.data?.id === activeId ? latestQ.data : null);

  const setPair = (l: string, r: string) => {
    setLeft(l);
    setRight(r);
    setCreatedId(null);
    requestedRef.current = '';
    const next = new URLSearchParams(params);
    if (l) next.set('left', l);
    else next.delete('left');
    if (r) next.set('right', r);
    else next.delete('right');
    setParams(next, { replace: true });
  };

  const syncUrl = (l: string, r: string) => {
    setHistoryId(null);
    setPair(l, r);
  };

  const chooseHistory = (id: string) => {
    if (!id) {
      setHistoryId(null);
      return;
    }
    const item = history.find((h) => h.id === id);
    if (!item) return;
    setHistoryId(item.id);
    if (item.leftReportId !== left || item.rightReportId !== right) {
      setPair(item.leftReportId, item.rightReportId);
    }
  };

  useEffect(() => {
    if (!canAnalyze) return;
    if (!bothReady) return;
    if (!latestQ.isSuccess) return;
    if (latestQ.data) return;
    const key = left + '|' + right;
    if (requestedRef.current === key) return;
    requestedRef.current = key;
    create.mutate(
      { leftReportId: left, rightReportId: right },
      {
        onSuccess: (res) => {
          setHistoryId(null);
          setCreatedId(res.id);
          void qc.invalidateQueries({ queryKey: teardownKeys.compareLatest(left, right) });
        },
        onError: () => {
          requestedRef.current = '';
        },
      },
    );
  }, [canAnalyze, bothReady, latestQ.isSuccess, latestQ.data, left, right, create, qc]);

  const swap = () => {
    if (!left && !right) return;
    syncUrl(right, left);
  };

  const doRefresh = () => {
    if (!canAnalyze) return;
    const id = comparison?.id ?? activeId;
    if (!id) return;
    refresh.mutate(id, {
      onSuccess: (res) => {
        setHistoryId(null);
        setCreatedId(res.id);
        void qc.invalidateQueries({ queryKey: teardownKeys.compareLatest(left, right) });
        toast('已重新生成对照结论', 'success');
      },
      onError: (e) => toast(e instanceof Error ? e.message : '刷新对照失败', 'error'),
    });
  };

  const openAt = (itemId: string, reportId: string, block: ComparisonBlock) => {
    const query = new URLSearchParams({ report: reportId, t: String(block.startSec) });
    navigate(`/teardown/items/${itemId}?${query.toString()}`);
  };

  const conclusion = comparison?.conclusion ?? null;
  const blockLabel = (blocks: ComparisonBlock[], id: string | null) => {
    if (!id) return '';
    const found = blocks.find((b) => b.id === id);
    return found ? found.id + ' ' + (found.label || '未命名') : id;
  };

  return (
    <TeardownShell>
      <PageHeader
        title="拆片对比"
        meta={<span>选两条视频，按段落块并排对照</span>}
        actions={
          <>
            <Button size="sm" variant="ghost" icon={<ArrowLeft size={13} />} onClick={() => navigate('/teardown/library')}>
              返回
            </Button>
            <Button size="sm" icon={<ArrowLeftRight size={13} />} disabled={!left && !right} onClick={swap}>
              交换左右
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon={<RefreshCw size={13} />}
              loading={refresh.isPending || create.isPending}
              disabled={!bothReady || !comparison || !canAnalyze}
              title={!canAnalyze ? '需要拆解权限' : undefined}
              onClick={doRefresh}
            >
              刷新对照
            </Button>
          </>
        }
      />

      <Panel className="p-3">
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="min-w-0 flex-1 rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
            <div className="flex items-center gap-2">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-primary text-xs font-semibold text-white">A</span>
              <span className="text-xs font-medium text-ink">第一条视频</span>
            </div>
            <Select
              aria-label="选择第一条视频"
              block
              className="mt-2 bg-panel"
              value={left}
              options={options}
              onChange={(e) => syncUrl(e.target.value, right === e.target.value ? '' : right)}
            />
            {leftReport && (
              <div className="mt-2 flex items-center gap-2">
                <span className="truncate text-meta text-ink-mute">{leftReport.templateName} · {formatDateTime(leftReport.createdAt)}</span>
              </div>
            )}
          </div>
          <div className="min-w-0 flex-1 rounded-lg border border-line-soft bg-panel-soft/40 p-2.5">
            <div className="flex items-center gap-2">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-primary text-xs font-semibold text-white">B</span>
              <span className="text-xs font-medium text-ink">第二条视频</span>
            </div>
            <Select
              aria-label="选择第二条视频"
              block
              className="mt-2 bg-panel"
              value={right}
              options={options}
              onChange={(e) => syncUrl(left === e.target.value ? '' : left, e.target.value)}
            />
            {rightReport && (
              <div className="mt-2 flex items-center gap-2">
                <span className="truncate text-meta text-ink-mute">{rightReport.templateName} · {formatDateTime(rightReport.createdAt)}</span>
              </div>
            )}
          </div>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-line-soft pt-2.5">
          <span className="shrink-0 text-meta text-ink-mute">历史对比</span>
          <div className="min-w-0 flex-1">
            <Select
              aria-label="历史对比记录"
              block
              value={historyId ?? ''}
              disabled={history.length === 0}
              onChange={(e) => chooseHistory(e.target.value)}
              options={[
                { value: '', label: history.length > 0 ? '最新一次' : '暂无历史对比' },
                ...history.map((h) => ({
                  value: h.id,
                  label:
                    (h.leftTitle || h.leftReportId) +
                    ' ↔ ' +
                    (h.rightTitle || h.rightReportId) +
                    ' · ' +
                    formatDateTime(h.createdAt) +
                    ' · ' +
                    COMPARE_STATUS_LABEL[h.status],
                })),
              ]}
            />
          </div>
        </div>
        <p className="mt-2 text-meta text-ink-mute">可选择两条已拆完的视频；也可以在创意库勾选两条后点「拆片对比」。</p>
      </Panel>

      {itemsQ.isLoading ? (
        <Skeleton className="h-56 w-full" />
      ) : itemsQ.isError ? (
        <ErrorState title="可对比视频加载失败" error={itemsQ.error} onRetry={() => void itemsQ.refetch()} />
      ) : completed.length === 0 ? (
        <Panel>
          <EmptyState
            icon={<GitCompareArrows size={26} />}
            title="还没有已完成的拆解"
            description="先完成至少两条视频的拆解，再来按段落块对照。"
            action={<Button variant="primary" onClick={() => navigate('/teardown/library')}>去创意库</Button>}
          />
        </Panel>
      ) : !left || !right ? (
        <Panel>
          <EmptyState
            icon={<GitCompareArrows size={26} />}
            title="选择两条已完成拆解的视频"
            description="A / B 各选一条，立即生成左右并排对照与 AI 结论。"
          />
        </Panel>
      ) : left === right ? (
        <Notice tone="warning">同一条视频不能作为两侧对比，请选择另一条。</Notice>
      ) : (leftReportQ.isError || rightReportQ.isError) ? (
        <ErrorState title="拆解报告加载失败" error={leftReportQ.error ?? rightReportQ.error} onRetry={() => { void leftReportQ.refetch(); void rightReportQ.refetch(); }} />
      ) : !bothReady ? (
        <Panel className="flex flex-col gap-2.5 p-4">
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-24 w-full" />
        </Panel>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <SideCard label="A" report={leftReport as TeardownReportView} />
            <SideCard label="B" report={rightReport as TeardownReportView} />
          </div>

          {comparison?.sourceUpdated && (
            <Notice tone="warning">源拆解报告已更新（修订或改过标签），当前对照基于生成时的快照；建议点击右上角「刷新对照」重新生成。</Notice>
          )}

          {conclusion && (
            <Panel>
              <PanelHeader title="按段落块对照" meta="相邻镜头、同结构段落与同功能标签合并；点击时间回看原片" />
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <BlockColumn
                  label="A"
                  blocks={conclusion.blocksA}
                  stats={conclusion.statsA}
                  itemId={(leftReport as TeardownReportView).itemId}
                  reportId={(leftReport as TeardownReportView).id}
                  onOpen={openAt}
                />
                <div className="min-w-0 border-t border-line-soft pt-3 md:border-l md:border-t-0 md:pl-3 md:pt-0">
                  <BlockColumn
                    label="B"
                    blocks={conclusion.blocksB}
                    stats={conclusion.statsB}
                    itemId={(rightReport as TeardownReportView).itemId}
                    reportId={(rightReport as TeardownReportView).id}
                    onOpen={openAt}
                  />
                </div>
              </div>
            </Panel>
          )}

          <Panel>
            <PanelHeader
              title={
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles size={15} className="text-gold-deep" />
                  AI 对照结论
                </span>
              }
              meta={
                comparison
                  ? comparison.finishedAt
                    ? '生成于 ' + formatDateTime(comparison.finishedAt)
                    : '开始于 ' + formatDateTime(comparison.createdAt)
                  : undefined
              }
            />
            {!comparison && !canAnalyze ? (
              <Notice tone="info">当前账号仅可查看已有对比结论，需要拆解权限才能新建或刷新。</Notice>
            ) : !comparison || comparison.status === 'running' ? (
              <div className="flex flex-col gap-2.5">
                <Notice tone="info">AI 正在生成对照结论…</Notice>
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-5/6" />
                <Skeleton className="h-20 w-full" />
              </div>
            ) : comparison.status === 'failed' ? (
              <ErrorState
                title="对照结论生成失败"
                error={new Error('AI 对照生成失败，请点击右上角「刷新对照」重试')}
                onRetry={doRefresh}
              />
            ) : comparison.conclusion ? (
              <div className="flex flex-col gap-3">
                <p className="text-body leading-relaxed text-ink-soft">{comparison.conclusion.summary}</p>
                {comparison.conclusion.differences.length > 0 && (
                  <div className="flex flex-col gap-2">
                    {comparison.conclusion.differences.map((d, i) => (
                      <div key={i} className="rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {d.aBlockId ? (
                            <Chip>A · {blockLabel(comparison.conclusion!.blocksA, d.aBlockId)}</Chip>
                          ) : (
                            <span className="text-meta text-ink-mute">A 无对应块</span>
                          )}
                          <span className="text-meta text-ink-mute">↔</span>
                          {d.bBlockId ? (
                            <Chip>B · {blockLabel(comparison.conclusion!.blocksB, d.bBlockId)}</Chip>
                          ) : (
                            <span className="text-meta text-ink-mute">B 无对应块</span>
                          )}
                        </div>
                        <p className="mt-1.5 text-meta leading-relaxed text-gold-deep">{d.diff}</p>
                      </div>
                    ))}
                  </div>
                )}
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div>
                    <p className="text-xs font-medium text-ink">可借鉴</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4 text-meta leading-relaxed text-ink-soft">
                      {comparison.conclusion.learnings.map((t, i) => (
                        <li key={i}>{t}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <p className="text-xs font-medium text-ink">优化建议</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4 text-meta leading-relaxed text-ink-soft">
                      {comparison.conclusion.suggestions.map((t, i) => (
                        <li key={i}>{t}</li>
                      ))}
                    </ul>
                  </div>
                </div>
                <p className="text-meta text-ink-mute">模型：{comparison.model} · 结论由 AI 生成，仅供参考</p>
              </div>
            ) : null}
          </Panel>
        </>
      )}
    </TeardownShell>
  );
}
