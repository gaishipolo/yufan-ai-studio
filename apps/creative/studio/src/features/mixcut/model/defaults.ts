import type {
  MixcutCategoryOut,
  MixcutDedupe,
  MixcutFrameworkConfig,
  MixcutOrderConfig,
  MixcutOrderSegment,
} from '@/shared/api/schema';

type VisualLevel = NonNullable<MixcutDedupe['visualLevel']>;

/**
 * 视觉扰动档位：新字段优先；旧订单只有 `visual` 布尔时按 strongest/none 映射。
 *
 * T1 后端也做同一归一（旧配置缺 visualLevel 且 visual=true → strongest），
 * 这里保证旧订单在 UI 上直接显示正确档位，而不是打开时显示「无」。
 */
export function visualLevelOf(dedupe?: MixcutDedupe): VisualLevel {
  return dedupe?.visualLevel ?? (dedupe?.visual ? 'strongest' : 'none');
}

/**
 * 保存口径：写 `visualLevel`，同时把旧 `visual` / `overlap` 清零。
 *
 * 旧字段仍能解析（兼容旧后端/旧数据），但不再参与交互；新保存一律带显式档位，
 * 避免「visualLevel 缺省 + visual=true」在旧后端被理解成全强度。
 */
export function normalizeDedupe(dedupe?: MixcutDedupe): MixcutDedupe {
  return {
    overlap: 'none',
    visual: false,
    visualLevel: visualLevelOf(dedupe),
    voiceover: dedupe?.voiceover ?? 'off',
  };
}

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
    // 0 = 不限：默认不再把同一素材锁死在 1 次。
    limits: { assetMaxUsesPerOrder: 0 },
    dedupe: normalizeDedupe(),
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
    limits: { assetMaxUsesPerOrder: 0 },
    dedupe: normalizeDedupe(),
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
      ...(segment.visualRequirement ? { visualRequirement: segment.visualRequirement } : {}),
      folderIds: [],
    })),
    limits: config.limits,
    settings: config.settings,
    // 旧框架可能只有 visual/overlap：转换时写成显式档位 + 旧字段清零。
    dedupe: normalizeDedupe(config.dedupe),
  };
}

/** 工单配置 → 配方：保存为框架时剥掉工单级运行范围。 */
export function asFrameworkConfig(config: MixcutOrderConfig): MixcutFrameworkConfig {
  return {
    schemaVersion: 2,
    segments: config.segments.map(
      ({
        key,
        categoryId,
        tagIds,
        clipDurationSec,
        speed,
        volume,
        transition,
        visualRequirement,
      }) => ({
        key,
        categoryId,
        tagIds: [...(tagIds ?? [])],
        ...(clipDurationSec == null ? {} : { clipDurationSec }),
        ...(speed == null || speed === 1 ? {} : { speed }),
        ...(volume == null || volume === 1 ? {} : { volume }),
        ...(transition && transition !== 'none' ? { transition } : {}),
        ...(visualRequirement ? { visualRequirement } : {}),
      }),
    ),
    limits: config.limits,
    settings: config.settings,
    dedupe: normalizeDedupe(config.dedupe),
  };
}
