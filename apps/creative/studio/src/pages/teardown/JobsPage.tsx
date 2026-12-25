import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, ListChecks } from 'lucide-react';
import {
  Button,
  EmptyState,
  ErrorState,
  PageHeader,
  Panel,
  Select,
  Skeleton,
  Tabs,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { useJobs } from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type { TeardownJob } from '@app/entities/teardown/model/types';
import { BatchTasksPanel } from '@app/features/teardown/ui/BatchTasksPanel';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';

const STATUS_OPTIONS = [
  { value: '', label: '全部状态' },
  { value: 'queued', label: '排队中' },
  { value: 'running', label: '进行中' },
  { value: 'failed', label: '失败' },
];

type TaskTab = 'batches' | 'jobs';

const TASK_TABS: { value: TaskTab; label: string }[] = [
  { value: 'batches', label: '拆解批次' },
  { value: 'jobs', label: '报告任务' },
];

function statusLabel(job: TeardownJob): string {
  if (job.status === 'running') return job.kind === 'download' ? '下载校验中' : '拆解中';
  if (job.status === 'queued') return '排队中';
  if (job.status === 'failed') return '失败';
  return job.status || '未知';
}

function statusDot(job: TeardownJob): string {
  if (job.status === 'running') return 'bg-primary';
  if (job.status === 'queued') return 'bg-warn';
  if (job.status === 'failed') return 'bg-danger';
  return 'bg-ink-mute';
}

function KindBadge({ kind }: { kind: string }) {
  const download = kind === 'download';
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center rounded-xs border px-1.5 py-px text-meta leading-[16px]',
        download
          ? 'border-primary-line bg-primary-soft text-primary-deep'
          : 'border-gold-line bg-warn-soft text-warn-deep',
      )}
    >
      {download ? '下载校验' : '拆解'}
    </span>
  );
}

function CountCard({ label, value, active }: { label: string; value: number; active?: boolean }) {
  return (
    <Panel className={cn('flex items-center justify-between gap-2 p-3', active && 'border-primary-line')}>
      <span className="text-meta text-ink-mute">{label}</span>
      <span className="font-mono text-lg font-semibold tabular-nums text-ink">{value}</span>
    </Panel>
  );
}

/** 「报告任务」页签：保留现有报告 / 下载校验的平铺队列与计数。 */
function ReportJobsPanel() {
  const navigate = useNavigate();
  const [status, setStatus] = useState('');
  const jobsQ = useJobs();
  const allJobs = jobsQ.data?.items ?? [];
  const counts = jobsQ.data?.counts ?? {};
  const jobs = status ? allJobs.filter((j) => j.status === status) : allJobs;
  const analyzeRunning = allJobs.filter((j) => j.kind === 'analyze' && j.status === 'running').length;
  const downloadRunning = allJobs.filter((j) => j.kind === 'download' && j.status === 'running').length;
  const queuedCount = counts.queued ?? allJobs.filter((j) => j.status === 'queued').length;
  const failedCount = counts.failed ?? allJobs.filter((j) => j.status === 'failed').length;

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-meta text-ink-mute">
          拆解报告与柚柚兔原片下载校验的队列快照，进行中自动刷新
        </p>
        <Select
          aria-label="按状态筛选"
          value={status}
          options={STATUS_OPTIONS}
          onChange={(e) => setStatus(e.target.value)}
          className="w-32"
        />
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <CountCard label="排队中" value={queuedCount} />
        <CountCard label="拆解中" value={analyzeRunning} />
        <CountCard label="下载校验中" value={downloadRunning} />
        <CountCard label="失败" value={failedCount} />
      </div>

      <Panel className="overflow-hidden p-0">
        <div className="flex items-center gap-2 border-b border-line bg-panel-soft/60 px-4 py-2.5 text-meta text-ink-mute">
          <Activity size={14} />
          <span>
            当前显示 {jobs.length} 条{status ? '（已按状态筛选）' : ''}
          </span>
        </div>
        {jobsQ.isLoading ? (
          <div className="flex flex-col gap-2.5 p-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-14 w-full" />
            ))}
          </div>
        ) : jobsQ.isError ? (
          <ErrorState title="任务列表加载失败" error={jobsQ.error} onRetry={() => void jobsQ.refetch()} />
        ) : jobs.length === 0 ? (
          <EmptyState
            icon={<ListChecks size={26} />}
            title={status ? '没有该状态的任务' : '当前没有排队或进行中的任务'}
            description="从创意库发起拆解或下载原片后，进度会出现在这里。"
          />
        ) : (
          <ul className="divide-y divide-line-soft">
            {jobs.map((job) => {
              const pct = Math.max(0, Math.min(100, Number(job.progressPct) || 0));
              const isRunning = job.status === 'running';
              return (
                <li key={job.id} className="flex flex-col gap-2 px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <KindBadge kind={job.kind} />
                    <button
                      type="button"
                      className={cn(
                        'min-w-0 flex-1 truncate text-left text-xs font-medium text-ink',
                        job.itemId && 'hover:underline',
                      )}
                      onClick={() => {
                        if (job.itemId) navigate('/teardown/items/' + job.itemId);
                      }}
                    >
                      {job.title || job.videoId || job.id}
                    </button>
                    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-meta text-ink-soft">
                      <span
                        className={cn('h-1.5 w-1.5 rounded-full', statusDot(job), isRunning && 'animate-pulse')}
                      />
                      {statusLabel(job)}
                    </span>
                    {job.itemId && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => navigate('/teardown/items/' + job.itemId)}
                      >
                        查看
                      </Button>
                    )}
                  </div>
                  {isRunning && (
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-pill bg-panel-soft">
                        <div
                          className="h-full rounded-pill bg-primary transition-[width]"
                          style={{
                            width:
                              job.kind === 'download'
                                ? '45%'
                                : Math.max(4, pct) + '%',
                          }}
                        />
                      </div>
                      <span className="shrink-0 font-mono text-meta tabular-nums text-ink-mute">
                        {job.kind === 'download'
                          ? '下载校验中…'
                          : job.shotsTotal > 0
                            ? job.shotsDone + '/' + job.shotsTotal + ' 镜 · ' + pct + '%'
                            : pct + '%'}
                      </span>
                    </div>
                  )}
                  {job.status === 'failed' && job.errorMessage && (
                    <p className="rounded-md border border-danger-line bg-danger-soft px-2.5 py-1.5 text-meta leading-relaxed text-danger">
                      {job.errorMessage}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-mute">
                    <span>更新 {formatDateTime(job.updatedAt)}</span>
                    {job.templateName && <span>规则：{job.templateName}</span>}
                    {job.videoId && <span className="font-mono">视频ID {job.videoId}</span>}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </>
  );
}

export default function JobsPage() {
  const [tab, setTab] = useState<TaskTab>('batches');
  return (
    <TeardownShell>
      <PageHeader
        title="任务进度"
        meta={<span>按拆解批次看整体进度与逐条状态，或查看报告 / 下载校验任务队列</span>}
      />
      <Tabs items={TASK_TABS} value={tab} onChange={setTab} />
      {tab === 'batches' ? <BatchTasksPanel /> : <ReportJobsPanel />}
    </TeardownShell>
  );
}
