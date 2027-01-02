import { Boxes } from 'lucide-react';
import { describe, expect, it } from 'vitest';
import type { Subject } from '@/shared/access/types';
import { createRegistry } from './create-registry';
import { defineModule } from './define-module';
import { firstAccessiblePath } from './first-accessible';
import { isKnownRoutePath, navGroupsForProduct, productForPath } from './products';

const load = () => Promise.resolve({ default: () => null });

const PRODUCTS = [
  { id: 'ai', label: 'AI 工作台', home: '/tasks', order: 1 },
  { id: 'mixcut', label: '混剪', home: '/mixcut/assets', order: 2 },
  { id: 'teardown', label: '创意拆解', home: '/teardown/library', order: 3 },
];

const registry = createRegistry([
  defineModule({
    id: 'task-center',
    routes: [
      {
        path: 'tasks',
        load,
        permissions: ['page:task-center'],
        nav: { label: '任务中心', icon: Boxes, group: 'AI', groupOrder: 1, order: 1 },
      },
    ],
  }),
  defineModule({
    id: 'mixcut',
    product: 'mixcut',
    routes: [
      {
        path: 'mixcut/assets',
        load,
        permissions: ['page:mixcut-assets'],
        nav: { label: '剪辑素材库', icon: Boxes, group: '混剪', groupOrder: 0, order: 1 },
      },
      {
        path: 'mixcut/tasks',
        load,
        permissions: ['page:mixcut-tasks'],
        nav: { label: '任务中心', icon: Boxes, group: '混剪', groupOrder: 0, order: 2 },
      },
    ],
  }),
], PRODUCTS);

const subject = (permissions: string[]): Subject => ({
  id: 'u_test',
  name: '测试',
  roles: [],
  permissions,
});

describe('产品隔离', () => {
  it('侧栏按产品过滤，不把两个产品的入口混在一起', () => {
    expect(navGroupsForProduct(registry.navGroups, 'ai').flatMap((g) => g.items).map((i) => i.label)).toEqual([
      '任务中心',
    ]);
    expect(
      navGroupsForProduct(registry.navGroups, 'mixcut').flatMap((g) => g.items).map((i) => i.label),
    ).toEqual(['剪辑素材库', '任务中心']);
  });

  it('嵌套详情页跟着父路由归到同一产品', () => {
    expect(productForPath(registry.routes, '/mixcut/tasks/ord_1')).toBe('mixcut');
    expect(productForPath(registry.routes, '/tasks/anything')).toBe('ai');
  });

  it('站内链接只命中注册表中的真实路由，忽略查询串/锚点与外部地址', () => {
    expect(isKnownRoutePath(registry.routes, '/tasks')).toBe(true);
    expect(isKnownRoutePath(registry.routes, '/tasks?tab=1')).toBe(true);
    expect(isKnownRoutePath(registry.routes, '/mixcut/tasks#top')).toBe(true);
    expect(isKnownRoutePath(registry.routes, '/task-orders/o_1')).toBe(false);
    expect(isKnownRoutePath(registry.routes, '/teardown/unknown')).toBe(false);
    expect(isKnownRoutePath(registry.routes, 'https://example.com/tasks')).toBe(false);
    expect(isKnownRoutePath(registry.routes, '//evil.example/x')).toBe(false);
    expect(isKnownRoutePath(registry.routes, null)).toBe(false);
    expect(isKnownRoutePath(registry.routes, '')).toBe(false);
  });

  it('带 :param 的路由也能归到所属产品（详情页不回落默认产品）', () => {
    const withDetail = createRegistry([
      defineModule({
        id: 'task-center',
        routes: [
          { path: 'tasks', load, permissions: ['page:task-center'], nav: { label: '任务中心', icon: Boxes, group: 'AI', groupOrder: 1, order: 1 } },
        ],
      }),
      defineModule({
        id: 'teardown',
        product: 'teardown',
        routes: [
          { path: 'teardown/library', load, permissions: ['page:teardown-library'], nav: { label: '创意库', icon: Boxes, group: '创意拆解', groupOrder: 10, order: 1 } },
          { path: 'teardown/products', load, permissions: ['page:teardown-products'], nav: { label: '产品', icon: Boxes, group: '创意拆解', groupOrder: 10, order: 2 } },
          { path: 'teardown/items/:itemId', load, permissions: ['page:teardown-library'] },
          { path: 'teardown/remake', load, permissions: ['page:teardown-remake'] },
        ],
      }),
    ], PRODUCTS);
    expect(productForPath(withDetail.routes, '/teardown/library')).toBe('teardown');
    expect(productForPath(withDetail.routes, '/teardown/items/it-01')).toBe('teardown');
    expect(productForPath(withDetail.routes, '/teardown/items/it-01/report')).toBe('teardown');
    expect(productForPath(withDetail.routes, '/teardown/remake')).toBe('teardown');
    expect(productForPath(withDetail.routes, '/teardown/unknown')).toBe('ai');
    expect(productForPath(withDetail.routes, '/tasks')).toBe('ai');
    expect(navGroupsForProduct(withDetail.navGroups, 'teardown').flatMap((g) => g.items).map((i) => i.label)).toEqual(['创意库', '产品']);
  });

  it('产品切换的落地页只在该产品里找有权限的页面', () => {
    expect(firstAccessiblePath(subject(['page:mixcut-tasks']), registry, 'mixcut')).toBe(
      '/mixcut/tasks',
    );
    expect(firstAccessiblePath(subject(['page:task-center', 'page:mixcut-tasks']), registry, 'mixcut')).toBe(
      '/mixcut/tasks',
    );
  });
});