#!/usr/bin/env node
/**
 * 登录后页面的设计 QA 截图。
 *
 * 插件自带的 capture-ui-screenshot 不支持登录，这里复用插件缓存里的
 * Playwright/YAML 依赖，用 admin 会话把 design.qa.auth.yaml 里的 screens
 * 截到 .design-qa/actual/<name>.png，再用插件的 compare-images 对比 expected。
 *
 *   DESIGN_PLUGIN_ROOT=... QA_USERNAME=admin QA_PASSWORD=... npm run qa:auth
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
const YAML = pluginRequire('yaml');

const username = process.env.QA_USERNAME;
const password = process.env.QA_PASSWORD;
if (!username || !password) {
  console.error('缺少 QA_USERNAME / QA_PASSWORD');
  process.exit(2);
}

const configPath = path.resolve(process.cwd(), process.argv[2] || 'design.qa.auth.yaml');
const config = YAML.parse(await fs.readFile(configPath, 'utf8'));
/* QA_BASE_URL 可覆盖端口：默认的 5173 被别的 dev server 占着时，
   扫描要指向另起的那台（VITE_USE_MOCK=true 的那台）。 */
const baseUrl = (process.env.QA_BASE_URL || config.project?.baseUrl || 'http://127.0.0.1:5173').replace(/\/$/, '');
const outputDir = path.resolve(path.dirname(configPath), config.project?.outputDir || '.design-qa');
const actualDir = path.join(outputDir, 'actual');
await fs.mkdir(actualDir, { recursive: true });

const safeName = (name) => String(name || 'screen').replace(/[^a-zA-Z0-9._-]+/g, '-');

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();

await page.goto(`${baseUrl}/login`, { waitUntil: 'domcontentloaded' });
await page.getByLabel(/用户名/).fill(username);
await page.getByLabel(/密码/).fill(password);
await page.getByRole('button', { name: '登录' }).click();
await page.waitForSelector('#main', { timeout: 20000 });

for (const screen of config.screens || []) {
  const app = screen.app || {};
  const viewport = app.viewport || { width: 1440, height: 900 };
  await page.setViewportSize(viewport);
  await page.goto(`${baseUrl}${app.url || '/'}`, { waitUntil: 'domcontentloaded' });
  if (app.waitForSelector) {
    await page.waitForSelector(app.waitForSelector, { timeout: app.waitForSelectorTimeoutMs || 15000 });
  }
  // 等首屏数据与图片落位；不做 networkidle（实时任务流会一直有请求）。
  await page.waitForTimeout(app.settleMs || 2200);
  const file = path.join(actualDir, `${safeName(screen.name)}.png`);
  await page.screenshot({ path: file, fullPage: Boolean(app.fullPage) });
  console.log('captured', screen.name, '->', file);
}

await browser.close();