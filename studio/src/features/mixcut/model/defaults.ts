import type { MixcutCategoryOut, MixcutFrameworkConfig } from '@/shared/api/schema';

export function defaultConfig(categories: MixcutCategoryOut[]): MixcutFrameworkConfig {
  const usable = categories.filter((category) => category.assetCount > 0);
  const categoryIds =
    usable.length === 0
      ? [categories[0]?.id ?? '']
      : usable.length === 1
        ? [usable[0].id]
        : [usable[0].id, usable[usable.length - 1].id];
  return {
    schemaVersion: 1,
    segments: categoryIds.map((categoryId, index) => ({
      key: `s_${index + 1}`,
      categoryId,
      mode: 'auto',
      tagIds: [],
      assetIds: [],
    })),
    limits: { assetMaxUsesPerOrder: 1 },
  };
}
