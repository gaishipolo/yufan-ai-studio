import { describe, expect, it } from 'vitest';
import { formatDurationRange, formatSeconds } from './duration';

describe('时长格式化', () => {
  it('秒保留一位小数；超过一分钟取整，别拖一串零数', () => {
    expect(formatSeconds(4)).toBe('4s');
    expect(formatSeconds(4.332)).toBe('4.3s');
    expect(formatSeconds(75.5)).toBe('1m16s');
  });

  it('区间给上下界；上下界一样就只给一个数', () => {
    expect(formatDurationRange(4, 6)).toBe('约 4s–6s');
    expect(formatDurationRange(4, 4)).toBe('约 4s');
  });

  it('说不准就不显示 —— 宁可没有，也不猜', () => {
    expect(formatDurationRange(null, 6)).toBe('');
    expect(formatDurationRange(4, null)).toBe('');
    expect(formatDurationRange(undefined, undefined)).toBe('');
  });
});
