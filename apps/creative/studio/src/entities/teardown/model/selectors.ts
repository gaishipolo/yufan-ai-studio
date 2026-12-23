import type { CreativeItemView, TagGroupWithTags } from './types';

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

export const OWNERSHIP_OPTIONS = [
  { value: 'all', label: '全部归属' },
  { value: 'self', label: '我方' },
  { value: 'competitor', label: '竞品' },
];
