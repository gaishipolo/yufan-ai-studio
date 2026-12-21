/* 从真实注册表生成路由清单文档（工作台 docs/ROUTES.md；创意 docs/ROUTES_CREATIVE.md）。
 *
 * 用 Vite 的 SSR 加载器执行产品应用的 `src/registry.ts`，让 `import.meta.glob`
 * 自己发现模块——不用正则去"猜" module.ts 的内容，也不新增依赖。
 *
 *   node studio/scripts/gen-routes.mjs [--app=workbench|creative] [--check]
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '../..');
const argApp = (process.argv.find((arg) => arg.startsWith('--app=')) ?? '--app=workbench').split('=')[1];
const appRoot = resolve(repoRoot, 'apps', argApp, 'studio');
const docName = argApp === 'workbench' ? 'ROUTES.md' : `ROUTES_${argApp.toUpperCase()}.md`;
const target = resolve(repoRoot, 'docs', docName);
const check = process.argv.includes('--check');

const server = await createServer({
  root: appRoot,
  appType: 'custom',
  logLevel: 'error',
  server: { middlewareMode: true },
});

try {
  const { appRegistry } = await server.ssrLoadModule('/src/registry.ts');
  const { renderRoutes } = await server.ssrLoadModule(
    resolve(repoRoot, 'studio/src/shared/registry/render-routes.ts'),
  );
  const content = renderRoutes(appRegistry);

  if (check) {
    let onDisk = '';
    try {
      onDisk = readFileSync(target, 'utf8');
    } catch {
      onDisk = '';
    }
    if (onDisk !== content) {
      console.error(`${docName} 与注册表不一致 —— 运行 \`npm run gen:routes\``);
      process.exitCode = 1;
    } else {
      console.log(`${docName} 已同步（${appRegistry.routes.length} 条路由）`);
    }
  } else {
    writeFileSync(target, content, 'utf8');
    console.log(`已生成 ${target}（${appRegistry.routes.length} 条路由 / ${appRegistry.modules.length} 个模块）`);
  }
} finally {
  await server.close();
}
