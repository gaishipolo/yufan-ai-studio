import { HOME_PATH } from './app';

/** 产品切换里的一个产品。新增产品属于骨架改动，需要评审。 */
export type ProductId = string;

export interface ProductDef {
  id: ProductId;
  label: string;
  /** 切到这个产品时优先落到的页面；没有权限时由 firstAccessiblePath 改道。 */
  home: string;
  order: number;
}

export const DEFAULT_PRODUCT: ProductId = 'ai';

export const PRODUCTS: readonly ProductDef[] = [
  { id: 'ai', label: 'AI 工作台', home: HOME_PATH, order: 1 },
  { id: 'mixcut', label: '混剪', home: '/mixcut/assets', order: 2 },
  { id: 'teardown', label: '创意拆解', home: '/teardown/library', order: 3 },
];