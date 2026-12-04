export const ORDER_STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  rendering: '生成中',
  pending_review: '待审',
  completed: '已完成',
  failed: '失败',
  discarded: '已废弃',
};

export const ORDER_STATUS_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'draft', label: '草稿' },
  { value: 'rendering', label: '生成中' },
  { value: 'failed', label: '失败' },
  { value: 'pending_review', label: '待审' },
  { value: 'completed', label: '已完成' },
  { value: 'discarded', label: '已废弃' },
] as const;

const CUT_STATUS_LABEL: Record<string, string> = {
  queued: '排队中',
  rendering: '生成中',
  pending_review: '待审',
  approved: '已通过',
  failed: '失败',
  discarded: '已废弃',
};

export function orderStatusLabel(status: string): string {
  return ORDER_STATUS_LABEL[status] ?? status;
}

export function cutStatusLabel(status: string): string {
  return CUT_STATUS_LABEL[status] ?? status;
}

const CLASSIFY_TASK_STATUS_LABEL: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  cancelled: '已取消',
  failed: '失败',
};

const CLASSIFY_SUGGESTION_STATUS_LABEL: Record<string, string> = {
  pending: '等待',
  running: '处理中',
  succeeded: '已出建议',
  failed: '失败',
  applied: '已应用',
  skipped: '已跳过',
};

export function classifyTaskStatusLabel(status: string): string {
  return CLASSIFY_TASK_STATUS_LABEL[status] ?? status;
}

/**
 * 分类任务状态 → 徽章色调（历史列表与任务详情共用一份）。
 *
 * 两处都摊开同一列状态：各写一份的话，改颜色时很容易只改一处，
 * 同一个任务在历史里是黄、点进去变青。
 */
export const TASK_CHIP_TONE = {
  queued: 'warn',
  running: 'brand',
  completed: 'ok',
  cancelled: 'default',
  failed: 'danger',
} as const;

export function classifySuggestionStatusLabel(status: string): string {
  return CLASSIFY_SUGGESTION_STATUS_LABEL[status] ?? status;
}
