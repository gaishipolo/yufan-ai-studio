import type { MixcutCategoryOut, MixcutFrameworkConfig } from '@/shared/api/schema';

export function defaultConfig(categories: MixcutCategoryOut[]): MixcutFrameworkConfig {
  return {
    schemaVersion: 1,
    segments: [
      {
        key: 's_1',
        categoryId: categories[0]?.id ?? '',
        mode: 'auto',
        tagIds: [],
        assetIds: [],
      },
      {
        key: 's_2',
        categoryId: categories[categories.length - 1]?.id ?? '',
        mode: 'auto',
        tagIds: [],
        assetIds: [],
      },
    ],
    limits: { assetMaxUsesPerOrder: 1 },
  };
}
