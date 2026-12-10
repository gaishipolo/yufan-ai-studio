import type {
  MixcutCategoryOut,
  MixcutFrameworkConfig,
  MixcutOrderConfig,
  MixcutOrderSegment,
} from '@/shared/api/schema';

/**
 * 默认配方：优先用「有素材」的类别，取首尾两段；全空时也留一个可编辑段。
 *
 * 段从 v2 起只有「类别 + 标签」是配方；工单还会多出文件夹（`folderIds`）与
 * 05 的手选例外。所以这里统一按工单段生成，框架保存时再把运行范围剥掉。
 */
export function defaultSegments(categories: MixcutCategoryOut[]): MixcutOrderSegment[] {
  const usable = categories.filter((category) => category.assetCount > 0);
  const categoryIds =
    usable.length === 0
      ? [categories[0]?.id ?? '']
      : usable.length === 1
        ? [usable[0].id]
        : [usable[0].id, usable[usable.length - 1].id];
  return categoryIds.map((categoryId, index) => ({
    key: `s_${index + 1}`,
    categoryId,
    tagIds: [],
    folderIds: [],
  }));
}

export function defaultOrderConfig(categories: MixcutCategoryOut[]): MixcutOrderConfig {
  return {
    schemaVersion: 2,
    segments: defaultSegments(categories),
    limits: { assetMaxUsesPerOrder: 1 },
    dedupe: { overlap: 'none', visual: false, voiceover: false },
  };
}

/** 框架不存产品、文件夹与手选例外：只留配方。 */
export function defaultFrameworkConfig(
  categories: MixcutCategoryOut[],
): MixcutFrameworkConfig {
  return {
    schemaVersion: 2,
    segments: defaultSegments(categories).map(({ key, categoryId, tagIds }) => ({
      key,
      categoryId,
      tagIds,
    })),
    limits: { assetMaxUsesPerOrder: 1 },
    dedupe: { overlap: 'none', visual: false, voiceover: false },
  };
}

/** 配方 → 工单配置：只补空的运行范围（文件夹），不改类别/标签/上限。 */
export function asOrderConfig(config: MixcutFrameworkConfig): MixcutOrderConfig {
  return {
    schemaVersion: 2,
    segments: config.segments.map((segment) => ({
      key: segment.key,
      categoryId: segment.categoryId,
      tagIds: [...(segment.tagIds ?? [])],
      ...(segment.clipDurationSec == null
        ? {}
        : { clipDurationSec: segment.clipDurationSec }),
      ...(segment.speed == null || segment.speed === 1 ? {} : { speed: segment.speed }),
      ...(segment.volume == null || segment.volume === 1
        ? {}
        : { volume: segment.volume }),
      ...(segment.transition && segment.transition !== 'none'
        ? { transition: segment.transition }
        : {}),
      folderIds: [],
    })),
    limits: config.limits,
    settings: config.settings,
    ...(config.dedupe ? { dedupe: config.dedupe } : {}),
  };
}

/** 工单配置 → 配方：保存为框架时剥掉工单级运行范围。 */
export function asFrameworkConfig(config: MixcutOrderConfig): MixcutFrameworkConfig {
  return {
    schemaVersion: 2,
    segments: config.segments.map(
      ({ key, categoryId, tagIds, clipDurationSec, speed, volume, transition }) => ({
        key,
        categoryId,
        tagIds: [...(tagIds ?? [])],
        ...(clipDurationSec == null ? {} : { clipDurationSec }),
        ...(speed == null || speed === 1 ? {} : { speed }),
        ...(volume == null || volume === 1 ? {} : { volume }),
        ...(transition && transition !== 'none' ? { transition } : {}),
      }),
    ),
    limits: config.limits,
    settings: config.settings,
    ...(config.dedupe ? { dedupe: config.dedupe } : {}),
  };
}
