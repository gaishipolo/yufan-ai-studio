import type { ChipTone } from '@/shared/ui';
import type { WorkOrderProgressOut } from '@/shared/api/schema';

export const WORK_ORDER_STATUS_META: Record<string, { label: string; tone: ChipTone }> = {
  pending_dispatch: { label: '待派发', tone: 'default' },
  preparing: { label: '备料中', tone: 'warn' },
  waiting_material: { label: '待补素材', tone: 'warn' },
  rework: { label: '需返工', tone: 'danger' },
  delivered: { label: '已交片', tone: 'ok' },
  cancelled: { label: '已取消', tone: 'default' },
};

export function workOrderStatusMeta(status?: string | null): { label: string; tone: ChipTone } {
  return WORK_ORDER_STATUS_META[status ?? ''] ?? { label: status || '未知', tone: 'default' };
}

export const WORK_ORDER_STATUS_OPTIONS: { value: string; label: string }[] = [
  { value: 'pending_dispatch', label: '待派发' },
  { value: 'preparing', label: '备料中' },
  { value: 'waiting_material', label: '待补素材' },
  { value: 'rework', label: '需返工' },
  { value: 'delivered', label: '已交片' },
  { value: 'cancelled', label: '已取消' },
];

export const WORK_ORDER_FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: 'all', label: '全部' },
  ...WORK_ORDER_STATUS_OPTIONS,
];

export const SEGMENT_METHOD_LABELS: Record<string, string> = {
  '': '未选做法',
  aigc: 'AIGC',
  live: '实拍',
  edit: '剪辑混剪',
  existing: '已有素材',
};

export const SEGMENT_METHOD_OPTIONS: { value: string; label: string }[] = [
  { value: '', label: '未选做法' },
  { value: 'aigc', label: 'AIGC' },
  { value: 'live', label: '实拍' },
  { value: 'edit', label: '剪辑混剪' },
  { value: 'existing', label: '已有素材' },
];

export const SEGMENT_STATUS_META: Record<string, { label: string; tone: ChipTone }> = {
  pending: { label: '待处理', tone: 'default' },
  in_progress: { label: '进行中', tone: 'warn' },
  delivered: { label: '已交', tone: 'primary' },
  accepted: { label: '已验收', tone: 'ok' },
};

export function segmentStatusMeta(status?: string | null): { label: string; tone: ChipTone } {
  return SEGMENT_STATUS_META[status ?? ''] ?? { label: status || '未知', tone: 'default' };
}

export const SEGMENT_STATUS_OPTIONS: { value: string; label: string }[] = [
  { value: 'pending', label: '待处理' },
  { value: 'in_progress', label: '进行中' },
  { value: 'delivered', label: '已交' },
  { value: 'accepted', label: '已验收' },
];

export function progressText(progress?: WorkOrderProgressOut | null): string {
  const total = progress?.total ?? 0;
  const accepted = progress?.accepted ?? 0;
  const delivered = progress?.delivered ?? 0;
  return `已验收 ${accepted}/${total} 段${delivered ? ` · 已交 ${delivered}` : ''}`;
}

export function segmentMethodLabel(method?: string | null): string {
  return SEGMENT_METHOD_LABELS[method ?? ''] ?? method ?? '';
}
