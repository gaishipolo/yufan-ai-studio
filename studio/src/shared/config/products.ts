import { HOME_PATH } from './app';

/** 产品切换里的一个产品。每个产品应用自己声明产品清单（不再在公共层写死）。 */
export type ProductId = string;

export interface ProductDef {
  id: ProductId;
  label: string;
  /** 切到这个产品时优先落到的页面；没有权限时由 firstAccessiblePath 改道。 */
  home: string;
  order: number;
  /** 顶栏品牌副标题（如「智能混剪工作台」）。缺省用全局 APP_NAME。 */
  title?: string;
}

/** 缺省产品（公共层单测/骨架默认）：只有 AI 工作台。产品应用会传入自己的清单。 */
export const DEFAULT_PRODUCT: ProductId = 'ai';

export const DEFAULT_PRODUCTS: readonly ProductDef[] = [
  { id: 'ai', label: 'AI 工作台', home: HOME_PATH, order: 1 },
];
