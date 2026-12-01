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