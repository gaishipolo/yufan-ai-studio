import { Clapperboard } from 'lucide-react';
import { defineModule } from '@/shared/registry/define-module';

/** 创意拆解工作台：创意库 / 产品 / 竞品 / 拆片对比 / AI 洞察（占位）+ 详情 / 模板 / 翻拍片单。 */
export default defineModule({
  id: 'teardown',
  title: '创意拆解',
  routes: [
    {
      path: 'teardown/library',
      load: () => import('@/pages/teardown/LibraryPage'),
      permissions: ['page:teardown-library'],
      nav: { label: '创意拆解', icon: Clapperboard, group: '拆解', groupOrder: 11, order: 1 },
    },
    {
      path: 'teardown/products',
      load: () => import('@/pages/teardown/ProductsPage'),
      permissions: ['page:teardown-products'],
    },
    {
      path: 'teardown/competitors',
      load: () => import('@/pages/teardown/CompetitorsPage'),
      permissions: ['page:teardown-competitors'],
    },
    {
      path: 'teardown/compare',
      load: () => import('@/pages/teardown/ComparePage'),
      permissions: ['page:teardown-compare'],
    },
    {
      path: 'teardown/ai-insight',
      load: () => import('@/pages/teardown/InsightPage'),
      permissions: ['page:teardown-ai-insight'],
    },
    {
      path: 'teardown/remake',
      load: () => import('@/pages/teardown/RemakePage'),
      permissions: ['page:teardown-remake'],
    },
    {
      path: 'teardown/templates',
      load: () => import('@/pages/teardown/TemplatesPage'),
      permissions: ['page:teardown-templates'],
    },
    {
      path: 'teardown/items/:itemId',
      load: () => import('@/pages/teardown/ItemDetailPage'),
      permissions: ['page:teardown-library'],
    },
  ],
});
