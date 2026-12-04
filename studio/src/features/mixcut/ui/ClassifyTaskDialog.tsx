import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { llmConfigApi } from '@/entities/llm/api/llm-config.api';
import {
  useCancelMixcutClassifyTask,
  useCreateMixcutClassifyTask,
  useMixcutClassifyTask,
} from '@/entities/mixcut/api/mixcut.queries';
import type {
  MixcutCategoryOut,
  MixcutClassifySuggestionOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { useCan } from '@/shared/access/use-access';
import { cn } from '@/shared/lib/cn';
import { formatRelative } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, ConfirmDialog, Modal, Notice } from '@/shared/ui';
import { classifyProgress } from '../model/classify';
import { classifySuggestionStatusLabel, classifyTaskStatusLabel } from '../model/status';

/**
 * AI 分类：发起确认 → 运行进度，同一个弹窗两种视图。
 *
 * 两条边界：
 * - 分类任务只产出**建议**，不写素材（应用在审核视图里显式确认，Task 4）；
 * - 弹窗是观察者：关闭后任务继续，可从页头「最近分类任务」重新打开。
 *
 * 模型与调用次数必须在确认前摊开：一次任务最多 10 次付费视频调用。
 */

export interface ClassifyTaskDialogProps {
  /** 本次要分类的素材引用 id；重新打开最近任务时为空。 */
  assetIds: string[];
  /** 有 id = 直接看进度；为空 = 先显示发起确认。 */
  taskId: string | null;
  canClassify: boolean;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
  onCreated: (taskId: string) => void;
  /** 最近任务记录已失效（404/403）时清掉入口。 */
  onForget?: () => void;
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : '操作失败';
}

const TASK_CHIP_TONE = {
  queued: 'warn',
  running: 'brand',
  completed: 'ok',
  cancelled: 'default',
  failed: 'danger',
} as const;

const SUGGESTION_CHIP_TONE = {
  pending: 'default',
  running: 'brand',
  succeeded: 'ok',
  failed: 'danger',
  applied: 'ok',
  skipped: 'default',
} as const;

export function ClassifyTaskDialog({
  assetIds,
  taskId,
  canClassify,
  categories,
  tags,
  onClose,
  onCreated,
  onForget,
}: ClassifyTaskDialogProps) {
  if (!taskId) {
    return (
      <ClassifyConfirm assetIds={assetIds} onClose={onClose} onCreated={onCreated} />
    );
  }
  return (
    <ClassifyRun
      taskId={taskId}
      canClassify={canClassify}
      categories={categories}
      tags={tags}
      onClose={onClose}
      onForget={onForget}
    />
  );
}

function ClassifyConfirm({
  assetIds,
  onClose,
  onCreated,
}: {
  assetIds: string[];
  onClose: () => void;
  onCreated: (taskId: string) => void;
}) {
  const create = useCreateMixcutClassifyTask();
  const [error, setError] = useState<string | null>(null);
  // 生产配置（模型）挂在 LLM 配置实体：读取它要 `llm_config:read`。
  const canReadSettings = useCan('llm_config:read');
  const settings = useQuery({
    queryKey: ['llm', 'classification-settings'],
    queryFn: llmConfigApi.classificationSettings,
    enabled: canReadSettings,
    staleTime: 30_000,
  });
  const count = assetIds.length;
  const model = settings.data?.model?.trim();
  // 只有「读到了配置」才能断言模型为空；读取失败时交给后端校验，别把入口锁死。
  const modelKnown = canReadSettings && settings.isSuccess;
  const modelText = model
    ? model
    : modelKnown
      ? '还没保存视频模型'
      : canReadSettings && settings.isLoading
        ? '读取中…'
        : 'LLM 配置页保存的生产配置模型';
  // 能读到配置且模型为空时，后端一定 422：提前挡住，别让人白等一次失败。
  const blocked = modelKnown && !model;

  const submit = () => {
    setError(null);
    create.mutate(
      { assetIds },
      {
        onSuccess: (task) => {
          toast(`已发起分类：共 ${task.totalCount ?? count} 条`);
          onCreated(task.id);
        },
        onError: (cause) => setError(errorText(cause)),
      },
    );
  };

  return (
    <ConfirmDialog
      open
      title="用 AI 分类所选素材？"
      description="模型只从现有类别和标签里给建议，不会自动写入素材。任务在后台逐条串行执行，关闭弹窗后会继续运行。"
      details={[
        { label: '素材', value: `${count} 条` },
        { label: '模型', value: modelText },
        { label: '调用次数', value: `${count} 次（每条 1 次）` },
      ]}
      notice={
        error ? (
          error
        ) : (
          <>
            每条素材都会调用一次付费视频模型。
            {blocked
              ? 'LLM 配置页还没保存视频模型，现在发起会被拒绝。'
              : '结果只生成建议，需要人工审核后才会写入素材。'}
          </>
        )
      }
      noticeTone={error || blocked ? 'danger' : 'warn'}
      confirmLabel="开始分类"
      confirmDisabled={blocked}
      busy={create.isPending}
      onCancel={onClose}
      onConfirm={submit}
    />
  );
}

