import { useState } from 'react';
import type { MouseEvent as ReactMouseEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, ChevronRight, Film, Pencil, RefreshCw } from 'lucide-react';
import {
  Button,
  EmptyState,
  ErrorState,
  PageHeader,
  Panel,
  Skeleton,
} from '@/shared/ui';
import { HoverPreview } from '@/shared/ui/HoverPreview';
import { useHoverPreviewArmed } from '@/shared/ui/useHoverPreview';
import { cn } from '@/shared/lib/cn';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useRetryScript,
  useScriptTasks,
} from '@app/entities/teardown/api/teardown.queries';
import {
  buildStudioPrompt,
  formatDateTime,
  formatRange,
} from '@app/entities/teardown/model/format';
import {
  scriptSelectionNotice,
  scriptTaskShotRangeLabel,
} from '@app/entities/teardown/model/scriptTask';
import type { ScriptStatus, ScriptTask, ScriptTaskShot } from '@app/entities/teardown/model/types';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { PackagedTemplateLink } from '@app/features/teardown/ui/PackagedTemplateLink';
import { ScriptTaskEditModal } from '@app/features/teardown/ui/ScriptTaskEditModal';

const STATUS_META: Record<ScriptStatus, { label: string; cls: string }> = {
  queued: { label: '排队中', cls: 'border-line-soft bg-panel-soft text-ink-mute' },
  running: { label: '生成中', cls: 'border-primary-line bg-primary-soft text-primary-deep' },
  succeeded: { label: '已完成', cls: 'border-ok bg-ok-soft text-ok-deep' },
  failed: { label: '失败', cls: 'border-danger bg-danger-soft text-danger-deep' },
};

function taskPrompt(task: ScriptTask): string {
  return task.script.videoPrompt?.trim() || buildStudioPrompt(task.script, '竖屏 9:16');
}

const shotRangeLabel = scriptTaskShotRangeLabel;

