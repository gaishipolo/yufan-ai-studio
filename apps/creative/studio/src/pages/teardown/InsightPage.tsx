import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ChevronLeft,
  ChevronRight,
  Film,
  Layers,
  ListOrdered,
  Send,
  Sparkles,
  Square,
  Tags,
  Trash2,
  Wand2,
} from 'lucide-react';
import {
  Button,
  Chip,
  ConfirmDialog,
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
import { useQueryClient } from '@tanstack/react-query';
import {
  teardownKeys,
  useAgentSavedInsights,
  useAgentThread,
  useAgentThreads,
  useAskAgentThread,
  useCompetitors,
  useCreateAgentThread,
  useCreativeItems,
  useDeleteAgentThread,
  useGenerateInsight,
  useInsightOverview,
  useProducts,
} from '@app/entities/teardown/api/teardown.queries';
import {
  formatClock,
  formatDateTime,
  formatRange,
  stageBlockClass,
} from '@app/entities/teardown/model/format';
import type {
  AgentCiteCard,
  AgentMessage,
  AgentThreadSummary,
  InsightFilter,
  InsightStats,
  InsightSummary,
} from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';

const STAGE_BAR: Record<string, string> = {
  opening: 'bg-warn',
  middle: 'bg-primary',
  ending: 'bg-ok',
  unmarked: 'bg-ink-mute',
};

function stageClass(stage: string | null): string {
  if (stage === 'opening' || stage === 'middle' || stage === 'ending') return stageBlockClass(stage);
  return stageBlockClass(null);
}

function StatCard({ icon, label, value }: { icon: ReactNode; label: string; value: number }) {
  return (
    <Panel className="flex items-center gap-3 p-3.5">
      <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-line-soft bg-panel-soft text-ink-soft">
        {icon}
      </span>
      <div className="min-w-0">
        <p className="text-meta text-ink-mute">{label}</p>
        <p className="font-mono text-xl font-semibold tabular-nums text-ink">{value}</p>
      </div>
    </Panel>
  );
}

function StageBars({ stats }: { stats: InsightStats }) {
  const total = stats.stageCounts.reduce((n, s) => n + s.count, 0);
  return (
    <Panel>
      <PanelHeader title="阶段分布" meta={total + ' 段'} />
      <div className="flex flex-col gap-2.5">
        {stats.stageCounts.map((s) => (
          <div key={s.stage} className="flex items-center gap-2">
            <span className="w-16 shrink-0 text-xs text-ink-soft">{s.label}</span>
            <div className="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-panel-soft">
              <div
                className={cn('h-full rounded-full', STAGE_BAR[s.stage] ?? 'bg-ink-mute')}
                style={{ width: (total > 0 ? Math.round((s.count / total) * 100) : 0) + '%' }}
              />
            </div>
            <span className="w-9 shrink-0 text-right font-mono text-meta tabular-nums text-ink-soft">
              {s.count}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  );
}

function SegmentsPanel({ stats }: { stats: InsightStats }) {
  return (
    <Panel>
      <PanelHeader title="常用结构段落" meta={stats.segments.length + ' 种'} />
      {stats.segments.length === 0 ? (
        <p className="text-meta text-ink-mute">暂无结构段落</p>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {stats.segments.slice(0, 14).map((s) => (
            <span
              key={(s.tagId ?? s.label) + ':' + (s.stage ?? '')}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-xs border px-2 py-1 text-meta',
                stageClass(s.stage),
              )}
            >
              <span>{s.label}</span>
              <span className="font-mono tabular-nums opacity-80">{s.count}</span>
            </span>
          ))}
        </div>
      )}
    </Panel>
  );
}

function VideoTagsPanel({ stats }: { stats: InsightStats }) {
  return (
    <Panel>
      <PanelHeader title="整条标签频次" meta={stats.videoTags.length + ' 组'} />
      {stats.videoTags.length === 0 ? (
        <p className="text-meta text-ink-mute">暂无整条标签</p>
      ) : (
        <div className="flex flex-col gap-3">
          {stats.videoTags.map((g) => (
            <div key={g.groupId}>
              <p className="mb-1 text-meta text-ink-mute">{g.groupName}</p>
              <div className="flex flex-wrap gap-1.5">
                {g.tags.map((t) => (
                  <Chip key={t.tagId}>{t.name + ' ×' + t.count}</Chip>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function FunctionTagsPanel({ stats }: { stats: InsightStats }) {
  return (
    <Panel>
      <PanelHeader title="逐镜头功能标签" meta={stats.totalShots + ' 镜'} />
      {stats.functionTags.length === 0 ? (
        <p className="text-meta text-ink-mute">暂无功能标签</p>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {stats.functionTags.slice(0, 16).map((t) => (
            <Chip key={t.tagId}>{t.name + ' ×' + t.count}</Chip>
          ))}
        </div>
      )}
    </Panel>
  );
}

function StructuresPanel({ stats }: { stats: InsightStats }) {
  return (
    <Panel className="lg:col-span-2">
      <PanelHeader title="常用结构公式" meta={stats.structures.length + ' 种'} />
      {stats.structures.length === 0 ? (
        <p className="text-meta text-ink-mute">暂无结构公式</p>
      ) : (
        <div className="flex flex-col gap-2">
          {stats.structures.slice(0, 8).map((s) => (
            <div key={s.formula} className="rounded-lg border border-line-soft bg-panel-soft/30 px-3 py-2">
              <div className="flex items-start justify-between gap-3">
                <p className="min-w-0 break-words text-xs leading-relaxed text-ink-soft">{s.formula}</p>
                <span className="shrink-0 font-mono text-meta tabular-nums text-gold-deep">
                  {s.count} 条
                </span>
              </div>
              <p className="mt-1 truncate text-meta text-ink-mute" title={s.titles.join(' / ')}>
                {s.titles.join(' / ')}
              </p>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function VideosPanel({ stats }: { stats: InsightStats }) {
  return (
    <Panel className="lg:col-span-2">
      <PanelHeader title="数据来源" meta={stats.videos.length + ' 条最新成功报告'} />
      <div className="flex flex-col divide-y divide-line-soft">
        {stats.videos.map((v) => (
          <div key={v.reportId} className="flex items-center gap-2 py-1.5 first:pt-0 last:pb-0">
            <Film size={13} className="shrink-0 text-ink-mute" />
            <span className="min-w-0 flex-1 truncate text-xs text-ink-soft" title={v.title}>
              {v.title}
            </span>
            <span className="shrink-0 font-mono text-meta tabular-nums text-ink-mute">
              {formatClock(v.durationSec)}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  );
}

function SummaryBody({ summary }: { summary: InsightSummary }) {
  return (
    <div className="flex flex-col gap-4">
      <p className="text-body leading-relaxed text-ink">{summary.summary}</p>
      {summary.patterns.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-semibold text-ink-soft">常见打法</h3>
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {summary.patterns.map((p, i) => (
              <div key={i} className="rounded-lg border border-line-soft bg-panel-soft/30 p-3">
                <p className="text-xs font-medium text-ink">{p.title}</p>
                <p className="mt-1 text-meta leading-relaxed text-ink-soft">{p.detail}</p>
                {p.evidence.length > 0 && (
                  <div className="mt-2 flex flex-wrap items-center gap-1">
                    <span className="text-meta text-ink-mute">出处</span>
                    {p.evidence.map((t) => (
                      <Chip key={t}>{t}</Chip>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
      {summary.learnings.length > 0 && (
        <div>
          <h3 className="mb-1.5 text-xs font-semibold text-ink-soft">可提炼建议</h3>
          <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-xs leading-relaxed text-ink-soft">
            {summary.learnings.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

function CiteCardButton({
  card,
  onOpen,
}: {
  card: AgentCiteCard;
  onOpen: (card: AgentCiteCard) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onOpen(card)}
      className="w-full rounded-lg border border-line-soft bg-panel-soft/40 p-2.5 text-left transition hover:border-primary-line hover:bg-primary-soft/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Film size={12} className="shrink-0 text-ink-mute" />
        <span className="text-xs font-medium text-ink">{card.title || '未命名视频'}</span>
        <span className="font-mono text-meta tabular-nums text-ink-mute">
          {card.fromShot
            ? '#' + card.fromShot + (card.toShot && card.toShot !== card.fromShot ? '–' + card.toShot : '')
            : '整条'}
        </span>
        <span className="ml-auto font-mono text-meta tabular-nums text-primary-deep">
          {formatRange(card.startSec, card.endSec)}
        </span>
      </div>
      {card.reason && <p className="mt-1 text-meta leading-relaxed text-ink-soft">{card.reason}</p>}
      {card.transcript && (
        <p className="mt-1 line-clamp-2 text-meta leading-relaxed text-ink-mute">
          台词：{card.transcript}
        </p>
      )}
      {card.provenSellingPoints && (
        <p className="mt-0.5 line-clamp-1 text-meta text-gold-deep">
          卖点：{card.provenSellingPoints}
        </p>
      )}
      {card.onScreenText && (
        <p className="mt-0.5 line-clamp-1 text-meta text-ink-mute">
          画面文字：{card.onScreenText}
        </p>
      )}
    </button>
  );
}

function AnswerBody({
  text,
  cards,
  onOpen,
}: {
  text: string;
  cards: AgentCiteCard[];
  onOpen: (card: AgentCiteCard) => void;
}) {
  const parts = text.split(/(\[\[[^[\]\n]{0,80}\]\])/g);
  const byMarker = new Map(cards.map((c) => [c.marker, c]));
  return (
    <div className="whitespace-pre-wrap break-words text-xs leading-relaxed text-ink-soft">
      {parts.map((part, i) => {
        const card = byMarker.get(part);
        if (!card) return <span key={i}>{part}</span>;
        const index = cards.indexOf(card) + 1;
        return (
          <button
            key={i}
            type="button"
            onClick={() => onOpen(card)}
            aria-label={'出处 ' + index + '：' + card.title}
            className="mx-0.5 inline-flex items-center rounded-xs border border-primary-line bg-primary-soft px-1 font-mono text-meta tabular-nums text-primary-deep hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
          >
            {index}
          </button>
        );
      })}
    </div>
  );
}

function AgentTurn({
  message,
  onOpen,
}: {
  message: AgentMessage;
  onOpen: (card: AgentCiteCard) => void;
}) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line-soft bg-panel-soft/30 p-3">
      <div className="flex items-start gap-2">
        <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-primary text-meta font-semibold text-white">
          问
        </span>
        <p className="min-w-0 whitespace-pre-wrap break-words text-xs leading-relaxed text-ink">
          {message.question}
        </p>
      </div>
      <div className="flex items-start gap-2">
        <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-line bg-panel text-meta font-semibold text-ink-soft">
          答
        </span>
        <div className="min-w-0 flex-1">
          {message.status === 'running' ? (
            <div className="flex flex-col gap-1.5">
              <p className="text-meta text-ink-mute">正在查当前范围内的拆解…</p>
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-3/4" />
            </div>
          ) : message.status === 'failed' ? (
            <p className="text-meta leading-relaxed text-danger-deep">
              {message.errorMessage || '回答失败，请重新提问'}
            </p>
          ) : (
            <div className="flex flex-col gap-2">
              <AnswerBody text={message.answer} cards={message.cards} onOpen={onOpen} />
              {message.cards.length > 0 && (
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {message.cards.map((card) => (
                    <CiteCardButton key={card.key} card={card} onOpen={onOpen} />
                  ))}
                </div>
              )}
              {message.warnings.length > 0 && (
                <p className="text-meta leading-relaxed text-warn-deep">
                  {message.warnings.join('；')}
                </p>
              )}
              {message.steps.length > 0 && (
                <p className="text-meta text-ink-mute">
                  查了：{message.steps.map((s) => s.label || s.name).join(' → ')}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function InsightPage() {
  const navigate = useNavigate();
  const canAnalyze = useCan('teardown:analyze');
  const [filter, setFilter] = useState<InsightFilter>({});
  const [actionError, setActionError] = useState('');
  const overviewQ = useInsightOverview(filter);
  const generate = useGenerateInsight(filter);
  const productsQ = useProducts();
  const competitorsQ = useCompetitors();
  const qc = useQueryClient();
  const [threadId, setThreadId] = useState<string | null>(null);
  const [question, setQuestion] = useState('');
  const [agentError, setAgentError] = useState('');
  const [stoppedThreadId, setStoppedThreadId] = useState<string | null>(null);
  const [walletOpen, setWalletOpen] = useState(true);
  const [walletTab, setWalletTab] = useState<'thread' | 'all'>('thread');
  const [pendingDeleteThread, setPendingDeleteThread] = useState<AgentThreadSummary | null>(null);
  const lastQuestionRef = useRef('');
  const [params] = useSearchParams();
  const itemsParam = params.get('items') ?? '';
  const [itemsScope, setItemsScope] = useState<string[] | null>(() => {
    const ids = [...new Set(itemsParam.split(',').map((s) => s.trim()).filter(Boolean))];
    return ids.length ? ids : null;
  });
  useEffect(() => {
    const ids = [...new Set(itemsParam.split(',').map((s) => s.trim()).filter(Boolean))];
    setItemsScope(ids.length ? ids : null);
  }, [itemsParam]);
  const itemsQ = useCreativeItems();
  const threadsQ = useAgentThreads();
  const savedInsightsQ = useAgentSavedInsights();
  const pollEnabled = !(
    stoppedThreadId !== null &&
    (stoppedThreadId === threadId || stoppedThreadId === '__pending__')
  );
  const agentThreadQ = useAgentThread(threadId ?? undefined, pollEnabled);
  const createAgentThread = useCreateAgentThread();
  const askAgent = useAskAgentThread();
  const deleteAgentThread = useDeleteAgentThread();
  const agentThread = agentThreadQ.data ?? null;
  const threads = threadsQ.data ?? [];
  const savedInsights = savedInsightsQ.data ?? [];
  const lastAgentMessage = agentThread?.messages[agentThread.messages.length - 1];
  const lastAgentState = lastAgentMessage ? lastAgentMessage.id + ':' + lastAgentMessage.status : '';
  const runningNow = Boolean(agentThread?.messages.some((m) => m.status === 'running'));
  const isStopped = stoppedThreadId !== null && !pollEnabled;
  const agentBusy =
    createAgentThread.isPending || askAgent.isPending || (runningNow && !isStopped);
  const scopeItemIds = itemsScope ?? [];
  const scopeIsItems = scopeItemIds.length > 0;
  const citedCards: AgentCiteCard[] = (() => {
    const seen = new Set<string>();
    const list: AgentCiteCard[] = [];
    for (const m of agentThread?.messages ?? []) {
      for (const card of m.cards ?? []) {
        const key =
          card.reportId + '|' + (card.fromShot ?? '') + '|' + (card.toShot ?? '') + '|' + card.startSec;
        if (seen.has(key)) continue;
        seen.add(key);
        list.push(card);
      }
    }
    return list;
  })();
  const scopeVideos = (itemsQ.data ?? []).filter((item) => {
    if (scopeIsItems) return scopeItemIds.includes(item.id);
    if (filter.productId && item.productId !== filter.productId) return false;
    if (filter.competitorId && item.competitorId !== filter.competitorId) return false;
    if (filter.ownershipKind && item.ownershipKind !== filter.ownershipKind) return false;
    return item.status === 'completed';
  });
  const itemTitles = new Map((itemsQ.data ?? []).map((i) => [i.id, i.title] as const));
  const sameIds = (a: string[], b: string[]) =>
    a.length === b.length && [...a].sort().join(',') === [...b].sort().join(',');
  const threadScopeItems = agentThread?.scopeItemIds ?? [];
  const scopeMatches =
    agentThread !== null &&
    (scopeIsItems
      ? threadScopeItems.length > 0 &&
        sameIds(threadScopeItems, scopeItemIds) &&
        !agentThread.scopeProductId &&
        !agentThread.scopeCompetitorId &&
        !agentThread.scopeOwnershipKind
      : threadScopeItems.length === 0 &&
        agentThread.scopeProductId === (filter.productId ?? '') &&
        agentThread.scopeCompetitorId === (filter.competitorId ?? '') &&
        agentThread.scopeOwnershipKind === (filter.ownershipKind ?? ''));

  useEffect(() => {
    if (!lastAgentState || lastAgentState.endsWith(':running')) return;
    void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentSaved });
    void qc.invalidateQueries({ queryKey: teardownKeys.insightAgentThreads });
  }, [lastAgentState, qc]);

  const openCiteCard = (card: AgentCiteCard) => {
    const query = new URLSearchParams({ report: card.reportId, t: String(card.startSec) });
    navigate(`/teardown/items/${card.itemId}?${query.toString()}`);
  };

  const removeScopeItem = (id: string) => {
    setItemsScope((prev) => {
      const next = (prev ?? []).filter((x) => x !== id);
      return next.length ? next : null;
    });
  };

  const applyThreadScope = (
    scope: Pick<
      AgentThreadSummary,
      'scopeProductId' | 'scopeCompetitorId' | 'scopeOwnershipKind' | 'scopeItemIds'
    >,
  ) => {
    const ids = scope.scopeItemIds ?? [];
    if (ids.length) {
      setFilter({});
      setItemsScope(ids);
      return;
    }
    setItemsScope(null);
    setFilter({
      productId: scope.scopeProductId || undefined,
      competitorId: scope.scopeCompetitorId || undefined,
      ownershipKind: (scope.scopeOwnershipKind || undefined) as InsightFilter['ownershipKind'],
    });
  };

  const stopWaiting = () => {
    setStoppedThreadId(threadId ?? '__pending__');
    if (!question.trim() && lastQuestionRef.current) setQuestion(lastQuestionRef.current);
  };

  const resumeWaiting = () => {
    setStoppedThreadId(null);
    void agentThreadQ.refetch();
  };

  const submitQuestion = () => {
    const text = question.trim();
    if (!text || agentBusy || !canAnalyze) return;
    lastQuestionRef.current = text;
    setStoppedThreadId(null);
    if (scopeIsItems && scopeItemIds.length > 30) {
      setAgentError('AI 洞察一次最多选 30 条素材');
      return;
    }
    setAgentError('');
    const onError = (err: unknown) => {
      const message = err instanceof Error && err.message ? err.message : '提问失败，请稍后重试';
      setAgentError(message);
      toast(message, 'error');
    };
    if (agentThread && scopeMatches) {
      askAgent.mutate(
        { threadId: agentThread.id, question: text },
        {
          onSuccess: () => setQuestion(''),
          onError,
        },
      );
      return;
    }
    createAgentThread.mutate(
      scopeIsItems
        ? { itemIds: scopeItemIds, question: text }
        : {
            productId: filter.productId,
            competitorId: filter.competitorId,
            ownershipKind: filter.ownershipKind,
            question: text,
          },
      {
        onSuccess: (thread) => {
          setThreadId(thread.id);
          setQuestion('');
        },
        onError,
      },
    );
  };

  const scopeFilterParts: string[] = [];
  if (filter.productId) {
    scopeFilterParts.push(
      '产品：' + ((productsQ.data ?? []).find((p) => p.id === filter.productId)?.name ?? filter.productId),
    );
  }
  if (filter.competitorId) {
    scopeFilterParts.push(
      '竞品：' +
        ((competitorsQ.data ?? []).find((c) => c.id === filter.competitorId)?.name ?? filter.competitorId),
    );
  }
  if (filter.ownershipKind) {
    scopeFilterParts.push('归属：' + (filter.ownershipKind === 'self' ? '自制' : '竞品'));
  }
  const scopeFilterLabel = scopeFilterParts.join(' · ');

  const stats = overviewQ.data?.stats;
  const summary = overviewQ.data?.summary ?? null;
  const hasFilter = Boolean(filter.productId || filter.competitorId || filter.ownershipKind);

  const clearFilter = () => setFilter({});

  const productOptions = [
    { value: '', label: '全部产品' },
    ...(productsQ.data ?? []).map((p) => ({ value: p.id, label: p.name })),
  ];
  const competitorOptions = [
    { value: '', label: '全部竞品' },
    ...(competitorsQ.data ?? [])
      .filter((c) => c.status !== 'archived')
      .map((c) => ({ value: c.id, label: c.name })),
  ];
  const ownershipOptions = [
    { value: '', label: '全部归属' },
    { value: 'self', label: '自制' },
    { value: 'competitor', label: '竞品' },
  ];

  const handleGenerate = () => {
    setActionError('');
    generate.mutate(undefined, {
      onSuccess: () => toast('AI 洞察已生成', 'success'),
      onError: (err) => {
        const message =
          err instanceof Error && err.message ? err.message : '生成 AI 洞察失败，请稍后重试';
        setActionError(message);
        toast(message, 'error');
      },
    });
  };

  return (
    <TeardownShell>
      <PageHeader title="AI 洞察" meta={<span>基于最新成功拆解报告</span>} />

      <div className="flex flex-wrap items-center gap-2">
        <Select
          aria-label="按产品筛选"
          value={filter.productId ?? ''}
          onChange={(e) =>
            setFilter((prev) => ({ ...prev, productId: e.target.value || undefined }))
          }
          options={productOptions}
          className="w-40"
        />
        <Select
          aria-label="按竞品筛选"
          value={filter.competitorId ?? ''}
          onChange={(e) =>
            setFilter((prev) => ({ ...prev, competitorId: e.target.value || undefined }))
          }
          options={competitorOptions}
          className="w-40"
        />
        <Select
          aria-label="按归属筛选"
          value={filter.ownershipKind ?? ''}
          onChange={(e) =>
            setFilter((prev) => ({
              ...prev,
              ownershipKind: (e.target.value || undefined) as InsightFilter['ownershipKind'],
            }))
          }
          options={ownershipOptions}
          className="w-32"
        />
        {hasFilter && (
          <Button size="sm" variant="ghost" onClick={clearFilter}>
            清空筛选
          </Button>
        )}
      </div>

      {overviewQ.isLoading ? (
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-16 w-full" />
            ))}
          </div>
          <Skeleton className="h-72 w-full" />
        </div>
      ) : overviewQ.isError || !stats ? (
        <ErrorState
          title="洞察数据加载失败"
          error={overviewQ.error}
          onRetry={() => void overviewQ.refetch()}
        />
      ) : stats.totalVideos === 0 ? (
        <Panel>
          {hasFilter ? (
            <EmptyState
              icon={<Sparkles size={28} />}
              title="该筛选条件下没有已拆解视频"
              description="换一个产品、竞品或归属，或查看全部洞察。"
              action={<Button onClick={clearFilter}>查看全部洞察</Button>}
            />
          ) : (
            <EmptyState
              icon={<Sparkles size={28} />}
              title="还没有可用于洞察的已拆解视频"
              description="先在创意库完成一次拆解，这里会自动汇总结构段落、标签频次与常见打法。"
              action={
                <Button variant="primary" onClick={() => navigate('/teardown/library')}>
                  去创意库
                </Button>
              }
            />
          )}
        </Panel>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard icon={<Film size={16} />} label="已拆解视频" value={stats.totalVideos} />
            <StatCard icon={<Layers size={16} />} label="镜头总数" value={stats.totalShots} />
            <StatCard icon={<ListOrdered size={16} />} label="结构段落" value={stats.totalSegments} />
            <StatCard icon={<Tags size={16} />} label="结构公式" value={stats.structures.length} />
          </div>

          <Panel>
            <PanelHeader
              title={
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles size={15} className="text-gold-deep" />
                  AI 归纳
                </span>
              }
              meta={summary ? summary.model + ' · ' + formatDateTime(summary.createdAt) : undefined}
              actions={
                !summary && canAnalyze ? (
                  <Button
                    variant="primary"
                    size="sm"
                    icon={<Wand2 size={14} />}
                    loading={generate.isPending}
                    onClick={handleGenerate}
                  >
                    {generate.isPending ? '正在归纳…' : '生成 AI 洞察'}
                  </Button>
                ) : undefined
              }
            />
            {actionError && (
              <div className="mb-3">
                <Notice tone="warning">{actionError}</Notice>
              </div>
            )}
            {summary ? (
              <SummaryBody summary={summary} />
            ) : !canAnalyze ? (
              <Notice tone="info">当前账号仅可查看统计与已有结论，需要拆解权限才能生成 AI 洞察。</Notice>
            ) : generate.isPending ? (
              <div className="flex flex-col gap-2.5">
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-5/6" />
                <Skeleton className="h-20 w-full" />
              </div>
            ) : (
              <p className="text-xs leading-relaxed text-ink-mute">
                基于这 {stats.totalVideos} 条已拆解视频归纳常见打法与可提炼建议，结论会标出出处视频。
              </p>
            )}
          </Panel>

          <Panel>
            <PanelHeader
              title={
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles size={15} className="text-gold-deep" />
                  问 AI 洞察助手
                </span>
              }
              actions={
                canAnalyze ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setThreadId(null);
                      setStoppedThreadId(null);
                    }}
                  >
                    新对话
                  </Button>
                ) : undefined
              }
            />
            <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-line-soft bg-panel-soft/40 px-3 py-2">
              <span className="text-meta text-ink-mute">对话范围</span>
              {scopeIsItems ? (
                <>
                  <span className="text-xs text-ink">已选 {scopeItemIds.length} 条素材</span>
                  {scopeItemIds.slice(0, 3).map((id) => (
                    <button
                      key={id}
                      type="button"
                      title="移除这条素材"
                      aria-label={'移除素材 ' + (itemTitles.get(id) || id)}
                      onClick={() => removeScopeItem(id)}
                      className="inline-flex max-w-[180px] items-center gap-1 rounded-pill border border-line bg-panel px-2 py-0.5 text-meta text-ink-soft transition hover:border-primary-line hover:text-ink"
                    >
                      <span className="truncate">{itemTitles.get(id) || id}</span>
                      <span aria-hidden>×</span>
                    </button>
                  ))}
                  {scopeItemIds.length > 3 && (
                    <span className="text-meta text-ink-mute">等共 {scopeItemIds.length} 条</span>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => setItemsScope(null)}>
                    改用筛选范围
                  </Button>
                </>
              ) : (
                <span className="text-xs text-ink">{scopeFilterLabel || '全部已拆解视频'}</span>
              )}
            </div>
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-[220px_minmax(0,1fr)_240px]">
              <aside className="flex min-w-0 flex-col gap-3 lg:border-r lg:border-line-soft lg:pr-3">
                <div>
                  <p className="mb-1.5 text-xs font-semibold text-ink-soft">历史对话</p>
                  {threads.length === 0 ? (
                    <p className="text-meta text-ink-mute">还没有对话</p>
                  ) : (
                    <div className="flex max-h-48 flex-col gap-1 overflow-y-auto">
                      {threads.map((t, index) => (
                        <div key={t.id} className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => {
                              setThreadId(t.id);
                              setAgentError('');
                              setStoppedThreadId(null);
                              applyThreadScope(t);
                            }}
                            className={cn(
                              'flex min-w-0 flex-1 items-center gap-1.5 rounded-md border px-2 py-1.5 text-left text-meta transition',
                              t.id === agentThread?.id
                                ? 'border-primary-line bg-primary-soft/30 text-ink'
                                : 'border-transparent text-ink-soft hover:bg-panel-soft',
                            )}
                          >
                            <span className="min-w-0 flex-1 truncate">{t.title || '新对话'}</span>
                            {t.running && <span className="shrink-0 text-primary-deep">回答中</span>}
                          </button>
                          {canAnalyze && (
                            <button
                              type="button"
                              aria-label={'删除对话 ' + (index + 1)}
                              title={'删除对话：' + (t.title || '新对话')}
                              onClick={() => setPendingDeleteThread(t)}
                              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-ink-mute transition-colors hover:bg-danger-soft hover:text-danger"
                            >
                              <Trash2 size={12} />
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <div>
                  <p className="mb-1.5 text-xs font-semibold text-ink-soft">已存洞察</p>
                  {savedInsights.length === 0 ? (
                    <p className="text-meta text-ink-mute">对话里说「存成洞察」后保存到这里</p>
                  ) : (
                    <div className="flex max-h-48 flex-col gap-1 overflow-y-auto">
                      {savedInsights.map((s) => (
                        <button
                          key={s.id}
                          type="button"
                          onClick={() => {
                            setThreadId(s.threadId);
                            setAgentError('');
                            setStoppedThreadId(null);
                            const summary = threads.find((t) => t.id === s.threadId);
                            if (summary) applyThreadScope(summary);
                          }}
                          className="rounded-md border border-line-soft bg-panel-soft/40 px-2 py-1.5 text-left transition hover:border-primary-line focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                        >
                          <span className="block truncate text-meta text-ink">{s.title}</span>
                          <span className="block font-mono text-meta tabular-nums text-ink-mute">
                            {formatDateTime(s.createdAt)}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </aside>

              <div className="flex min-w-0 flex-col gap-2.5">
                {agentThreadQ.isLoading ? (
                  <Skeleton className="h-28 w-full" />
                ) : agentThread && agentThread.messages.length > 0 ? (
                  <div className="flex flex-col gap-2">
                    {agentThread.messages.map((m) => (
                      <AgentTurn key={m.id} message={m} onOpen={openCiteCard} />
                    ))}
                  </div>
                ) : (
                  <p className="rounded-lg border border-line-soft bg-panel-soft/30 px-3 py-5 text-center text-meta text-ink-mute">
                    输入问题，助手会先查当前范围内的拆解，再回答并给出处。
                  </p>
                )}
                {agentError && <Notice tone="warning">{agentError}</Notice>}
                {!canAnalyze ? (
                  <Notice tone="info">
                    当前账号仅可查看已有对话与已存洞察，需要拆解权限才能提问。
                  </Notice>
                ) : (
                  <div className="flex flex-col gap-2">
                    <textarea
                      aria-label="向 AI 洞察助手提问"
                      value={question}
                      rows={2}
                      maxLength={2000}
                      disabled={agentBusy}
                      placeholder={
                        scopeIsItems
                          ? '针对已选素材提问，例如：这几条的开头有什么共性？'
                          : '按当前筛选范围提问，例如：这批视频开头有什么共性？'
                      }
                      onChange={(e) => setQuestion(e.target.value)}
                      onKeyDown={(e) => {
                        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') submitQuestion();
                      }}
                      className="min-h-[64px] w-full resize-y rounded-lg border border-line bg-panel px-3 py-2 text-xs leading-relaxed text-ink outline-none placeholder:text-ink-mute focus:border-primary-line focus:ring-2 focus:ring-primary/70 disabled:opacity-60"
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        icon={<Send size={13} />}
                        loading={agentBusy}
                        disabled={!question.trim() || agentBusy}
                        onClick={submitQuestion}
                      >
                        {agentBusy ? '正在回答…' : '提问'}
                      </Button>
                      {agentBusy && (
                        <Button
                          size="sm"
                          variant="ghost"
                          icon={<Square size={11} />}
                          onClick={stopWaiting}
                        >
                          停
                        </Button>
                      )}
                      {isStopped && runningNow && (
                        <>
                          <span className="text-meta text-ink-mute">
                            已停止等待，回答可能仍在后台生成
                          </span>
                          <Button size="sm" variant="ghost" onClick={resumeWaiting}>
                            继续等待
                          </Button>
                        </>
                      )}
                      {agentThread && !scopeMatches && (
                        <span className="text-meta text-ink-mute">
                          对话范围已变化，发送会开启新对话
                        </span>
                      )}
                    </div>
                  </div>
                )}
              </div>

              <aside className="min-w-0 rounded-lg border border-line-soft bg-panel-soft/30 p-2.5 lg:border-0 lg:border-l lg:border-line-soft lg:pl-3">
                <div className="flex items-center gap-1.5">
                  <p className="min-w-0 flex-1 text-xs font-semibold text-ink-soft">找到的创意</p>
                  <button
                    type="button"
                    aria-expanded={walletOpen}
                    onClick={() => setWalletOpen((v) => !v)}
                    className="inline-flex items-center gap-0.5 text-meta text-ink-mute hover:text-ink"
                  >
                    {walletOpen ? <ChevronRight size={12} /> : <ChevronLeft size={12} />}
                    {walletOpen ? '收起' : '展开'}
                  </button>
                </div>
                {walletOpen && (
                  <>
                    <div className="mt-2 flex flex-wrap items-center gap-1">
                      <button
                        type="button"
                        aria-pressed={walletTab === 'thread'}
                        onClick={() => setWalletTab('thread')}
                        className={cn(
                          'rounded-pill border px-2 py-0.5 text-meta transition',
                          walletTab === 'thread'
                            ? 'border-primary-line bg-primary-soft text-primary-deep'
                            : 'border-line-soft text-ink-mute hover:text-ink',
                        )}
                      >
                        这次对话 · {citedCards.length}
                      </button>
                      <button
                        type="button"
                        aria-pressed={walletTab === 'all'}
                        onClick={() => setWalletTab('all')}
                        className={cn(
                          'rounded-pill border px-2 py-0.5 text-meta transition',
                          walletTab === 'all'
                            ? 'border-primary-line bg-primary-soft text-primary-deep'
                            : 'border-line-soft text-ink-mute hover:text-ink',
                        )}
                      >
                        全部拆解 · {scopeVideos.length}
                      </button>
                    </div>
                    <div className="mt-2 flex max-h-[360px] flex-col gap-1.5 overflow-y-auto">
                      {walletTab === 'thread' ? (
                        citedCards.length === 0 ? (
                          <p className="py-3 text-center text-meta text-ink-mute">
                            {agentThread && agentThread.messages.length > 0
                              ? '这次对话没有引用创意'
                              : '提问后，引用的创意会收在这里'}
                          </p>
                        ) : (
                          citedCards.map((card) => (
                            <button
                              key={
                                card.reportId + ':' + (card.fromShot ?? '') + ':' + card.startSec
                              }
                              type="button"
                              aria-label={
                                '找到的创意：' +
                                (card.title || '未命名视频') +
                                ' · ' +
                                formatRange(card.startSec, card.endSec)
                              }
                              onClick={() => openCiteCard(card)}
                              className="rounded-md border border-line-soft bg-panel px-2 py-1.5 text-left transition hover:border-primary-line"
                            >
                              <span className="block truncate text-meta font-medium text-ink">
                                {card.title || '未命名视频'}
                              </span>
                              <span className="mt-0.5 flex items-center justify-between gap-1 font-mono text-meta tabular-nums text-ink-mute">
                                <span>
                                  {card.fromShot
                                    ? '镜 ' +
                                      card.fromShot +
                                      (card.toShot && card.toShot !== card.fromShot
                                        ? '–' + card.toShot
                                        : '')
                                    : '整条'}
                                </span>
                                <span>{formatRange(card.startSec, card.endSec)}</span>
                              </span>
                            </button>
                          ))
                        )
                      ) : scopeVideos.length === 0 ? (
                        <p className="py-3 text-center text-meta text-ink-mute">
                          当前范围没有已拆解视频
                        </p>
                      ) : (
                        scopeVideos.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            aria-label={'拆解视频：' + item.title}
                            onClick={() =>
                              navigate(
                                '/teardown/items/' +
                                  encodeURIComponent(item.id) +
                                  (item.latestReportId
                                    ? '?report=' + encodeURIComponent(item.latestReportId)
                                    : ''),
                              )
                            }
                            className="rounded-md border border-line-soft bg-panel px-2 py-1.5 text-left transition hover:border-primary-line"
                          >
                            <span className="block truncate text-meta font-medium text-ink">
                              {item.title}
                            </span>
                            <span className="mt-0.5 block truncate text-meta text-ink-mute">
                              {item.structureFormula || '已拆解'}
                            </span>
                          </button>
                        ))
                      )}
                    </div>
                  </>
                )}
              </aside>
            </div>
          </Panel>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <StageBars stats={stats} />
            <SegmentsPanel stats={stats} />
            <VideoTagsPanel stats={stats} />
            <FunctionTagsPanel stats={stats} />
            <StructuresPanel stats={stats} />
            <VideosPanel stats={stats} />
          </div>
        </>
      )}

      <ConfirmDialog
        open={Boolean(pendingDeleteThread)}
        title="删除这个对话？"
        description="对话消息和从它保存的洞察会一起删除，无法恢复。"
        details={
          pendingDeleteThread
            ? [{ label: '对话', value: pendingDeleteThread.title || '新对话' }]
            : undefined
        }
        confirmLabel="删除"
        confirmTone="danger"
        busy={deleteAgentThread.isPending}
        onCancel={() => setPendingDeleteThread(null)}
        onConfirm={() => {
          if (!pendingDeleteThread) return;
          const target = pendingDeleteThread;
          deleteAgentThread.mutate(target.id, {
            onSuccess: () => {
              toast('对话已删除', 'success');
              setPendingDeleteThread(null);
              if ((threadId ?? agentThread?.id) === target.id) {
                setThreadId(null);
                setStoppedThreadId(null);
              }
            },
            onError: (err) => {
              toast(
                err instanceof Error && err.message ? err.message : '删除失败，请稍后重试',
                'error',
              );
              setPendingDeleteThread(null);
            },
          });
        }}
      />
    </TeardownShell>
  );
}