function ClassifyRun({
  taskId,
  canClassify,
  categories,
  tags,
  onClose,
  onForget,
}: {
  taskId: string;
  canClassify: boolean;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
  onForget?: () => void;
}) {
  const task = useMixcutClassifyTask(taskId);
  const cancel = useCancelMixcutClassifyTask();
  const [confirmCancel, setConfirmCancel] = useState(false);

  const data = task.data;
  const progress = classifyProgress(data);
  const categoryName = new Map(categories.map((category) => [category.id, category.name]));
  const tagName = new Map(tags.map((tag) => [tag.id, tag.name]));
  const unavailable = task.isError && !data;

  const doCancel = () => {
    cancel.mutate(taskId, {
      onSuccess: () => {
        setConfirmCancel(false);
        toast('已取消：未开始的素材不会再发送');
      },
      onError: (cause) => {
        setConfirmCancel(false);
        toast(errorText(cause));
      },
    });
  };

  return (
    <Modal open onClose={onClose} title="AI 分类任务" width={620}>
      <div className="flex flex-col gap-3 p-4.5">
        {unavailable ? (
          <Notice tone="error" title="任务读取失败">
            {errorText(task.error)}
          </Notice>
        ) : !data ? (
          <p className="text-body text-ink-mute">正在读取任务…</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-meta text-ink-mute">
              <Chip tone={TASK_CHIP_TONE[data.status as keyof typeof TASK_CHIP_TONE] ?? 'default'}>
                {classifyTaskStatusLabel(data.status)}
              </Chip>
              <span className="min-w-0 truncate" title={data.model}>
                模型 {data.model || '—'}
              </span>
              <span aria-hidden>·</span>
              <span>提示词 {data.promptVersion || '—'}</span>
              <span aria-hidden>·</span>
              <span>发起于 {formatRelative(data.createdAt)}</span>
            </div>

            <div className="flex flex-col gap-1.5">
              <div
                role="progressbar"
                aria-label="分类进度"
                aria-valuemin={0}
                aria-valuemax={progress.total}
                aria-valuenow={progress.done}
                className="h-1.5 overflow-hidden rounded-full bg-line-soft"
              >
                <div
                  className={cn(
                    'h-full transition-all',
                    data.status === 'failed' ? 'bg-danger' : 'bg-primary',
                  )}
                  style={{ width: `${progress.percent}%` }}
                />
              </div>
              <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                <span className="font-semibold text-ink">
                  已完成 {progress.done} / {progress.total}
                </span>
                <span>成功 {progress.succeeded}</span>
                <span>失败 {progress.failed}</span>
                {progress.skipped > 0 && <span>跳过 {progress.skipped}</span>}
                {progress.currentPosition > 0 && (
                  <span className="text-ink-soft">
                    正在处理第 {progress.currentPosition} 条
                  </span>
                )}
              </p>
            </div>

            {data.status === 'cancelled' && (
              <Notice tone="warning" title="任务已取消">
                未开始的 {progress.skipped} 条不会再发送
                {progress.running > 0
                  ? '；正在请求的那条会跑完，但不会自动写入素材。'
                  : '。已产生的建议仍然保留。'}
              </Notice>
            )}
            {data.status === 'completed' && (
              <Notice tone="success" title="分类完成">
                成功 {progress.succeeded} 条、失败 {progress.failed} 条。结果只是建议，
                审核确认后才会写入素材。
              </Notice>
            )}
            {data.status === 'failed' && (
              <Notice tone="error" title="任务失败">
                {data.error || '执行过程中断，已完成的建议仍然保留。'}
              </Notice>
            )}

            <ul
              aria-label="逐条分类结果"
              className="scroll-thin flex max-h-[42vh] flex-col divide-y divide-line-soft overflow-auto rounded-lg border border-line-soft"
            >
              {(data.suggestions ?? []).map((suggestion, index) => (
                <SuggestionRow
                  key={suggestion.id}
                  suggestion={suggestion}
                  index={index}
                  categoryName={categoryName}
                  tagName={tagName}
                />
              ))}
              {(data.suggestions ?? []).length === 0 && (
                <li className="px-3 py-4 text-center text-meta text-ink-mute">
                  这个任务还没有逐条记录。
                </li>
              )}
            </ul>
          </>
        )}

        <div className="flex flex-wrap items-center gap-2 border-t border-line-soft pt-3">
          {unavailable && onForget && (
            <Button size="sm" variant="ghost" onClick={onForget}>
              清除记录
            </Button>
          )}
          <Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>
            关闭
          </Button>
          {data && progress.active && (
            <Button
              size="sm"
              variant="ghost"
              disabled={!canClassify || cancel.isPending}
              title={canClassify ? undefined : '需要「发起、取消 AI 分类任务并应用分类建议」权限'}
              onClick={() => setConfirmCancel(true)}
            >
              取消任务
            </Button>
          )}
        </div>

        <ConfirmDialog
          open={confirmCancel}
          title="取消这次分类任务？"
          description="取消后未开始的素材不再发送；已经在请求中的那条会跑完，但不会自动写入素材。"
          details={[
            { label: '未开始', value: `${progress.pending} 条将跳过` },
            { label: '在途', value: `${progress.running} 条会跑完` },
          ]}
          confirmTone="danger"
          confirmLabel="取消任务"
          busy={cancel.isPending}
          onCancel={() => setConfirmCancel(false)}
          onConfirm={doCancel}
        />
      </div>
    </Modal>
  );
}

