import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { Film, Layers, ListOrdered, Sparkles, Tags, Wand2 } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Notice,
  PageHeader,
  Panel,
  PanelHeader,
  Skeleton,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { useGenerateInsight, useInsightOverview } from '@/entities/teardown/api/teardown.queries';
import { formatClock, formatDateTime, stageBlockClass } from '@/entities/teardown/model/format';
import type { InsightStats, InsightSummary } from '@/entities/teardown/model/types';
import { TeardownShell } from '@/features/teardown/ui/TeardownShell';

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

export default function InsightPage() {
  const navigate = useNavigate();
  const canAnalyze = useCan('teardown:analyze');
  const overviewQ = useInsightOverview();
  const generate = useGenerateInsight();
  const [actionError, setActionError] = useState('');

  const stats = overviewQ.data?.stats;
  const summary = overviewQ.data?.summary ?? null;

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
    </TeardownShell>
  );
}
