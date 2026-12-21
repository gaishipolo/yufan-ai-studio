import { createRegistry } from '@/shared/registry';
import type { AppModule } from '@/shared/registry';
import type { ProductDef } from '@/shared/config/products';
import authModule from '@/modules/auth/module';
import opsModule from '@/modules/ops/module';
import mixcutModule from '@app/modules/mixcut/module';
import teardownModule from '@app/modules/teardown/module';

/* ------------------------------------------------------------------
 * 混剪 + 创意拆解产品装配：只包含公共登录模块与本应用的两个模块。
 * 公共底层（壳、共享组件、公共实体）来自 studio/src（@ 别名）。
 * ------------------------------------------------------------------ */

export const CREATIVE_PRODUCTS: readonly ProductDef[] = [
  { id: 'mixcut', label: '混剪', home: '/mixcut/assets', order: 2, title: '智能混剪工作台' },
  {
    id: 'teardown',
    label: '创意拆解',
    home: '/teardown/library',
    order: 3,
    title: '创意拆解工作台',
  },
];

export const appRegistry = createRegistry(
  [authModule, opsModule, mixcutModule as AppModule, teardownModule as AppModule],
  CREATIVE_PRODUCTS,
);
