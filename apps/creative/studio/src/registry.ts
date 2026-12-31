import { createRegistry } from '@/shared/registry';
import type { AppModule } from '@/shared/registry';
import type { ProductDef } from '@/shared/config/products';
import authModule from '@/modules/auth/module';
import opsModule from '@/modules/ops/module';
import llmModule from '@app/modules/llm/module';
import asrModule from '@/modules/asr/module';
import inboxModule from '@/modules/inbox/module';
import mixcutModule from '@app/modules/mixcut/module';
import teardownModule from '@app/modules/teardown/module';
import yytModule from '@app/modules/yyt/module';

/* ------------------------------------------------------------------
 * 混剪 + 创意拆解产品装配：公共登录/运维/LLM 配置模块 + 本应用的两个模块。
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
  {
    id: 'yyt',
    label: '数据复盘',
    home: '/yyt/analytics',
    order: 4,
    title: '数据复盘',
  },
];

export const appRegistry = createRegistry(
  [
    authModule,
    opsModule,
    llmModule,
    asrModule,
    inboxModule,
    mixcutModule as AppModule,
    teardownModule as AppModule,
    yytModule as AppModule,
  ],
  CREATIVE_PRODUCTS,
);
