import { parseIsoDate } from '@/shared/lib/date';

/** 模板库排序键（与后端 `SpecSort` 白名单一致）。 */
export type SpecSortKey =
  | '-updatedAt'
  | 'updatedAt'
  | '-firstPublishedAt'
  | 'firstPublishedAt';

export const SPEC_SORT_OPTIONS: ReadonlyArray<{value: SpecSortKey; label: string}> = [
  { value: '-updatedAt', label: '最近更新' },
  { value: 'updatedAt', label: '最早更新' },
  { value: '-firstPublishedAt', label: '最新发布' },
  { value: 'firstPublishedAt', label: '最早发布' },
];

/** 日期筛选作用的时间字段（与后端 `SpecDateField` 一致）。 */
export type SpecDateField = 'updatedAt' | 'firstPublishedAt';

export const SPEC_DATE_FIELD_OPTIONS: ReadonlyArray<{value: SpecDateField; label: string}> = [
  { value: 'updatedAt', label: '最近更新' },
  { value: 'firstPublishedAt', label: '首次发布' },
];

export interface UtcRange {
  dateFrom?: string;
  dateTo?: string;
  invalid: boolean;
}

/**
 * 本地自然日（含首尾）→ UTC ISO 半开区间 `[from, to)`。
 *
 * - `dateFrom` = 本地起始日 00:00 的 UTC 时刻；
 * - `dateTo` = 本地结束日**次日** 00:00 的 UTC 时刻（半开，结束日当天包含在内）；
 * - 单边日期只发对应一端；
 * - 非法日期串或 `from > to` → `{invalid: true}` 且不带任何日期参数
 *   （由页面提示并不发日期，不去撞后端 400）；
 * - `from == to` 是合法的单日区间。
 */
export function localDateRangeToUtc(from: string, to: string): UtcRange {
  const f = parseIsoDate(from || null);
  const t = parseIsoDate(to || null);
  if ((from && !f) || (to && !t)) return { invalid: true };
  if (f && t && f > t) return { invalid: true };
  const out: UtcRange = { invalid: false };
  if (f) {
    const [y, m, d] = f.split('-').map(Number);
    out.dateFrom = new Date(y, m - 1, d, 0, 0, 0, 0).toISOString();
  }
  if (t) {
    const [y, m, d] = t.split('-').map(Number);
    out.dateTo = new Date(y, m - 1, d + 1, 0, 0, 0, 0).toISOString();
  }
  return out;
}
