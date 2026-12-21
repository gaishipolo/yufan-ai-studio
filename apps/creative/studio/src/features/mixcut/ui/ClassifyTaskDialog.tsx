import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useClassificationModel } from '@app/entities/mixcut/api/classification.queries';
import {
  useApplyMixcutClassifyTask,
  useCancelMixcutClassifyTask,
  useCreateMixcutClassifyTask,
  useMixcutAssetDetail,
  useMixcutClassifyTask,
  useRetryMixcutClassifySuggestion,
} from '@app/entities/mixcut/api/mixcut.queries';
import type {
  MixcutCategoryOut,
  MixcutClassifyApplyResultOut,
  MixcutClassifySuggestionOut,
  MixcutClassifyTaskOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { cn } from '@/shared/lib/cn';
import { formatDuration, formatRelative } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  Chip,
  ConfirmDialog,
  Modal,
  Notice,
  ProtectedCoverImage,
  Segmented,
  Select,
} from '@/shared/ui';
import {
  classifyCountEntries,
  classifyProgress,
  classifyReviewReady,
} from '../model/classify';
import {
  buildApplyItems,
  changeReviewCategory,
  countSelectedSkips,
  draftOf,
  isReviewApplicable,
  tagsForCategory,
  type ReviewDraft,
} from '../model/review';
import {
  classifySuggestionStatusLabel,
  classifyTaskStatusLabel,
  TASK_CHIP_TONE,
} from '../model/status';
import { TagChipPicker } from './TagChipPicker';

