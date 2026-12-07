import { DEFAULT_PRODUCT, PRODUCTS, type ProductId } from '@/shared/config/products';
import type { NavGroup, ResolvedRoute } from './types';

/** 侧栏只取当前产品的导航；空分组直接丢掉，避免留下一个点了没反应的标题。 */
export function navGroupsForProduct(
  navGroups: NavGroup[],
  product: ProductId,
): NavGroup[] {
  return navGroups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => item.product === product),
    }))
    .filter((group) => group.items.length > 0);
}

/** 当前 URL 属于哪个产品：取最长命中的路由，嵌套详情页也跟着父路由走。 */
export function productForPath(
  routes: ResolvedRoute[],
  pathname: string,
): ProductId {
  let matched: ResolvedRoute | undefined;
  for (const route of routes) {
    if (pathname === route.path || pathname.startsWith(`${route.path}/`)) {
      if (!matched || route.path.length > matched.path.length) matched = route;
    }
  }
  return matched?.product ?? DEFAULT_PRODUCT;
}

export function productDef(id: ProductId) {
  return PRODUCTS.find((product) => product.id === id);
}