import '@/mocks/routes';
import { registerMockRoutes } from '@/mocks/registry';
import type { MockRoute } from '@/mocks/kernel';

/* 产品模块的 mock（src/modules/<id>/mock.ts）也由本应用收集注册；
   共享 mocks/routes/index.ts 只看得见公共目录里的模块。 */

const discovered = import.meta.glob<{ routes: MockRoute[] }>('./modules/*/mock.ts', {
  eager: true,
});

Object.keys(discovered)
  .sort()
  .forEach((path) => {
    const file = discovered[path];
    if (file?.routes) registerMockRoutes(file.routes);
  });