/**
 * AI 分类：发起确认 → 运行进度 / 审核建议，同一个弹窗三种状态。
 *
 * 两条边界：
 * - 分类任务只产出**建议**，不写素材；应用必须在终态任务的审核视图里显式确认；
 * - 弹窗是观察者：关闭后任务继续，可从页头「分类任务历史」重新打开。
 *
 * 模型与调用次数必须在确认前摊开：一次任务最多 50 条（50 次付费视频调用），
 * 后台按每批 10 条自动分批执行。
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
  /** 从历史列表打开时提供：关闭详情退回历史，而不是直接回页面。 */
  onBack?: () => void;
  /** 替换历史弹窗时跳过入场动画，避免页面明暗闪一下。 */
  instant?: boolean;
  onCreated: (taskId: string) => void;
  /** 最近任务记录已失效（404/403）时清掉入口。 */
  onForget?: () => void;
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : '操作失败';
}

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
  onBack,
  instant,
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
      onBack={onBack}
      instant={instant}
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
  // 只要 `mixcut:asset:classify` 就能读到生产模型 id（轻量只读，不含提示词/参数）。
  const settings = useClassificationModel();
  const count = assetIds.length;
  const model = settings.data?.model?.trim();
  // 只有「读到了模型」才能断言它为空；读取失败时交给后端校验，别把入口锁死。
  const modelKnown = settings.isSuccess;
  const modelText = model
    ? model
    : modelKnown
      ? '还没保存视频模型'
      : settings.isLoading
        ? '读取中…'
        : 'LLM 配置页保存的生产配置模型';
  // 确认模型为空时后端一定 422：提前挡住，别让人白等一次失败。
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
            每条素材都会调用一次付费视频模型；后台按每批 10 条自动分批执行，仍是一条任务。
            {blocked ? (
              <>
                LLM 配置页还没保存视频模型。先去{' '}
                <Link className="underline" to="/llm?tab=classify">
                  LLM 配置 → 素材分类测试
                </Link>{' '}
                选择视频模型并点「覆盖生产配置」。
              </>
            ) : (
              '结果只生成建议，需要人工审核后才会写入素材。'
            )}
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
  onBack,
  instant,
  onForget,
}: {
  taskId: string;
  canClassify: boolean;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
  onBack?: () => void;
  instant?: boolean;
  onForget?: () => void;
}) {
  const task = useMixcutClassifyTask(taskId);
  const cancel = useCancelMixcutClassifyTask();
  const [confirmCancel, setConfirmCancel] = useState(false);
  // 终态后默认进审核；运行中/取消后在途那条落定前强制停在进度。
  const [view, setView] = useState<'review' | 'progress'>('review');

  const data = task.data;
  const progress = classifyProgress(data);
  const reviewReady = classifyReviewReady(data);
  const effectiveView = reviewReady ? view : 'progress';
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
    <Modal
      open
      onClose={onBack ?? onClose}
      title="AI 分类任务"
      width={720}
      instant={instant}
    >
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
              {/* 审计：谁发起的这一批。名字按当前昵称现取，账号已删时退回 id。 */}
              <span>发起人 {data.createdByName || data.createdBy || '—'}</span>
              <span aria-hidden>·</span>
              <span>发起于 {formatRelative(data.createdAt)}</span>
            </div>

            {data.status === 'cancelled' && (
              <Notice tone="warning" title="任务已取消">
                {/* 跳过有两种来源：取消时还没开始、应用时素材已被人工处理。
                    说成「未开始的 N 条」会把后者算进去，所以只报「已跳过」。 */}
                {progress.skipped > 0
                  ? `已跳过 ${progress.skipped} 条（未开始的素材不会再发送）`
                  : '未开始的素材不会再发送'}
                {progress.running > 0
                  ? '；正在请求的那条会跑完，但不会自动写入素材。'
                  : '。已产生的建议仍然保留，可在审核视图里逐条确认。'}
              </Notice>
            )}
            {data.status === 'completed' && (
              <Notice tone="success" title="分类完成">
                {classifyCountEntries(progress)
                  .map((entry) => `${entry.label} ${entry.value} 条`)
                  .join('、')}
                。未应用的建议需要审核确认后才会写入素材。
              </Notice>
            )}
            {data.status === 'failed' && (
              <Notice tone="error" title="任务失败">
                {data.error || '执行过程中断，已完成的建议仍然保留。'}
              </Notice>
            )}

            {reviewReady && (
              <Segmented
                aria-label="分类任务视图"
                options={[
                  { value: 'review', label: '审核建议' },
                  { value: 'progress', label: '进度' },
                ]}
                value={view}
                onChange={setView}
              />
            )}

            <div className={cn('flex flex-col gap-3', effectiveView !== 'progress' && 'hidden')}>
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
                  {classifyCountEntries(progress).map((entry) => (
                    <span key={entry.key}>
                      {entry.label} {entry.value}
                    </span>
                  ))}
                  {progress.currentPosition > 0 && (
                    <span className="text-ink-soft">
                      正在处理第 {progress.currentPosition} 条
                    </span>
                  )}
                </p>
              </div>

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
            </div>

            {reviewReady && (
              <div className={cn(effectiveView !== 'review' && 'hidden')}>
                <ClassifyReview
                  task={data}
                  canClassify={canClassify}
                  categories={categories}
                  tags={tags}
                />
              </div>
            )}
          </>
        )}

        <div className="flex flex-wrap items-center gap-2 border-t border-line-soft pt-3">
          {unavailable && onForget && (
            <Button size="sm" variant="ghost" onClick={onForget}>
              清除记录
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            onClick={onBack ?? onClose}
          >
            {onBack ? '返回历史' : '关闭'}
          </Button>
          {data && effectiveView === 'progress' && progress.active && (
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

const APPLY_PERMISSION = '需要「发起、取消 AI 分类任务并应用分类建议」权限';

/**
 * 审核视图：逐条编辑类别/标签、勾选应用，并保留每次请求的逐条结果。
 *
 * 应用只提交勾选且仍为 `succeeded` 的条目；未选类别是**明确跳过**（素材保持
 * 未分类），校验失败（类别/标签写错）不会把建议定案，改对后可再次应用。
 * 部分成功只更新本次返回条目的结果，其它条目的历史结果不清空。
 */
function ClassifyReview({
  task,
  canClassify,
  categories,
  tags,
}: {
  task: MixcutClassifyTaskOut;
  canClassify: boolean;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
}) {
  const apply = useApplyMixcutClassifyTask();
  const retry = useRetryMixcutClassifySuggestion();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [drafts, setDrafts] = useState<Record<string, ReviewDraft>>({});
  const [results, setResults] = useState<Record<string, MixcutClassifyApplyResultOut>>({});
  const [error, setError] = useState<string | null>(null);
  const [retryingId, setRetryingId] = useState<string | null>(null);

  const suggestions = task.suggestions ?? [];
  const applicable = suggestions.filter((suggestion) =>
    isReviewApplicable(suggestion.status),
  );
  // 勾选集合只存「点过勾选」的 id；应用/重试会让建议状态变化，可应用范围每帧重算，
  // 于是选中数、提交内容和禁用态都直接看派生集合——不会出现「界面已不可应用，
  // 但旧的 selected 还让它看起来可选、点下去却什么都没提交」的一帧错位。
  const applicableIds = new Set(applicable.map((suggestion) => suggestion.id));
  const selectedApplicable = new Set(
    [...selected].filter((id) => applicableIds.has(id)),
  );
  const categoryIds = new Set(categories.map((category) => category.id));

  const allSelected =
    applicable.length > 0 && applicable.every((s) => selectedApplicable.has(s.id));
  const skipCount = countSelectedSkips(suggestions, drafts, selectedApplicable, categoryIds);
  const canRetryTask = task.status === 'completed' || task.status === 'failed';
  const applyDisabled = !canClassify || selectedApplicable.size === 0 || apply.isPending;

  const toggleAll = () => {
    setSelected(
      allSelected ? new Set<string>() : new Set(applicable.map((suggestion) => suggestion.id)),
    );
  };

  const toggleOne = (suggestionId: string) => {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(suggestionId)) next.delete(suggestionId);
      else next.add(suggestionId);
      return next;
    });
  };

  const updateDraft = (suggestion: MixcutClassifySuggestionOut, next: ReviewDraft) => {
    setDrafts((previous) => ({ ...previous, [suggestion.id]: next }));
  };

  const applySelected = () => {
    setError(null);
    const items = buildApplyItems(suggestions, drafts, selectedApplicable, tags);
    if (items.length === 0) return;
    apply.mutate(
      { taskId: task.id, body: { items } },
      {
        onSuccess: (out) => {
          setResults((previous) => {
            const next = { ...previous };
            for (const result of out.results ?? []) next[result.suggestionId] = result;
            return next;
          });
          toast(
            `已应用 ${out.applied ?? 0} 条${
              (out.skipped ?? 0) > 0 ? `，跳过 ${out.skipped} 条` : ''
            }`,
          );
        },
        onError: (cause) => setError(errorText(cause)),
      },
    );
  };

  const retryOne = (suggestionId: string) => {
    setError(null);
    setRetryingId(suggestionId);
    retry.mutate(
      { taskId: task.id, suggestionId },
      {
        onSuccess: () => toast('已重新提交这一条，任务会继续在后台执行'),
        onError: (cause) => setError(errorText(cause)),
        onSettled: () => setRetryingId(null),
      },
    );
  };

  return (
    <div className="flex flex-col gap-2">
      {!canClassify && (
        <Notice tone="warning" title="没有应用权限">
          {APPLY_PERMISSION}。建议可以查看，但应用按钮已禁用。
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}

      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line-soft bg-panel-soft px-3 py-2">
        <label className="flex items-center gap-1.5 text-meta text-ink-soft">
          <input
            type="checkbox"
            aria-label="全选可应用建议"
            checked={allSelected}
            disabled={!canClassify || applicable.length === 0}
            onChange={toggleAll}
            className="h-4 w-4 accent-primary"
          />
          全选可应用（{applicable.length}）
        </label>
        <span className="text-meta text-ink-mute">
          已选 {selectedApplicable.size} 条
          {skipCount > 0
            ? `，其中 ${skipCount} 条将按「跳过」处理（未选类别或原类别已删除）`
            : ''}
        </span>
        <Button
          size="sm"
          variant="primary"
          className="ml-auto"
          disabled={applyDisabled}
          title={canClassify ? undefined : APPLY_PERMISSION}
          loading={apply.isPending}
          onClick={applySelected}
        >
          应用所选
        </Button>
      </div>

      <ul
        aria-label="审核分类建议"
        className="scroll-thin flex max-h-[50vh] flex-col divide-y divide-line-soft overflow-auto rounded-lg border border-line-soft"
      >
        {suggestions.map((suggestion, index) => (
          <ReviewRow
            key={suggestion.id}
            suggestion={suggestion}
            index={index}
            categories={categories}
            tags={tags}
            draft={draftOf(drafts, suggestion)}
            selected={selectedApplicable.has(suggestion.id)}
            canClassify={canClassify}
            canRetryTask={canRetryTask}
            retrying={retryingId === suggestion.id}
            result={results[suggestion.id]}
            onToggle={() => toggleOne(suggestion.id)}
            onDraftChange={(next) => updateDraft(suggestion, next)}
            onRetry={() => retryOne(suggestion.id)}
          />
        ))}
        {suggestions.length === 0 && (
          <li className="px-3 py-4 text-center text-meta text-ink-mute">
            这个任务还没有逐条建议。
          </li>
        )}
      </ul>
    </div>
  );
}

function ReviewRow({
  suggestion,
  index,
  categories,
  tags,
  draft,
  selected,
  canClassify,
  canRetryTask,
  retrying,
  result,
  onToggle,
  onDraftChange,
  onRetry,
}: {
  suggestion: MixcutClassifySuggestionOut;
  index: number;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  draft: ReviewDraft;
  selected: boolean;
  canClassify: boolean;
  canRetryTask: boolean;
  retrying: boolean;
  result?: MixcutClassifyApplyResultOut;
  onToggle: () => void;
  onDraftChange: (next: ReviewDraft) => void;
  onRetry: () => void;
}) {
  // 建议只存引用 id：名称与缩略图按引用 id 现取（同一素材可能在多个任务里出现）。
  const detail = useMixcutAssetDetail(suggestion.assetId);
  const asset = detail.data;
  const name = asset?.name ?? `第 ${index + 1} 条素材`;
  const categoryName = new Map(categories.map((category) => [category.id, category.name]));
  const tagName = new Map(tags.map((tag) => [tag.id, tag.name]));
  const applicable = isReviewApplicable(suggestion.status);
  const categoryTags = tagsForCategory(tags, draft.categoryId);
  const suggestedCategory = suggestion.categoryId
    ? (categoryName.get(suggestion.categoryId) ?? '未知类别')
    : '判不出类别';
  const suggestedTags = (suggestion.tagIds ?? [])
    .map((id) => tagName.get(id))
    .filter((tag): tag is string => !!tag);
  const confidence =
    typeof suggestion.confidence === 'number'
      ? `${Math.round(suggestion.confidence * 100)}%`
      : null;
  const appliedCategory = suggestion.appliedCategoryId
    ? (categoryName.get(suggestion.appliedCategoryId) ?? '未知类别')
    : '';
  const appliedCategoryId = suggestion.appliedCategoryId ?? null;
  const appliedTagIds = suggestion.appliedTagIds ?? [];
  const appliedTags = appliedTagIds
    .map((id) => tagName.get(id))
    .filter((tag): tag is string => !!tag);
  // 建议状态为 applied 且确实带着写入快照，才值得单独说「已写入」。
  const hasWrittenSnapshot = !!appliedCategoryId || appliedTagIds.length > 0;
  // 本次响应描述的就是这份快照时只留一处（「本次已应用」），避免同一行说两遍。
  const resultMatchesWritten =
    result?.status === 'applied' &&
    (result.categoryId ?? null) === appliedCategoryId &&
    (result.tagIds ?? []).length === appliedTagIds.length &&
    (result.tagIds ?? []).every((id) => appliedTagIds.includes(id));
  const showWritten = hasWrittenSnapshot && !resultMatchesWritten;
  // 建议里的类别可能已被删除：保留成一个可选值，别让下拉悄悄跳回「不采纳」。
  const orphanCategory =
    suggestion.categoryId && !categoryName.has(suggestion.categoryId)
      ? [{ value: suggestion.categoryId, label: '原类别已删除' }]
      : [];
  const categoryOptions = [
    { value: '', label: '不采纳（跳过）' },
    ...categories.map((category) => ({ value: category.id, label: category.name })),
    ...orphanCategory,
  ];
  const selectable = applicable && canClassify;

  return (
    <li className="flex gap-2.5 px-3 py-2.5">
      <div className="flex shrink-0 flex-col items-center gap-1.5">
        <input
          type="checkbox"
          aria-label={`应用建议：${name}`}
          checked={selected}
          disabled={!selectable}
          onChange={onToggle}
          className="h-4 w-4 accent-primary"
        />
        <ProtectedCoverImage
          src={asset?.coverUrl ?? undefined}
          seed={suggestion.libraryAssetId || suggestion.assetId}
          className="h-16 w-9 shrink-0 rounded-md"
        />
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-1.5 text-meta">
          <span className="min-w-0 truncate font-semibold text-ink" title={name}>
            {name}
          </span>
          <Chip
            tone={
              SUGGESTION_CHIP_TONE[
                suggestion.status as keyof typeof SUGGESTION_CHIP_TONE
              ] ?? 'default'
            }
          >
            {classifySuggestionStatusLabel(suggestion.status)}
          </Chip>
          {confidence && <span className="text-ink-soft">置信度 {confidence}</span>}
          {asset?.durationSec != null && (
            <span className="text-ink-mute">{formatDuration(asset.durationSec)}</span>
          )}
        </div>

        <p className="min-w-0 text-meta text-ink-soft">
          AI 建议：{suggestedCategory}
          {suggestedTags.length > 0 ? ` · ${suggestedTags.join('、')}` : ''}
        </p>
        {applicable && suggestion.reason && (
          <p className="line-clamp-2 text-meta text-ink-mute">{suggestion.reason}</p>
        )}
        {suggestion.status === 'applied' && showWritten && (
          <p className="text-meta text-ok-deep">
            已写入：{appliedCategory || '—'}
            {appliedTags.length > 0 ? ` · ${appliedTags.join('、')}` : ''}
          </p>
        )}
        {suggestion.status === 'applied' &&
          (suggestion.appliedBy || suggestion.appliedAt) && (
            // 追溯：这条素材是谁在什么时候应用进去的（显示名按当前昵称现取）。
            <p className="text-meta text-ink-mute">
              应用人 {suggestion.appliedByName || suggestion.appliedBy || '—'}
              {suggestion.appliedAt ? ` · ${formatRelative(suggestion.appliedAt)}` : ''}
            </p>
          )}
        {suggestion.status === 'failed' && suggestion.error && (
          <p className="text-meta text-danger">{suggestion.error}</p>
        )}
        {suggestion.status === 'skipped' && suggestion.error && (
          // 跳过不是失败：任务取消、素材已被人工处理、明确不采纳都走这里，用中性色。
          <p className="text-meta text-ink-mute">{suggestion.error}</p>
        )}

        {applicable && canClassify && (
          <div className="flex flex-col gap-2 rounded-md border border-line-soft bg-panel-soft/60 p-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-meta text-ink-mute">类别</span>
              <Select
                aria-label={`第 ${index + 1} 条类别`}
                value={draft.categoryId}
                options={categoryOptions}
                onChange={(event) =>
                  onDraftChange(changeReviewCategory(tags, draft, event.target.value))
                }
              />
              <span className="text-meta text-ink-mute">标签</span>
            </div>
            <TagChipPicker
              tags={categoryTags}
              value={draft.tagIds}
              onChange={(tagIds) => onDraftChange({ ...draft, tagIds })}
              emptyText={
                draft.categoryId
                  ? '这个类别还没有标签'
                  : '未选类别：应用时按「跳过」处理，素材保持未分类'
              }
            />
          </div>
        )}

        {result?.status === 'applied' && (
          <p className="text-meta text-ok-deep">
            本次已应用：
            {result.categoryId ? (categoryName.get(result.categoryId) ?? '未知类别') : '—'}
            {(result.tagIds ?? []).length > 0
              ? ` · ${(result.tagIds ?? [])
                  .map((id) => tagName.get(id))
                  .filter((tag): tag is string => !!tag)
                  .join('、')}`
              : ''}
          </p>
        )}
        {result?.status === 'skipped' && (
          <p className="text-meta text-warn-deep">
            上次未应用：{result.reason || '未写入素材'}
            {applicable ? '；改对后可再次应用' : ''}
          </p>
        )}

        {suggestion.status === 'failed' && canRetryTask && (
          <div>
            <Button
              size="sm"
              variant="ghost"
              disabled={!canClassify || retrying}
              title={canClassify ? undefined : APPLY_PERMISSION}
              loading={retrying}
              onClick={onRetry}
            >
              重试这条
            </Button>
          </div>
        )}
      </div>
    </li>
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
      {suggestion.status === 'failed' && suggestion.error && (
        <p className="text-meta text-danger">{suggestion.error}</p>
      )}
      {suggestion.status === 'skipped' && suggestion.error && (
        <p className="text-meta text-ink-mute">{suggestion.error}</p>
      )}
    </li>
  );
}