function TaskCard({
  task,
  canAnalyze,
  canManage,
  retrying,
  onEdit,
  onRetry,
  onOpenReport,
}: {
  task: ScriptTask;
  canAnalyze: boolean;
  canManage: boolean;
  retrying: boolean;
  onEdit: () => void;
  onRetry: () => void;
  onOpenReport: () => void;
}) {
  const status = STATUS_META[task.status] ?? STATUS_META.succeeded;
  const staleNotice = scriptSelectionNotice(task);
  const shotCount =
    task.shots.length || (task.selectionStale ? 0 : (task.brief.shotIndices?.length ?? 0));
  const totalSec = task.shots.reduce((sum, shot) => sum + shot.durationSec, 0);
  const [promptOpen, setPromptOpen] = useState(false);
  const [shotPreview, setShotPreview] = useState<{
    shot: ScriptTaskShot;
    pointer: { x: number; y: number };
    width: number | null;
    height: number | null;
  } | null>(null);
  const previewArmed = useHoverPreviewArmed(
    shotPreview ? `${task.id}:${shotPreview.shot.index}` : null,
  );

  const startShotPreview =
    (shot: ScriptTaskShot) => (e: ReactMouseEvent<HTMLImageElement>) => {
      if (!shot.keyframeUrl) return;
      setShotPreview({
        shot,
        pointer: { x: e.clientX, y: e.clientY },
        width: e.currentTarget.naturalWidth || null,
        height: e.currentTarget.naturalHeight || null,
      });
    };
  const moveShotPreview =
    (shot: ScriptTaskShot) => (e: ReactMouseEvent<HTMLImageElement>) => {
      setShotPreview((prev) =>
        prev && prev.shot.index === shot.index
          ? { ...prev, pointer: { x: e.clientX, y: e.clientY } }
          : prev,
      );
    };
  const endShotPreview = (shot: ScriptTaskShot) => () => {
    setShotPreview((prev) => (prev?.shot.index === shot.index ? null : prev));
  };

  return (
    <article className="flex items-start gap-4 border-b border-line-soft p-3.5 last:border-b-0">
      {task.shots.length > 0 && (
        <div
          className="flex max-w-44 shrink-0 flex-wrap gap-x-2 gap-y-2.5"
          aria-label={`复刻镜头 ${shotRangeLabel(task)}`}
        >
          {task.shots.map((shot) => (
            <div key={shot.index} className="w-20 shrink-0">
              {shot.keyframeUrl ? (
                <img
                  src={shot.keyframeUrl}
                  alt={`复刻镜头 ${shot.index}`}
                  className="h-20 w-14 cursor-zoom-in rounded-md border border-line-soft object-cover"
                  onMouseEnter={startShotPreview(shot)}
                  onMouseMove={moveShotPreview(shot)}
                  onMouseLeave={endShotPreview(shot)}
                />
              ) : (
                <div className="flex h-20 w-14 items-center justify-center rounded-md border border-line-soft bg-panel-soft text-ink-mute">
                  <Film size={16} />
                </div>
              )}
              <p className="mt-1 font-mono text-micro tabular-nums text-ink-soft">
                镜 {shot.index} · {shot.durationSec}s
              </p>
              {shot.transcript && (
                <p className="line-clamp-1 text-micro text-ink-mute" title={shot.transcript}>
                  {shot.transcript}
                </p>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <button
              type="button"
              onClick={onOpenReport}
              className="line-clamp-1 rounded-xs text-left text-xs font-medium text-ink hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
            >
              {task.itemTitle || '参考视频'}
            </button>
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
              <span className={`inline-flex items-center rounded-xs border px-1.5 py-px ${status.cls}`}>
                {status.label}
              </span>
              <span>
                {staleNotice ? (
                  '镜头已重新拆解'
                ) : (
                  <>
                    复刻 {shotRangeLabel(task)} · {shotCount} 个镜头
                    {totalSec > 0 ? ` · 合计 ${Math.round(totalSec * 100) / 100} 秒` : ''}
                  </>
                )}
              </span>
              <span>更新 {formatDateTime(task.updatedAt)}</span>
              <PackagedTemplateLink script={task} />
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {task.status === 'succeeded' && canManage && (
              <Button size="sm" icon={<Pencil size={13} />} onClick={onEdit}>
                编辑
              </Button>
            )}
            {(task.status === 'failed' || task.status === 'succeeded') &&
              canAnalyze &&
              !staleNotice && (
                <Button
                  size="sm"
                  variant={task.status === 'succeeded' ? 'ghost' : undefined}
                  icon={<RefreshCw size={13} />}
                  loading={retrying}
                  onClick={onRetry}
                >
                  重试
                </Button>
              )}
          </div>
        </div>

        {staleNotice && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warn-line bg-warn-soft px-3 py-2 text-meta text-warn-deep">
            <span>{staleNotice}</span>
            <button
              type="button"
              onClick={onOpenReport}
              className="shrink-0 rounded-xs font-medium underline underline-offset-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
            >
              去重新选择镜头
            </button>
          </div>
        )}

        {task.status === 'succeeded' ? (
          <div>
            <button
              type="button"
              aria-expanded={promptOpen}
              onClick={() => setPromptOpen((open) => !open)}
              className="inline-flex items-center gap-1 rounded-xs text-meta text-ink-mute transition-colors hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
            >
              <ChevronRight
                size={13}
                className={cn('transition-transform', promptOpen && 'rotate-90')}
              />
              生成的提示词
            </button>
            {promptOpen && (
              <pre className="mt-1.5 max-h-60 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-line-soft bg-panel-soft/40 p-2.5 font-sans text-meta leading-relaxed text-ink-soft">
                {taskPrompt(task) || '（空）'}
              </pre>
            )}
          </div>
        ) : task.status === 'failed' ? (
          <p className="rounded-lg border border-danger bg-danger-soft px-3 py-2 text-meta text-danger-deep">
            {task.errorMessage || '生成失败，请重试'}
          </p>
        ) : (
          <p className="rounded-lg border border-line-soft bg-panel-soft/40 px-3 py-2 text-meta text-ink-mute">
            正在生成脚本与详细提示词（约 1 分钟），可稍后回到本页查看。
          </p>
        )}
      </div>

      {previewArmed && shotPreview?.shot.keyframeUrl && (
        <HoverPreview
          src={shotPreview.shot.keyframeUrl}
          video={
            task.videoUrl
              ? {
                  src: task.videoUrl,
                  startSec: shotPreview.shot.startSec,
                  endSec: shotPreview.shot.endSec,
                }
              : null
          }
          name={`镜头 ${shotPreview.shot.index} · ${formatRange(shotPreview.shot.startSec, shotPreview.shot.endSec)}`}
          width={shotPreview.width}
          height={shotPreview.height}
          pointer={shotPreview.pointer}
          boxWidth={360}
        />
      )}
    </article>
  );
}

export default function RemakePage() {
  const navigate = useNavigate();
  const canAnalyze = useCan('teardown:analyze');
  const canManage = useCan('teardown:manage');
  const listQ = useScriptTasks();
  const retry = useRetryScript();
  const [editingTask, setEditingTask] = useState<ScriptTask | null>(null);
  const tasks = listQ.data ?? [];

  return (
    <TeardownShell>
      <PageHeader
        title="翻拍片单"
        meta={<span>复刻任务 · 共 {tasks.length} 条</span>}
        actions={
          <Button size="sm" icon={<ArrowLeft size={13} />} onClick={() => navigate('/teardown/library')}>
            返回创意库
          </Button>
        }
      />

      {listQ.isLoading ? (
        <div className="flex flex-col gap-2.5">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-24 w-full" />
          ))}
        </div>
      ) : listQ.isError ? (
        <ErrorState title="复刻任务加载失败" error={listQ.error} onRetry={() => void listQ.refetch()} />
      ) : tasks.length === 0 ? (
        <Panel>
          <EmptyState
            icon={<Film size={26} />}
            title="还没有复刻任务"
            description="在拆解报告的镜头列表勾选连续的镜头（合计不超过 15 秒），点「生成同款脚本」后，任务会出现在这里。"
            action={<Button variant="primary" onClick={() => navigate('/teardown/library')}>去创意库</Button>}
          />
        </Panel>
      ) : (
        <Panel className="overflow-hidden p-0">
          {tasks.map((task) => (
            <TaskCard
              key={task.id}
              task={task}
              canAnalyze={canAnalyze}
              canManage={canManage}
              retrying={retry.isPending && retry.variables === task.id}
              onEdit={() => setEditingTask(task)}
              onRetry={() =>
                retry.mutate(task.id, {
                  onSuccess: () => toast('已重新提交生成', 'success'),
                  onError: (e) => toast(e instanceof Error ? e.message : '重试失败', 'error'),
                })
              }
              onOpenReport={() =>
                navigate(
                  '/teardown/items/' +
                    encodeURIComponent(task.itemId) +
                    '?report=' +
                    encodeURIComponent(task.reportId),
                )
              }
            />
          ))}
        </Panel>
      )}

      {editingTask && (
        <ScriptTaskEditModal
          open
          task={editingTask}
          onClose={() => setEditingTask(null)}
        />
      )}
    </TeardownShell>
  );
}
