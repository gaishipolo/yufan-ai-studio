import type { ChipTone } from '@/shared/ui';

export const ACTUAL_METHOD_META: Record<string, { label: string; tone: ChipTone }> = {
  mixcut: { label: '剪辑混剪', tone: 'primary' },
  live: { label: '实拍', tone: 'default' },
  aigc: { label: 'AIGC', tone: 'primary' },
  other: { label: '其他', tone: 'default' },
};

export const ACTUAL_METHOD_OPTIONS: { value: string; label: string }[] = [
  { value: 'mixcut', label: '剪辑混剪' },
  { value: 'live', label: '实拍' },
  { value: 'aigc', label: 'AIGC' },
  { value: 'other', label: '其他' },
];

export function actualMethodMeta(method?: string | null): { label: string; tone: ChipTone } {
  return ACTUAL_METHOD_META[method ?? ''] ?? { label: method || '未填', tone: 'default' };
}

export function actualMethodLabel(method?: string | null): string {
  return actualMethodMeta(method).label;
}

export function formatDuration(sec?: number | null): string {
  if (sec == null || !Number.isFinite(sec)) return '—';
  return `${Number.isInteger(sec) ? sec : sec.toFixed(1)} 秒`;
}
