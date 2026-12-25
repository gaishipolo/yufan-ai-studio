import type { Competitor, CreativeItemView, Product, TagGroupWithTags } from './types';

export interface LibraryFilter {
  productIds: string[];
  competitorIds: string[];
  ownership: 'all' | 'self' | 'competitor';
  origin: string;
  /** 归属用户：'me' = 当前登录用户，'all' = 全部用户，其他值 = 指定用户 id */
  owner: string;
  formTags: string[];
  techniqueTags: string[];
  customTags: string[];
  /** 只看有人工修订记录的素材 */
  manualOnly: boolean;
}

export const EMPTY_LIBRARY_FILTER: LibraryFilter = {
  productIds: [],
  competitorIds: [],
  ownership: 'all',
  origin: 'all',
  owner: 'all',
  formTags: [],
  techniqueTags: [],
  customTags: [],
  manualOnly: false,
};

/** 创意库页面初始筛选：归属用户默认只看当前用户。 */
export const DEFAULT_LIBRARY_FILTER: LibraryFilter = {
  ...EMPTY_LIBRARY_FILTER,
  owner: 'me',
};

export type FacetKey = 'productIds' | 'competitorIds' | 'ownership' | 'origin' | 'owner' | 'formTags' | 'techniqueTags' | 'customTags';

/** 某条创意是否命中归属用户筛选（'me' 用 currentUserId 解析；历史空 ownerId 只在「全部用户」里出现）。 */
export function matchesOwner(item: CreativeItemView, owner: string, currentUserId?: string): boolean {
  if (!owner || owner === 'all') return true;
  const target = owner === 'me' ? currentUserId ?? '' : owner;
  return Boolean(target) && item.ownerId === target;
}

function matchExcept(
  item: CreativeItemView,
  f: LibraryFilter,
  skip: FacetKey | null,
  currentUserId?: string,
): boolean {
  if (skip !== 'owner' && !matchesOwner(item, f.owner, currentUserId)) return false;
  if (skip !== 'productIds' && f.productIds.length) {
    const key = item.productId ?? '__none__';
    if (!f.productIds.includes(key)) return false;
  }
  if (skip !== 'competitorIds' && f.competitorIds.length) {
    const key = item.ownershipKind === 'competitor' ? item.competitorId ?? '__none__' : '__none__';
    if (!f.competitorIds.includes(key)) return false;
  }
  if (skip !== 'ownership' && f.ownership !== 'all') {
    if (f.ownership === 'self' && item.ownershipKind !== 'self') return false;
    if (f.ownership === 'competitor' && item.ownershipKind !== 'competitor') return false;
  }
  if (skip !== 'origin' && f.origin !== 'all' && item.sourceLabel !== f.origin) return false;
  if (skip !== 'formTags' && f.formTags.length && !f.formTags.some((t) => item.tags.form.includes(t))) return false;
  if (skip !== 'techniqueTags' && f.techniqueTags.length && !f.techniqueTags.some((t) => item.tags.technique.includes(t))) return false;
  if (skip !== 'customTags' && f.customTags.length && !f.customTags.some((t) => item.tags.custom.includes(t))) return false;
  if (f.manualOnly && !item.manualEdited) return false;
  return true;
}

export function filterCreativeItems(
  items: CreativeItemView[],
  f: LibraryFilter,
  currentUserId?: string,
): CreativeItemView[] {
  return items.filter((item) => matchExcept(item, f, null, currentUserId));
}

export interface LibraryFacets {
  total: number;
  product: Record<string, number>;
  competitor: Record<string, number>;
  form: Record<string, number>;
  technique: Record<string, number>;
  custom: Record<string, number>;
}

function bump(map: Record<string, number>, key: string): void {
  map[key] = (map[key] ?? 0) + 1;
}

export function computeFacets(
  items: CreativeItemView[],
  f: LibraryFilter,
  currentUserId?: string,
): LibraryFacets {
  const facets: LibraryFacets = { total: 0, product: {}, competitor: {}, form: {}, technique: {}, custom: {} };
  const productBase = items.filter((i) => matchExcept(i, f, 'productIds', currentUserId));
  productBase.forEach((i) => bump(facets.product, i.productId ?? '__none__'));
  const compBase = items.filter((i) => matchExcept(i, f, 'competitorIds', currentUserId));
  compBase.forEach((i) =>
    bump(facets.competitor, i.ownershipKind === 'competitor' ? i.competitorId ?? '__none__' : '__none__'),
  );
  const formBase = items.filter((i) => matchExcept(i, f, 'formTags', currentUserId));
  formBase.forEach((i) => i.tags.form.forEach((t) => bump(facets.form, t)));
  const techBase = items.filter((i) => matchExcept(i, f, 'techniqueTags', currentUserId));
  techBase.forEach((i) => i.tags.technique.forEach((t) => bump(facets.technique, t)));
  const customBase = items.filter((i) => matchExcept(i, f, 'customTags', currentUserId));
  customBase.forEach((i) => i.tags.custom.forEach((t) => bump(facets.custom, t)));
  facets.total = items.filter((i) => matchExcept(i, f, null, currentUserId)).length;
  return facets;
}