function SuggestionRow({
  suggestion,
  index,
  categoryName,
  tagName,
}: {
  suggestion: MixcutClassifySuggestionOut;
  index: number;
  categoryName: Map<string, string>;
  tagName: Map<string, string>;
}) {
  const names = (suggestion.tagIds ?? [])
    .map((id) => tagName.get(id))
    .filter((name): name is string => !!name);
  const suggestedCategory = suggestion.categoryId
    ? (categoryName.get(suggestion.categoryId) ?? '未知类别')
    : '判不出类别';
  const confidence =
    typeof suggestion.confidence === 'number'
      ? `${Math.round(suggestion.confidence * 100)}%`
      : null;

  return (
    <li className="flex flex-col gap-1 px-3 py-2">
      <div className="flex flex-wrap items-center gap-1.5 text-meta">
        <span className="font-semibold text-ink">第 {index + 1} 条</span>
        <Chip
          tone={
            SUGGESTION_CHIP_TONE[
              suggestion.status as keyof typeof SUGGESTION_CHIP_TONE
            ] ?? 'default'
          }
        >
          {classifySuggestionStatusLabel(suggestion.status)}
        </Chip>
        {suggestion.status === 'succeeded' && (
          <span className="min-w-0 text-ink-soft">
            {suggestedCategory}
            {names.length > 0 ? ` · ${names.join('、')}` : ''}
            {confidence ? ` · ${confidence}` : ''}
          </span>
        )}
        {suggestion.totalTokens != null && (
          <span className="ml-auto shrink-0 text-ink-mute">
            {suggestion.totalTokens} tokens
            {suggestion.elapsedMs != null
              ? ` · ${(suggestion.elapsedMs / 1000).toFixed(1)}s`
              : ''}
          </span>
        )}
      </div>
      {suggestion.status === 'succeeded' && suggestion.reason && (
        <p className="line-clamp-2 text-meta text-ink-mute">{suggestion.reason}</p>
      )}
      {(suggestion.status === 'failed' || suggestion.status === 'skipped') && suggestion.error && (
        <p className="text-meta text-danger">{suggestion.error}</p>
      )}
    </li>
  );
}