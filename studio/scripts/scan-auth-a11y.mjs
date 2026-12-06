#!/usr/bin/env node
/**
 * 登录后页面的 a11y 扫描（axe）。
 *
 * 为什么自己写：插件的 accessibility-review 脚本**不支持登录步骤** ——
 * 它直接 goto 页面 URL，登录后的页面会跳回 /login，扫到的其实是登录页
 * （插件自己的 design.qa.yaml 注释也写了这件事）。仓库里已有的
 * capture-auth-qa.mjs 只截图，不扫无障碍。
 *
 * 这里复用插件缓存里的 Playwright 与 axe-core，登录用演示账号：
 *   DESIGN_PLUGIN_ROOT=... QA_USERNAME=... QA_PASSWORD=... npm run qa:auth:a11y
 *
 * 结果写到 .design-qa/reports/a11y-auth.json（本地，不入库）。
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';

const pluginRoot = process.env.DESIGN_PLUGIN_ROOT;
if (!pluginRoot) {
  console.error('缺少 DESIGN_PLUGIN_ROOT（指向 design-review 插件目录）');
  process.exit(2);
}
const pluginRequire = createRequire(path.join(pluginRoot, 'package.json'));
const { chromium } = pluginRequire('@playwright/test');
const AxeBuilder = pluginRequire('@axe-core/playwright').default;
const YAML = pluginRequire('yaml');

const username = process.env.QA_USERNAME;
const password = process.env.QA_PASSWORD;
if (!username || !password) {
  console.error('缺少 QA_USERNAME / QA_PASSWORD');
  process.exit(2);
}

const configPath = path.resolve(process.cwd(), process.argv[2] || 'design.qa.auth.yaml');
const config = YAML.parse(await fs.readFile(configPath, 'utf8'));
const baseUrl = (process.env.QA_BASE_URL || config.project?.baseUrl || 'http://127.0.0.1:5173').replace(/\/$/, '');
const outputDir = path.resolve(path.dirname(configPath), config.project?.outputDir || '.design-qa');
await fs.mkdir(path.join(outputDir, 'reports'), { recursive: true });

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();

await page.goto(baseUrl + '/login', { waitUntil: 'domcontentloaded' });
await page.getByLabel(/用户名/).fill(username);
await page.getByLabel(/密码/).fill(password);
await page.getByRole('button', { name: '登录' }).click();
await page.waitForSelector('#main', { timeout: 20000 });

const screens = [];
for (const screen of config.screens || []) {
  const app = screen.app || {};
  const viewport = app.viewport || { width: 1440, height: 900 };
  const route = app.url || '/';
  await page.setViewportSize(viewport);
  await page.goto(baseUrl + route, { waitUntil: 'domcontentloaded' });
  if (app.waitForSelector) {
    await page.waitForSelector(app.waitForSelector, { timeout: app.waitForSelectorTimeoutMs || 15000 });
  }
  await page.waitForTimeout(app.settleMs || 2200);

  const builder = new AxeBuilder({ page });
  for (const selector of config.a11y?.excludeSelectors || []) {
    builder.exclude(selector);
  }
  const result = await builder.analyze();
  const violations = result.violations.map(v => ({
    id: v.id,
    impact: v.impact,
    help: v.help,
    nodes: v.nodes.map(n => ({
      target: n.target,
      summary: String(n.failureSummary || '').split('\n').slice(0, 2).join(' '),
    })),
  }));
  screens.push({
    name: screen.name,
    route,
    viewport: viewport.width + 'x' + viewport.height,
    url: baseUrl + route,
    violations,
  });
  console.log('scanned', screen.name, '->', violations.length, 'violations');
}

await browser.close();

const report = { generatedAt: new Date().toISOString(), screens };
const reportPath = path.join(outputDir, 'reports', 'a11y-auth.json');
await fs.writeFile(reportPath, JSON.stringify(report, null, 2) + '\n', 'utf8');
console.log(JSON.stringify({ reportPath, screens: screens.length }, null, 2));