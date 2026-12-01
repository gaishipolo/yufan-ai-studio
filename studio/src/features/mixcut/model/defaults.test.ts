import { describe, expect, it } from 'vitest';
import type { MixcutCategoryOut } from '@/shared/api/schema';
import { defaultConfig } from './defaults';

function category(id: string, assetCount: number): MixcutCategoryOut {
  return { id, name: id, sortOrder: 0, assetCount, frameworkCount: 0 };
}

describe('defaultConfig', () => {
  it('跳过没有素材的类别，取首尾可用类别', () => {
    const config = defaultConfig([
      category('empty', 0),
      category('front', 2),
      category('mid', 1),
      category('back', 3),
      category('empty2', 0),
    ]);
    expect(config.segments.map((segment) => segment.categoryId)).toEqual([
      'front',
      'back',
    ]);
  });

  it('只有一个可用类别时只建一段', () => {
    const config = defaultConfig([category('empty', 0), category('only', 1)]);
    expect(config.segments).toHaveLength(1);
    expect(config.segments[0].categoryId).toBe('only');
  });

  it('全空时仍保留一个可编辑段', () => {
    const config = defaultConfig([category('first', 0), category('second', 0)]);
    expect(config.segments).toHaveLength(1);
    expect(config.segments[0].categoryId).toBe('first');
  });
});