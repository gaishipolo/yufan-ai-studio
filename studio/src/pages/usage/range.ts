import type { UsageGranularity, UsageScope } from '@/entities/usage/model/types';

export type RangeKey = '7d' | '30d' | '90d' | 'custom';

export const RANGE_OPTIONS: { value: RangeKey; label: string; days?: number }[] = [
  { value: '7d', label: '近 7 天', days: 7 },
  { value: '30d', label: '近 30 天', days: 30 },
  { value: '90d', label: '近 90 天', days: 90 },
  /* 「自定义」没有天数：起止由用户填。选中时用当前区间的实际起止预填两个日期框，
     免得点了「自定义」却看见两个空框，还得自己猜该填哪天。 */
  { value: 'custom', label: '自定义' },
];

/**
 * 单次查询允许的最大区间（天）。与后端 `MAX_RANGE_DAYS` 同口径。
 *
 * 前后端各留一份是刻意的：后端**永远**会截断，前端要提前告诉用户
 * 「你填的一年会被截成一年以内」，而不是画一段空白再让人猜。
 */
export const MAX_RANGE_DAYS = 366;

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

/** 默认区间长度（天）。与后端 `DEFAULT_RANGE_DAYS` 同口径：含首尾。 */
export const DEFAULT_RANGE_DAYS = 30;

/** UTC 的今天。 */
export function utcToday(): string {
  return isoDate(new Date());
}

/** 上海日历的今天（花费按这张日历归日）。 */
export function shanghaiToday(): string {
  return shanghaiIsoDate(new Date());
}

/**
 * URL 里的日期参数：`YYYY-MM-DD`，且必须是**真实存在**的那一天。
 *
 * `2026-02-31` 会被 `Date` 滚到 3 月 3 日 —— 那不是用户填的那天，
 * 照着显示就会拿到一段没人要的区间。解析不过就当没填。
 */
export function parseIsoDate(value: string | null): string | null {
  if (!value) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return null;
  if (parsed.toISOString().slice(0, 10) !== value) return null;
  return value;
}

/** 日期字符串推前推后若干天（`days` 可为负）。 */
export function shiftIsoDate(iso: string, days: number): string {
  const moment = new Date(`${iso}T00:00:00Z`);
  return new Date(moment.getTime() + days * 86_400_000).toISOString().slice(0, 10);
}

/**
 * 把「可能缺一端」的日期对补成完整区间。
 *
 * 缺的按**后端同一套默认**补：右端 = 今天，左端 = 右端往前 30 天
 * （后端 `DEFAULT_RANGE_DAYS = 30`，含首尾即 -29 天）。
 * 写反了（起 > 止）就交换 —— 与后端 `_clamp_days` 同一口径：界面显示的
 * 必须是后端真正取的那一段，否则用户照页头核对会核对错。
 *
 * `today` 由调用方给：计数侧是 UTC 的今天，花费侧是上海日历的今天
 * （两边归日用的日历不同，默认右端也就不同）。
 */
export function resolveCustomBounds(
  start: string | null,
  end: string | null,
  today: string,
): { start: string; end: string } {
  let resolvedEnd = end ?? today;
  let resolvedStart = start ?? shiftIsoDate(resolvedEnd, -(DEFAULT_RANGE_DAYS - 1));
  if (resolvedStart > resolvedEnd) {
    /* 写反了：按反过来读，比报错更省事（两个日期都是用户自己填的） */
    const swapped = resolvedStart;
    resolvedStart = resolvedEnd;
    resolvedEnd = swapped;
  }
  /* 超长区间在前端就截，与后端 `_clamp_days` 同一口径（起点收到 end 往前 365 天）。
     不截的话：页头显示两年、数据只有最近 366 天 —— 用户照页头核对会核对错，
     而花费那一屏连后端的 clamped 信号都没有（它的汇总出参没这个字段）。 */
  const earliest = shiftIsoDate(resolvedEnd, -(MAX_RANGE_DAYS - 1));
  if (resolvedStart < earliest) resolvedStart = earliest;
  return { start: resolvedStart, end: resolvedEnd };
}

/** 区间跨了多少天（含首尾）。 */
export function rangeDays(bounds: { start: string; end: string }): number {
  const from = new Date(`${bounds.start}T00:00:00Z`).getTime();
  const to = new Date(`${bounds.end}T00:00:00Z`).getTime();
  return Math.round((to - from) / 86_400_000) + 1;
}
