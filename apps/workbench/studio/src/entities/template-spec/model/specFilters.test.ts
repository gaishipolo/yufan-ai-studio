import { describe, expect, it } from 'vitest';
import {
  localDateRangeToUtc,
  SPEC_DATE_FIELD_OPTIONS,
  SPEC_SORT_OPTIONS,
} from './specFilters';

describe('localDateRangeToUtc', () => {
  it('双端日期：本地自然日含首尾 → UTC 半开 [from 00:00, to 次日 00:00)', () => {
    expect(localDateRangeToUtc('2026-12-01', '2026-12-15')).toEqual({
      invalid: false,
      dateFrom: new Date(2026, 11, 1, 0, 0, 0, 0).toISOString(),
      dateTo: new Date(2026, 11, 16, 0, 0, 0, 0).toISOString(),
    });
  });

  it('单起始日期只给 dateFrom，不带 dateTo', () => {
    expect(localDateRangeToUtc('2026-12-01', '')).toEqual({
      invalid: false,
      dateFrom: new Date(2026, 11, 1, 0, 0, 0, 0).toISOString(),
    });
  });

  it('单结束日期只给 dateTo（次日零点），不带 dateFrom', () => {
    expect(localDateRangeToUtc('', '2026-12-15')).toEqual({
      invalid: false,
      dateTo: new Date(2026, 11, 16, 0, 0, 0, 0).toISOString(),
    });
  });

  it('from == to 是合法的单日区间', () => {
    expect(localDateRangeToUtc('2026-12-01', '2026-12-01')).toEqual({
      invalid: false,
      dateFrom: new Date(2026, 11, 1, 0, 0, 0, 0).toISOString(),
      dateTo: new Date(2026, 11, 2, 0, 0, 0, 0).toISOString(),
    });
  });

  it('from > to 为 invalid，且不带任何日期参数', () => {
    expect(localDateRangeToUtc('2026-12-15', '2026-12-01')).toEqual({ invalid: true });
  });

  it('非法日期串为 invalid（含回绕日期），且不带任何日期参数', () => {
    expect(localDateRangeToUtc('abc', '2026-12-15')).toEqual({ invalid: true });
    expect(localDateRangeToUtc('2026-02-30', '')).toEqual({ invalid: true });
    expect(localDateRangeToUtc('', '2026-12-32')).toEqual({ invalid: true });
  });

  it('两端都为空时是合法的空区间（不发日期参数）', () => {
    expect(localDateRangeToUtc('', '')).toEqual({ invalid: false });
  });
});

describe('SPEC_SORT_OPTIONS', () => {
  it('四项排序的顺序与中文标签固定', () => {
    expect(SPEC_SORT_OPTIONS).toEqual([
      { value: '-updatedAt', label: '最近更新' },
      { value: 'updatedAt', label: '最早更新' },
      { value: '-firstPublishedAt', label: '最新发布' },
      { value: 'firstPublishedAt', label: '最早发布' },
    ]);
  });
});

describe('SPEC_DATE_FIELD_OPTIONS', () => {
  it('两项时间口径的顺序与中文标签固定', () => {
    expect(SPEC_DATE_FIELD_OPTIONS).toEqual([
      { value: 'updatedAt', label: '最近更新' },
      { value: 'firstPublishedAt', label: '首次发布' },
    ]);
  });
});
