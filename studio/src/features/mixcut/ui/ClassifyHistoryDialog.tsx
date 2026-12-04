import { useState } from 'react';
import { useMixcutClassifyHistory } from '@/entities/mixcut/api/mixcut.queries';
import type { MixcutClassifyTaskSummaryOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { formatRelative } from '@/shared/lib/format';
import { Chip, EmptyState, Modal, Notice, Pager, Skeleton } from '@/shared/ui';
import { classifyTaskStatusLabel } from '../model/status';

const PAGE_SIZE = 10;

const STATUS_TONE = {
  queued: 'warn',
  running: 'brand',
  completed: 'ok',
  cancelled: 'default',
  failed: 'danger',
} as const;

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : '读取失败';
}

function isActive(status: string): boolean {
  return status === 'queued' || status === 'running';
}

/**
 * AI 分类任务历史：全部任务、按发起时间倒序分页。
 *
 * 这一屏只回答「挑哪一条打开」：状态、模型、发起人、几成几败、起止时间。
 * 逐条建议、实际写入与跳过原因在点进去的进度/审核弹窗里看——历史列表把
 * 200 行建议一起拉下来，既慢又没人读。
 *
 * 入口只在有 `mixcut:asset:classify` 时出现（发起/审核这条工作流的一部分）；
 * 打开后的详情仍按 `mixcut:asset:read` 校验。
 */
export function ClassifyHistoryDialog({
  onClose,
  onOpenTask,
}: {
  onClose: () => void;
  onOpenTask: (taskId: string) => void;
}) {
  const [page, setPage] = useState(1);
  const history = useMixcutClassifyHistory({ page, pageSize: PAGE_SIZE });
  const items = history.data?.items ?? [];
  const total = history.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <Modal open onClose={onClose} title="AI 分类任务历史" width={720}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          全部任务按发起时间倒序（共 {history.isLoading ? '…' : total} 条）；运行中的任务
          点进去还能继续看进度。分类结果只是建议，审核确认后才会写入素材。
        </p>

        {history.isError ? (
          <Notice tone="error" title="历史读取失败">
            {errorText(history.error)}
          </Notice>
        ) : history.isLoading ? (
          // 骨架按整页条数铺满同一个滚动区：数据到位时弹窗不因 3 行→10 行突然长高。
          <ul
            aria-busy
            aria-label="正在读取分类任务"
            className="scroll-thin flex max-h-[46vh] flex-col divide-y divide-line-soft overflow-hidden rounded-lg border border-line-soft"
          >
            {Array.from({ length: PAGE_SIZE }, (_, index) => (
              <li key={index} className="px-3 py-2">
                <Skeleton className="h-12" />
              </li>
            ))}
          </ul>
        ) : items.length === 0 ? (
          <EmptyState
            title="还没有 AI 分类任务"
            description="在素材库里选中未分类素材并发起一次，任务就会出现在这里。"
          />
        ) : (
          <ul
            aria-label="分类任务列表"
            className="scroll-thin flex max-h-[46vh] flex-col divide-y divide-line-soft overflow-auto rounded-lg border border-line-soft"
          >
            {items.map((task) => (
              <li key={task.id}>
                <TaskRow task={task} onOpen={() => onOpenTask(task.id)} />
              </li>
            ))}
          </ul>
        )}

        <Pager
          page={page}
          totalPages={totalPages}
          busy={history.isFetching}
          onChange={setPage}
          className="border-t-0 px-0"
        />
      </div>
    </Modal>
  );
}

function TaskRow({
  task,
  onOpen,
}: {
  task: MixcutClassifyTaskSummaryOut;
  onOpen: () => void;
}) {
  const creator = task.createdByName || task.createdBy || '未知';
  const timing = task.finishedAt
    ? `开始 ${formatRelative(task.startedAt ?? task.createdAt)} · 结束 ${formatRelative(task.finishedAt)}`
    : isActive(task.status)
      ? '还在处理，点开可看逐条进度'
      : '还没开始';
  // 拼成一整串再渲染：既能被 `getByText` 一次匹配，也避免 JSX 空白把数字拆散。
  const counts = [
    `共 ${task.totalCount ?? 0} 条`,
    `成功 ${task.succeededCount ?? 0}`,
    `失败 ${task.failedCount ?? 0}`,
    (task.skippedCount ?? 0) > 0 ? `跳过 ${task.skippedCount}` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full flex-col gap-1 px-3 py-2 text-left transition-colors hover:bg-line-soft/40 focus-visible:bg-line-soft/40 focus-visible:outline-none"
    >
      <span className="flex flex-wrap items-center gap-2">
        <Chip
          tone={STATUS_TONE[task.status as keyof typeof STATUS_TONE] ?? 'default'}
        >
          {classifyTaskStatusLabel(task.status)}
        </Chip>
        <span className="min-w-0 truncate text-xs text-ink" title={task.model}>
          模型 {task.model || '—'}
        </span>
        <span className="text-meta text-ink-mute">{creator}</span>
        <span aria-hidden className="text-ink-mute">
          ·
        </span>
        <span className="text-meta text-ink-mute">
          发起于 {formatRelative(task.createdAt)}
        </span>
        <span className="ml-auto text-meta tabular-nums text-ink-mute">
          {counts}
        </span>
      </span>
      <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
        <span>{timing}</span>
        <span aria-hidden>·</span>
        <span className="text-ink-soft">
          {isActive(task.status) ? '查看进度' : '查看结果'}
        </span>
        {task.status === 'failed' && task.error && (
          <span className="min-w-0 truncate text-danger" title={task.error}>
            {task.error}
          </span>
        )}
      </span>
    </button>
  );
}