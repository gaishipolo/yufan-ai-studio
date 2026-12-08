import { formatDuration } from '@/shared/lib/format';

/**
 * 秒 → 「4.3s」
 *
 * 原片时长是毫秒来的（4332ms → 4.332s），直接展示会拖一串没用的零数；
 * 保留一位小数，够看出差别，又不像在报精度。超过一分钟取整 —— 「1m16s」比
 * 「1m15.5s」像人话。
 */
export function formatSeconds(seconds: number): string {
  const rounded =
    seconds >= 60 ? Math.round(seconds) : Math.round(seconds * 10) / 10;
  return formatDuration(rounded);
}

/**
 * 时长区间 → 「约 4.3s–6s」
 *
 * 片段是完整原片（ADR-0001），时长由抽到哪条决定，所以只能给上下界。
 * 说不准（null）就不显示 —— 宁可没有，也不给一个猜出来的数。
 */
export function formatDurationRange(
  min: number | null | undefined,
  max: number | null | undefined,
): string {
  if (min === null || min === undefined) return '';
  if (max === null || max === undefined) return '';
  if (min === max) return `约 ${formatSeconds(min)}`;
  return `约 ${formatSeconds(min)}–${formatSeconds(max)}`;
}
