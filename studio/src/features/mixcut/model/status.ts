import type { MixcutOrderSummaryOut } from '@/shared/api/schema';
import { formatDateTime } from '@/shared/lib/format';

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

/**
 * 任务中心的**展示阶段**（后端 summary 派生，不落库）。
 *
 * 与底层 `status` 分开：`rendering` 再细分排队/渲染，`discarded` 再细分驳回/
 * 已取消；页面只渲染这里的文案，不再自己推断。
 */
export const ORDER_PHASE_LABEL: Record<string, string> = {
  draft: '待提交',
  queued: '排队',
  rendering: '渲染',
  pending_review: '待审片',
  rejected: '驳回',
  cancelled: '已取消',
  completed: '已完成',
  failed: '失败',
};

export const ORDER_PHASE_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'draft', label: '待提交' },
  { value: 'queued', label: '排队' },
  { value: 'rendering', label: '渲染' },
  { value: 'pending_review', label: '待审片' },
  { value: 'rejected', label: '驳回' },
  { value: 'cancelled', label: '已取消' },
  { value: 'completed', label: '已完成' },
  { value: 'failed', label: '失败' },
] as const;

export function orderPhaseLabel(phase: string): string {
  // 后端若新增阶段，先回退旧 status 文案，再回退原值（不显示英文枚举之外的空白）。
  return ORDER_PHASE_LABEL[phase] ?? ORDER_STATUS_LABEL[phase] ?? phase;
}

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


/**
 * 任务中心「无操作卡」footer 的真实元数据。
 *
 * 用户拍板：任务中心所有卡统一 259px；没有按钮的卡不能留空白 footer，
 * 用 summary 已有的真实字段补一条业务信息（创建/提交/完成时间或审片人）。
 * 审片列表不传 meta，保持 224px。
 */
export function orderFooterMeta(order: MixcutOrderSummaryOut): string {
  if (order.phase === 'draft') {
    return `创建于 ${formatDateTime(order.createdAt)}`;
  }
  if (order.phase === 'pending_review') {
    return `审片人：${order.reviewerName || '未指派'}`;
  }
  if (order.phase === 'completed') {
    return `完成于 ${formatDateTime(order.finishedAt ?? order.createdAt)}`;
  }
  if (order.submittedAt) {
    return `提交于 ${formatDateTime(order.submittedAt)}`;
  }
  return `创建于 ${formatDateTime(order.createdAt)}`;
}
