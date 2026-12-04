import type { UsageGranularity, UsageScope } from '@/entities/usage/model/types';

export type RangeKey = '7d' | '30d' | '90d';

export const RANGE_OPTIONS: { value: RangeKey; label: string; days: number }[] = [
  { value: '7d', label: '近 7 天', days: 7 },
  { value: '30d', label: '近 30 天', days: 30 },
  { value: '90d', label: '近 90 天', days: 90 },
];

export const GRANULARITY_OPTIONS: { value: UsageGranularity; label: string }[] = [
  { value: 'day', label: '按日' },
  { value: 'week', label: '按周' },
];

export const SCOPE_OPTIONS: { value: UsageScope; label: string }[] = [
  { value: 'mine', label: '我的' },
  { value: 'all', label: '全部成员' },
];

/** 按 UTC 取日期字符串，和后端的桶边界保持一致。 */
function isoDate(moment: Date): string {
  return moment.toISOString().slice(0, 10);
}

/** 上海相对 UTC 的固定偏移：中国自 1991 年起没有夏令时，+08:00 恒成立。 */
const SHANGHAI_OFFSET_MS = 8 * 3_600_000;

/** `moment` 落在上海日历上的哪一天（`YYYY-MM-DD`）。 */
function shanghaiIsoDate(moment: Date): string {
  return new Date(moment.getTime() + SHANGHAI_OFFSET_MS).toISOString().slice(0, 10);
}

/**
 * 「近 N 天」的区间。
 *
 * 含首尾：近 7 天 = 今天往前 6 天到今天，一共 7 个桶。
 */
export function rangeBounds(key: RangeKey): { start: string; end: string } {
  const days = RANGE_OPTIONS.find((option) => option.value === key)?.days ?? 30;
  const end = new Date();
  const start = new Date(end.getTime() - (days - 1) * 86_400_000);
  return { start: isoDate(start), end: isoDate(end) };
}

/**
 * 花费的「近 N 天」区间，日期按**上海日历**取。
 *
 * 花费按实际扣费时间的上海日历日归日（后端 `infra.billing.read` 的 `shanghai_today`
 * / `shanghai_day_window`），接口不传 `end` 时默认也取上海今天 —— 所以这个口径只能
 * 在服务端兜底，页面必须自己给对。
 *
 * UTC 日期（`toISOString()`）在上海 00:00–08:00 之间还停在昨天：花费页签的最后一桶
 * 是昨天，当天已经扣掉的费用整段掉出「近 7 天」。计数图表不走这里，仍用 UTC
 * （`rangeBounds`），两者的桶边界本来就不同（`usage_metrics` 按 UTC 归日）。
 */
export function shanghaiRangeBounds(key: RangeKey): { start: string; end: string } {
  const days = RANGE_OPTIONS.find((option) => option.value === key)?.days ?? 30;
  const end = new Date();
  const start = new Date(end.getTime() - (days - 1) * 86_400_000);
  return { start: shanghaiIsoDate(start), end: shanghaiIsoDate(end) };
}
