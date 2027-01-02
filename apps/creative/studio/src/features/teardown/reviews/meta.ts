import type { ChipTone } from '@/shared/ui';
import type {
  ReviewChecklistOut,
  ReviewCommentOut,
  ReviewGatesOut,
} from '@/shared/api/schema';

export type ReviewStatus = 'pending' | 'in_review' | 'returned' | 'recheck' | 'approved';
export type CommentField = 'voiceover' | 'visual' | 'subtitle' | 'case' | 'framework';
export type GateKey = 'caseVideo' | 'framework' | 'script';
export type ChecklistKey =
  | 'caseValid'
  | 'originalOk'
  | 'frameworkMatch'
  | 'audienceMatch'
  | 'hook3s'
  | 'ctaProduct';

export const REVIEW_STATUS_META: Record<string, { label: string; tone: ChipTone }> = {
  pending: { label: '待审', tone: 'default' },
  in_review: { label: '审阅中', tone: 'warn' },
  returned: { label: '退回修改', tone: 'danger' },
  recheck: { label: '复审中', tone: 'warn' },
  approved: { label: '已通过', tone: 'ok' },
};

export function reviewStatusMeta(status?: string | null): { label: string; tone: ChipTone } {
  return REVIEW_STATUS_META[status ?? ''] ?? { label: status || '未知', tone: 'default' };
}

export const REVIEW_ACTIVE_STATUSES = ['pending', 'in_review', 'recheck'];

export function isReviewActive(status?: string | null): boolean {
  return REVIEW_ACTIVE_STATUSES.includes(status ?? '');
}

export const GATE_ITEMS: { key: GateKey; label: string }[] = [
  { key: 'caseVideo', label: '过案例视频' },
  { key: 'framework', label: '过框架' },
  { key: 'script', label: '过脚本' },
];

export const CHECKLIST_ITEMS: { key: ChecklistKey; label: string }[] = [
  { key: 'caseValid', label: '案例引用成立' },
  { key: 'originalOk', label: '未照搬原片' },
  { key: 'frameworkMatch', label: '框架一致且结构完整' },
  { key: 'audienceMatch', label: '人群与卖点匹配' },
  { key: 'hook3s', label: '钩子在前 3s' },
  { key: 'ctaProduct', label: 'CTA 落到商品' },
];

export const COMMENT_FIELD_LABELS: Record<string, string> = {
  voiceover: '口播',
  visual: '画面',
  subtitle: '字幕',
  case: '案例',
  framework: '框架',
};

export const COMMENT_FIELD_OPTIONS: { value: CommentField; label: string }[] = [
  { value: 'voiceover', label: '口播' },
  { value: 'visual', label: '画面' },
  { value: 'subtitle', label: '字幕' },
  { value: 'case', label: '案例' },
  { value: 'framework', label: '框架' },
];

export const COMMENT_SEGMENT_OPTIONS = [
  { value: 'A', label: 'A 段' },
  { value: 'B', label: 'B 段' },
  { value: 'C', label: 'C 段' },
  { value: 'D', label: 'D 段' },
];

export function isSegmentField(field?: string | null): boolean {
  return field === 'voiceover' || field === 'visual' || field === 'subtitle';
}

export function isSegmentComment(comment: Pick<ReviewCommentOut, 'field' | 'segmentKey'>): boolean {
  return isSegmentField(comment.field) && ['A', 'B', 'C', 'D'].includes(comment.segmentKey ?? '');
}

export function commentLocation(comment: Pick<ReviewCommentOut, 'field' | 'segmentKey'>): string {
  const field = COMMENT_FIELD_LABELS[comment.field ?? ''] ?? comment.field ?? '';
  if (comment.segmentKey) return `${comment.segmentKey} 段 · ${field}`;
  return field || '整条';
}

export function allGatesGreen(gates?: ReviewGatesOut): boolean {
  return GATE_ITEMS.every((item) => Boolean(gates?.[item.key]));
}

export function allChecklistGreen(checklist?: ReviewChecklistOut): boolean {
  return CHECKLIST_ITEMS.every((item) => Boolean(checklist?.[item.key]));
}

export function formatWait(submittedAt?: string | null): string {
  if (!submittedAt) return '';
  const time = new Date(submittedAt).getTime();
  if (!Number.isFinite(time)) return '';
  const minutes = Math.max(0, Math.floor((Date.now() - time) / 60000));
  if (minutes < 60) return `等 ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 24) return `等 ${hours}h${rest ? `${String(rest).padStart(2, '0')}m` : ''}`;
  return `等 ${Math.floor(hours / 24)}d${hours % 24}h`;
}
