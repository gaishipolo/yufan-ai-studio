import { describe, expect, it } from 'vitest';
import { parseIsoDate } from './date';

describe('parseIsoDate', () => {
  it('接受真实存在的 YYYY-MM-DD 日期', () => {
    expect(parseIsoDate('2026-12-16')).toBe('2026-12-16');
    expect(parseIsoDate('2024-02-29')).toBe('2024-02-29');
  });

  it('空值与非法格式返回 null', () => {
    expect(parseIsoDate(null)).toBeNull();
    expect(parseIsoDate('')).toBeNull();
    expect(parseIsoDate('abc')).toBeNull();
    expect(parseIsoDate('2026-2-3')).toBeNull();
    expect(parseIsoDate('2026-12-16T00:00:00Z')).toBeNull();
  });

  it('回绕到别的日期的串不认（2026-02-30 / 非闰年 02-29）', () => {
    // Date 会把 2026-02-30 滚到 3 月 2 日；回环比对必须把它判为非法。
    expect(parseIsoDate('2026-02-30')).toBeNull();
    expect(parseIsoDate('2026-02-29')).toBeNull();
    expect(parseIsoDate('2026-13-01')).toBeNull();
    expect(parseIsoDate('2026-00-10')).toBeNull();
  });
});
