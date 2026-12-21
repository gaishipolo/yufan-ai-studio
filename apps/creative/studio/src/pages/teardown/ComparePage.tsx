import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowLeftRight, GitCompareArrows, RefreshCw, Sparkles } from 'lucide-react';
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
import { formatDateTime, formatRange } from '@app/entities/teardown/model/format';
import type { ReportResult, StructureSegment, TeardownReportView } from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';

type StageKey = 'opening' | 'middle' | 'ending' | 'unmarked';

const COMPARE_STATUS_LABEL: Record<'running' | 'succeeded' | 'failed', string> = {
  running: '生成中',
  succeeded: '成功',
  failed: '失败',
};

const STAGES: { key: StageKey; label: string }[] = [
  { key: 'opening', label: '开头' },
  { key: 'middle', label: '中段' },
  { key: 'ending', label: '结尾' },
  { key: 'unmarked', label: '未标阶段' },
];

interface StageDigest {
  segments: StructureSegment[];
  lines: string[];
  tags: string[];
  points: string[];
  chars: number;
}

function digestStage(res: ReportResult, stage: StageKey): StageDigest {
  const segs = res.structureSegments.filter((s) => (stage === 'unmarked' ? !s.stage : s.stage === stage));
  const segIdx = new Set(segs.map((s) => s.index));
  const shots = res.shots.filter((sh) => segIdx.has(sh.segmentIndex));
  const tagIds = new Set<string>();
  const tagNames: string[] = [];
  shots.forEach((sh) =>
    sh.functionTags.forEach((t) => {
      if (!tagIds.has(t.tagId)) {
        tagIds.add(t.tagId);
        tagNames.push(t.name);
      }
    }),
  );
  const points = Array.from(new Set(shots.map((s) => s.provenSellingPoints).filter(Boolean)));
  return {
    segments: segs,
    lines: shots.map((s) => s.transcriptZh || s.transcriptOriginal).filter(Boolean),
    tags: tagNames,
    points,
    chars: shots.reduce((n, s) => n + (s.transcriptZh || s.transcriptOriginal).length, 0),
  };
}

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

function StageCell({ digest, stage }: { digest: StageDigest; stage: StageKey }) {
  return (
    <div className="min-w-0">
      {digest.segments.length === 0 ? (
        <p className="text-meta text-ink-mute">该阶段没有段落</p>
      ) : (
        <div className="flex flex-col gap-1.5">
          {digest.segments.map((seg) => (
            <div key={seg.index} className="flex flex-wrap items-center gap-1.5">
              <span
                className={cn(
                  'inline-flex items-center rounded-xs border px-1.5 py-px text-meta',
                  stage === 'opening'
                    ? 'border-warn-line bg-warn-soft text-warn-deep'
                    : stage === 'ending'
                      ? 'border-ok-line bg-ok-soft text-ok-deep'
                      : stage === 'middle'
                        ? 'border-primary-line bg-primary-soft text-primary-deep'
                        : 'border-line bg-panel-soft text-ink-mute',
                )}
              >
                {seg.label || '未命名'}
              </span>
              <span className="font-mono text-meta tabular-nums text-ink-mute">{formatRange(seg.startSec, seg.endSec)}</span>
            </div>
          ))}
        </div>
      )}
      {digest.lines.length > 0 && (
        <p className="mt-2 line-clamp-3 text-meta leading-relaxed text-ink-soft" title={digest.lines.join(' / ')}>
          {digest.lines.join(' / ')}
        </p>
      )}
      {(digest.tags.length > 0 || digest.points.length > 0) && (
        <div className="mt-2 flex flex-wrap gap-1">
          {digest.tags.map((t) => (
            <Chip key={t}>{t}</Chip>
          ))}
          {digest.points.slice(0, 2).map((p) => (
            <span key={p} className="text-meta text-gold-deep">
              {p}
            </span>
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

  const leftDigest = (stage: StageKey) => (leftReport?.result ? digestStage(leftReport.result, stage) : null);
  const rightDigest = (stage: StageKey) => (rightReport?.result ? digestStage(rightReport.result, stage) : null);

  return (
    <TeardownShell>
      <PageHeader
        title="拆片对比"
        meta={<span>选两条视频，按开头、中段、结尾对照</span>}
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
            description="先完成至少两条视频的拆解，再来按开头、中段、结尾对照。"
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

          <Panel>
            <PanelHeader title="按阶段对照" meta="开头 · 中段 · 结尾" />
            <div className="flex flex-col gap-3">
              {STAGES.map((st) => {
                const a = leftDigest(st.key);
                const b = rightDigest(st.key);
                if (!a || !b) return null;
                if (st.key === 'unmarked' && a.segments.length === 0 && b.segments.length === 0) return null;
                return (
                  <div key={st.key} className="rounded-lg border border-line-soft bg-panel-soft/30 p-3">
                    <div className="mb-2 flex items-center gap-2">
                      <span className="text-xs font-medium text-ink">{st.label}</span>
                      <span className="font-mono text-meta text-ink-mute">
                        A 口播 {a.chars} 字 · B 口播 {b.chars} 字
                      </span>
                    </div>
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="min-w-0">
                        <p className="mb-1 text-meta text-ink-mute">A</p>
                        <StageCell digest={a} stage={st.key} />
                      </div>
                      <div className="min-w-0 border-t border-line-soft pt-2 md:border-l md:border-t-0 md:pl-3 md:pt-0">
                        <p className="mb-1 text-meta text-ink-mute">B</p>
                        <StageCell digest={b} stage={st.key} />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Panel>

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
                <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                  {comparison.conclusion.stageDiffs.map((d) => (
                    <div key={d.stage} className="rounded-lg border border-line-soft bg-panel-soft/40 p-3">
                      <p className="text-xs font-medium text-ink">{d.stageLabel}</p>
                      <p className="mt-1 text-meta leading-relaxed text-ink-soft">
                        <span className="text-ink-mute">A：</span>
                        {d.aSummary}
                      </p>
                      <p className="mt-1 text-meta leading-relaxed text-ink-soft">
                        <span className="text-ink-mute">B：</span>
                        {d.bSummary}
                      </p>
                      <p className="mt-1.5 text-meta leading-relaxed text-gold-deep">{d.diff}</p>
                    </div>
                  ))}
                </div>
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
