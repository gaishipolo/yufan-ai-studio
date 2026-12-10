import { describe, expect, it } from 'vitest';
import type { MixcutCategoryOut } from '@/shared/api/schema';
import {
  asFrameworkConfig,
  asOrderConfig,
  defaultFrameworkConfig,
  defaultOrderConfig,
} from './defaults';

function category(id: string, assetCount: number): MixcutCategoryOut {
  return { id, name: id, sortOrder: 0, assetCount, frameworkCount: 0 };
}

const categories = [
  category('empty', 0),
  category('front', 2),
  category('mid', 1),
  category('back', 3),
  category('empty2', 0),
];

describe('defaultOrderConfig', () => {
  it('跳过没有素材的类别，取首尾可用类别', () => {
    const config = defaultOrderConfig(categories);
    expect(config.schemaVersion).toBe(2);
    expect(config.segments.map((segment) => segment.categoryId)).toEqual([
      'front',
      'back',
    ]);
    expect(config.segments.every((segment) => (segment.folderIds ?? []).length === 0)).toBe(
      true,
    );
  });

  it('只有一个可用类别时只建一段', () => {
    const config = defaultOrderConfig([category('empty', 0), category('only', 1)]);
    expect(config.segments).toHaveLength(1);
    expect(config.segments[0].categoryId).toBe('only');
  });

  it('全空时仍保留一个可编辑段', () => {
    const config = defaultOrderConfig([category('first', 0), category('second', 0)]);
    expect(config.segments).toHaveLength(1);
    expect(config.segments[0].categoryId).toBe('first');
  });

  it('默认素材去重为 none、画面扰动关闭、口播关闭', () => {
    expect(defaultOrderConfig(categories).dedupe).toEqual({
      overlap: 'none',
      visual: false,
      voiceover: 'off',
    });
    expect(defaultFrameworkConfig(categories).dedupe).toEqual({
      overlap: 'none',
      visual: false,
      voiceover: 'off',
    });
  });
});

describe('框架与工单配置互转', () => {
  it('框架配置只有段、类别、标签、上限与去重（产品无关）', () => {
    const config = defaultFrameworkConfig(categories);
    expect(config.schemaVersion).toBe(2);
    expect(config.segments[0]).not.toHaveProperty('folderIds');
    expect(config.segments[0]).not.toHaveProperty('mode');
    expect(config.segments[0]).not.toHaveProperty('assetIds');
  });

  it('dedupe 随框架/工单互转，不被剥掉', () => {
    const framework = defaultFrameworkConfig(categories);
    framework.dedupe = { overlap: 'strong', visual: true, voiceover: 'strict' };

    const order = asOrderConfig(framework);
    expect(order.dedupe).toEqual({
      overlap: 'strong',
      visual: true,
      voiceover: 'strict',
    });
    expect(asFrameworkConfig(order).dedupe).toEqual({
      overlap: 'strong',
      visual: true,
      voiceover: 'strict',
    });
  });

  it('套用框架到工单补齐空文件夹，保存回框架丢掉文件夹', () => {
    const framework = defaultFrameworkConfig(categories);
    const order = asOrderConfig(framework);
    expect(order.segments.every((segment) => (segment.folderIds ?? []).length === 0)).toBe(
      true,
    );
    order.segments[0].folderIds = ['folder_1'];
    const saved = asFrameworkConfig(order);
    expect(saved.segments[0]).not.toHaveProperty('folderIds');
    expect(saved.segments[0].categoryId).toBe(order.segments[0].categoryId);
  });
});