export function techniqueTagNames(groups: TagGroupWithTags[]): string[] {
  return groups.filter((g) => ['g-tech-open', 'g-tech-mid', 'g-tech-end'].includes(g.id)).flatMap((g) => g.tags.map((t) => t.name));
}

export const ORIGIN_OPTIONS = [
  { value: 'all', label: '全部来源' },
  { value: '有米云·同行', label: '有米云·同行' },
  { value: '有米云·赛道', label: '有米云·赛道' },
  { value: '有米云·关键词', label: '有米云·关键词' },
  { value: '上传', label: '上传' },
  { value: '链接', label: '链接' },
  { value: '浏览器采集', label: '浏览器采集' },
];

/** 链接登记 / 浏览器采集还没拿到视频文件的条目：展示为「待补片」，不允许直接拆解。 */
export function awaitsCreativeSource(
  item: Pick<CreativeItemView, 'origin' | 'importStatus'>,
): boolean {
  return (item.origin === 'link' || item.origin === 'extension') && item.importStatus === 'pending';
}

/** 链接条目后台自动下载状态：queued / downloading / failed / done（空 = 旧数据或浏览器采集） */
export type CreativeDownloadState = '' | 'queued' | 'downloading' | 'failed' | 'done';

export function creativeDownloadState(
  item: Pick<CreativeItemView, 'sourceMeta'>,
): CreativeDownloadState {
  const value = item.sourceMeta?.download ?? '';
  return value === 'queued' || value === 'downloading' || value === 'failed' || value === 'done'
    ? value
    : '';
}

export const OWNERSHIP_OPTIONS = [
  { value: 'all', label: '全部归属' },
  { value: 'self', label: '我方' },
  { value: 'competitor', label: '竞品' },
];

export type LibrarySort = 'default' | 'cost' | 'roi';

/** 库内排序：默认保持接口顺序；消耗 / ROI 从高到低，没数据的排最后 */
export function sortCreativeItems(items: CreativeItemView[], sort: LibrarySort): CreativeItemView[] {
  if (sort === 'default') return items;
  const value = (item: CreativeItemView) => (sort === 'cost' ? item.cost : item.roi);
  return [...items].sort((a, b) => {
    const av = value(a);
    const bv = value(b);
    const aMissing = av === null || av === undefined;
    const bMissing = bv === null || bv === undefined;
    if (aMissing && bMissing) return 0;
    if (aMissing) return 1;
    if (bMissing) return -1;
    return bv - av;
  });
}

export type CompareDimension = 'product' | 'ownership' | 'competitor';

export interface CompareOpening {
  label: string;
  count: number;
}

export interface CompareGroup {
  key: string;
  label: string;
  count: number;
  avgDuration: number;
  openings: CompareOpening[];
}

/** 对比面板分组统计：视频数 / 平均时长 / 常见开场（前两段）及条数 */
export function compareGroups(
  items: CreativeItemView[],
  dimension: CompareDimension,
  products: Pick<Product, 'id' | 'name'>[],
  competitors: Pick<Competitor, 'id' | 'name'>[],
): CompareGroup[] {
  const productName = new Map(products.map((p) => [p.id, p.name]));
  const competitorName = new Map(competitors.map((c) => [c.id, c.name]));
  const groups = new Map<
    string,
    { label: string; count: number; totalDuration: number; openings: Map<string, number> }
  >();
  for (const item of items) {
    let key = '__none__';
    let label = '未归属';
    if (dimension === 'product') {
      key = item.productId ?? '__none__';
      label = (item.productId && productName.get(item.productId)) || '未标产品';
    } else if (dimension === 'ownership') {
      key = item.ownershipKind || '__none__';
      label = item.ownershipKind === 'self' ? '我方' : item.ownershipKind === 'competitor' ? '竞品' : '未归属';
    } else if (item.ownershipKind === 'self') {
      key = '__self__';
      label = '我方';
    } else if (item.ownershipKind === 'competitor') {
      key = item.competitorId ?? '__none__';
      label = (item.competitorId && competitorName.get(item.competitorId)) || item.competitorName || '未归属';
    } else {
      key = '__none__';
      label = '未归属';
    }
    let bucket = groups.get(key);
    if (!bucket) {
      bucket = { label, count: 0, totalDuration: 0, openings: new Map() };
      groups.set(key, bucket);
    }
    bucket.count += 1;
    bucket.totalDuration += Number(item.durationSec) || 0;
    const opening = (item.openingPattern ?? '').trim();
    if (opening) bucket.openings.set(opening, (bucket.openings.get(opening) ?? 0) + 1);
  }
  return [...groups.entries()]
    .map(([key, g]) => ({
      key,
      label: g.label,
      count: g.count,
      avgDuration: g.count > 0 ? Math.round((g.totalDuration / g.count) * 10) / 10 : 0,
      openings: [...g.openings.entries()]
        .map(([label, count]) => ({ label, count }))
        .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, 'zh')),
    }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, 'zh'));
}
