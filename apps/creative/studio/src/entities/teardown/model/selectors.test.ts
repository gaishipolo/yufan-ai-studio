import { describe, expect, it } from 'vitest';
import type { Competitor, CreativeItemView, Product } from './types';
import {
  EMPTY_LIBRARY_FILTER,
  compareGroups,
  filterCreativeItems,
  sortCreativeItems,
} from './selectors';

function item(over: Partial<CreativeItemView>): CreativeItemView {
  return {
    id: 'i',
    title: '视频',
    origin: 'upload',
    sourceLabel: '上传',
    sourceUrl: '',
    keyword: '',
    platform: '',
    authorName: '',
    sourceMeta: {},
    durationSec: 10,
    shotCount: 1,
    wordCount: 0,
    rhythmAvgSec: 0,
    rhythmLabel: '',
    coverSeed: '',
    productId: null,
    ownershipKind: '',
    competitorId: null,
    competitorName: '未归属',
    status: 'completed',
    importError: '',
    createdAt: '',
    language: '',
    translated: false,
    latestReportId: null,
    reportCount: 0,
    latestReportStatus: null,
    tags: { form: [], technique: [], custom: [] },
    structureFormula: '',
    ...over,
  };
}

const PRODUCTS: Product[] = [{ id: 'p1', name: '夜钓灯', note: '' }];
const COMPETITORS: Competitor[] = [
  { id: 'c1', name: '竞品甲', status: 'active', shopAccount: '', douyinUrl: '', note: '' },
];

describe('创意库选择器（Phase 5）', () => {
  it('compareGroups：按产品分组统计视频数、平均时长与常见开场', () => {
    const items = [
      item({ id: 'a', productId: 'p1', durationSec: 10, openingPattern: '痛点开场 → 产品展示' }),
      item({ id: 'b', productId: 'p1', durationSec: 20, openingPattern: '痛点开场 → 产品展示' }),
      item({ id: 'c', productId: null, durationSec: 15, openingPattern: '价格 → 产品展示' }),
    ];
    const groups = compareGroups(items, 'product', PRODUCTS, COMPETITORS);
    expect(groups.map((g) => g.label)).toEqual(['夜钓灯', '未标产品']);
    expect(groups[0]).toMatchObject({ count: 2, avgDuration: 15 });
    expect(groups[0].openings).toEqual([{ label: '痛点开场 → 产品展示', count: 2 }]);
    expect(groups[1]).toMatchObject({ count: 1, avgDuration: 15 });
    expect(groups[1].openings).toEqual([{ label: '价格 → 产品展示', count: 1 }]);
  });

  it('compareGroups：按归属与竞品分组', () => {
    const items = [
      item({ id: 'a', ownershipKind: 'self', competitorName: '我方', durationSec: 8 }),
      item({
        id: 'b',
        ownershipKind: 'competitor',
        competitorId: 'c1',
        competitorName: '竞品甲',
        durationSec: 12,
      }),
      item({ id: 'c', ownershipKind: '', competitorName: '未归属', durationSec: 10 }),
    ];
    const own = compareGroups(items, 'ownership', PRODUCTS, COMPETITORS);
    expect(Object.fromEntries(own.map((g) => [g.label, g.count]))).toEqual({
      我方: 1,
      竞品: 1,
      未归属: 1,
    });
    const comp = compareGroups(items, 'competitor', PRODUCTS, COMPETITORS);
    expect(Object.fromEntries(comp.map((g) => [g.label, g.count]))).toEqual({
      我方: 1,
      竞品甲: 1,
      未归属: 1,
    });
  });

  it('sortCreativeItems：消耗 / ROI 从高到低，没数据的排最后', () => {
    const items = [
      item({ id: 'a', cost: 100, roi: 2.5 }),
      item({ id: 'b', cost: null, roi: null }),
      item({ id: 'c', cost: 300, roi: 0.8 }),
    ];
    expect(sortCreativeItems(items, 'default').map((i) => i.id)).toEqual(['a', 'b', 'c']);
    expect(sortCreativeItems(items, 'cost').map((i) => i.id)).toEqual(['c', 'a', 'b']);
    expect(sortCreativeItems(items, 'roi').map((i) => i.id)).toEqual(['a', 'c', 'b']);
  });

  it('manualOnly 只保留有未恢复人工修订的素材', () => {
    const items = [
      item({ id: 'a', manualEdited: true }),
      item({ id: 'b', manualEdited: false }),
      item({ id: 'c' }),
    ];
    const filtered = filterCreativeItems(items, { ...EMPTY_LIBRARY_FILTER, manualOnly: true });
    expect(filtered.map((i) => i.id)).toEqual(['a']);
  });
});
