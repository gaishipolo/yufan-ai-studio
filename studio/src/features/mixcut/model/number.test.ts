import { describe, expect, it } from 'vitest';
import { clampWholeNumber } from './number';

describe('clampWholeNumber', () => {
  it('超过上界时夹到上界', () => {
    expect(clampWholeNumber('51', 1, 50)).toBe(50);
  });

  it('小数向下取整', () => {
    expect(clampWholeNumber('1.5', 1, 50)).toBe(1);
    expect(clampWholeNumber('1.9', 1, 50)).toBe(1);
    expect(clampWholeNumber('7.9', 1, 50)).toBe(7);
  });

  it('0、空串、NaN、负数都回到下界', () => {
    expect(clampWholeNumber('0', 1, 50)).toBe(1);
    expect(clampWholeNumber('', 1, 50)).toBe(1);
    expect(clampWholeNumber('abc', 1, 50)).toBe(1);
    expect(clampWholeNumber('-3', 1, 50)).toBe(1);
  });

  it('max=null 时只夹下界，不设上界', () => {
    expect(clampWholeNumber('500', 1, null)).toBe(500);
    expect(clampWholeNumber('0', 1, null)).toBe(1);
    expect(clampWholeNumber('abc', 1, null)).toBe(1);
  });
});