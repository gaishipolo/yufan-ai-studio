/* 生成 docs/MOCK_COVERAGE.md —— 只记录覆盖率，不做门禁。
 *
 * 渲染逻辑住在 `studio/src/shared/registry/render-mock-coverage.ts`，
 * 由本脚本与产品应用里的 mock-coverage 守卫测试共用。
 *
 *   node studio/scripts/gen-mock-coverage.mjs [--app=workbench] [--check]
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '../..');
const argApp = (process.argv.find((arg) => arg.startsWith('--app=')) ?? '--app=workbench').split('=')[1];
const appRoot = resolve(repoRoot, 'apps', argApp, 'studio');
const sharedRoot = resolve(repoRoot, 'studio/src');
const docName = argApp === 'workbench' ? 'MOCK_COVERAGE.md' : `MOCK_COVERAGE_${argApp.toUpperCase()}.md`;
const target = resolve(repoRoot, 'docs', docName);
const check = process.argv.includes('--check');

const server = await createServer({
  root: appRoot,
  appType: 'custom',
  logLevel: 'error',
  server: { middlewareMode: true },
});

let content;
try {
  await server.ssrLoadModule('/src/mocks-register.ts');
  const { mockRouteTable } = await server.ssrLoadModule(
    resolve(sharedRoot, 'mocks/registry.ts'),
  );
  const { parseEndpoints, renderMockCoverage } = await server.ssrLoadModule(
    resolve(sharedRoot, 'shared/registry/render-mock-coverage.ts'),
  );

  const endpoints = parseEndpoints(readFileSync(join(sharedRoot, 'shared/api/schema.ts'), 'utf8'));
  const routes = mockRouteTable();
  const modules = readdirSync(join(appRoot, 'src/modules'), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => ({
      id: entry.name,
      hasMock: existsSync(join(appRoot, 'src/modules', entry.name, 'mock.ts')),
    }))
    .sort((a, b) => a.id.localeCompare(b.id));

  content = renderMockCoverage({ endpoints, routes, modules });
} finally {
  await server.close();
}

if (check) {
  const onDisk = existsSync(target) ? readFileSync(target, 'utf8') : '';
  if (onDisk !== content) {
    console.error(`${docName} 与源码不一致 —— 运行 \`npm run gen:mock-coverage\``);
    process.exitCode = 1;
  } else {
    console.log(`${docName} 已同步`);
  }
} else {
  writeFileSync(target, content, 'utf8');
  const summary = content.match(/\*\*(\d+) \/ (\d+)\*\*/);
  const covered = content.match(/判定疑似覆盖 (\d+) 条/);
  console.log(
    `已生成 ${target}（模块 ${summary?.[1] ?? '?'}/${summary?.[2] ?? '?'}，端点疑似覆盖 ${
      covered?.[1] ?? '?'
    }）`,
  );
}
