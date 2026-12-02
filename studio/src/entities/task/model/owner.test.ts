import { describe, expect, it } from 'vitest';
import { ownerLabel } from './owner';

describe('ownerLabel', () => {
  it('他人任务用显示名', () => {
    expect(ownerLabel('u_002', '林设计', 'u_001')).toBe('林设计');
  });

  it('自己的任务不显示', () => {
    expect(ownerLabel('u_001', '老大', 'u_001')).toBeNull();
  });

  it('归属 ID 缺失时不知道是谁，不触发', () => {
    expect(ownerLabel('', '', 'u_001')).toBeNull();
  });

  it('目录查不到名字时显示未知用户，不回退裸 ID', () => {
    expect(ownerLabel('u_002', '', 'u_001')).toBe('未知用户');
  });
});