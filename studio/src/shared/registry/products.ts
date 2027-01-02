import { DEFAULT_PRODUCT, type ProductDef, type ProductId } from '@/shared/config/products';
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

/** 路由模式是否命中当前路径：静态段逐段相等；`:param` 段匹配任意非空段；命中后允许更深的子路径。 */
function routePatternMatches(pathname: string, routePath: string): boolean {
  const clean = pathname.replace(/\/+$/, '') || '/';
  const route = routePath.replace(/\/+$/, '');
  if (!route.includes(':')) {
    return clean === route || clean.startsWith(route + '/');
  }
  const pathSegments = clean.split('/');
  const routeSegments = route.split('/');
  if (pathSegments.length < routeSegments.length) return false;
  for (let index = 0; index < routeSegments.length; index += 1) {
    const expected = routeSegments[index];
    const actual = pathSegments[index];
    if (expected.startsWith(':')) {
      if (!actual) return false;
      continue;
    }
    if (expected !== actual) return false;
  }
  return true;
}

/**
 * 站内相对链接是否命中注册表里的真实路由（支持 ?query / #hash 与 :param）。
 *
 * 用于消息/待办的 linkUrl 跳转：后端可能写入尚未做前端页面的链接（如
 * 任务单的 /task-orders/{id}），未命中时不应当作可跳转目标。
 */
export function isKnownRoutePath(
  routes: ResolvedRoute[],
  url: string | null | undefined,
): boolean {
  if (!url) return false;
  if (!url.startsWith('/') || url.startsWith('//')) return false;
  const pathname = url.split(/[?#]/)[0] || '/';
  return routes.some((route) => routePatternMatches(pathname, route.path));
}

/** 当前 URL 属于哪个产品：取最长命中的路由，嵌套详情页也跟着父路由走（支持带 :param 的路由）。 */
export function productForPath(
  routes: ResolvedRoute[],
  pathname: string,
  fallback: ProductId = DEFAULT_PRODUCT,
): ProductId {
  let matched: ResolvedRoute | undefined;
  for (const route of routes) {
    if (routePatternMatches(pathname, route.path)) {
      if (!matched || route.path.length > matched.path.length) matched = route;
    }
  }
  return matched?.product ?? fallback;
}

export function productDef(id: ProductId, products: readonly ProductDef[]): ProductDef | undefined {
  return products.find((product) => product.id === id);
}
