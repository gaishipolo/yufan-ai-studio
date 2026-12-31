import { createRegistry } from '@/shared/registry';
import type { AppModule } from '@/shared/registry';
import type { ProductDef } from '@/shared/config/products';
import { HOME_PATH } from '@/shared/config/app';
import authModule from '@/modules/auth/module';
import opsModule from '@/modules/ops/module';
import llmModule from '@/modules/llm/module';
import asrModule from '@/modules/asr/module';
import inboxModule from '@/modules/inbox/module';

/* ------------------------------------------------------------------
 * AI 工作台产品装配：只收集本应用 src/modules 下的模块 + 公共的登录模块。
 * 公共底层（壳、共享组件、公共实体）来自 studio/src（@ 别名）。
 * ------------------------------------------------------------------ */

const discovered = import.meta.glob<{ default: AppModule }>('./modules/*/module.ts', {
  eager: true,
});

const modules = [
  authModule,
  opsModule,
  llmModule,
  asrModule,
  inboxModule,
  ...Object.keys(discovered)
    .sort()
    .map((path) => {
      const mod = discovered[path]?.default;
      if (!mod) {
        throw new Error(`[registry] ${path} 必须 default export defineModule({ ... })`);
      }
      return mod;
    }),
];

export const WORKBENCH_PRODUCTS: readonly ProductDef[] = [
  { id: 'ai', label: 'AI 工作台', home: HOME_PATH, order: 1 },
];

export const appRegistry = createRegistry(modules, WORKBENCH_PRODUCTS);
