#!/usr/bin/env node
/**
 * 设计 QA 门禁：把扫描结论变成会红的检查。
 *
 * 依据是评审 §6：扫描报告与代码会脱节，findings 不会让任何命令变红。
 * 这条脚本把它接上：
 *
 *   1. 基线摘要缺失（docs/design-qa-baseline.json 没入库）→ 红；
 *   2. 基线过期（默认 30 天）→ 红：**报告过期本身就是脱节**；
 *   3. 基线里有阻断级违规（axe critical / serious）→ 红；
 *   4. 基线里有失败的扫描步骤（比如视觉比对）→ 红；
 *   5. 本地有比基线更新的报告且含阻断级违规 → 红（用最新的口径判）。
 *
 * 只判**结论**，不判截图像素：视觉比对由 design-qa 流水线自己判。
 *
 *   node scripts/check-design-qa.mjs
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/* studio 根目录：**必须**用 fileURLToPath —— new URL(...).pathname 是百分号编码的，
   检出路径里只要有空格或非 ASCII 字符（Windows 上很常见），根路径就错，
   读不到基线摘要，门禁会报「没有基线摘要」并退出 1 —— 别人的 npm run verify 平白变红。
   仓库的 D3 已经踩过同一类坑（check-visual-tokens.mjs）。 */
const studioRoot = path.resolve(fileURLToPath(new URL('..', import.meta.url)));
const baselinePath = path.join(studioRoot, '..', 'docs', 'design-qa-baseline.json');
const reportsDir = path.join(studioRoot, process.env.QA_DESIGN_QA_DIR || '.design-qa', 'reports');
const maxAgeDays = Number(process.env.QA_BASELINE_MAX_AGE_DAYS || 30);

/* CI 里（CI=true，或显式 --ci）过期只警告：重扫要仓库外的 design-review 插件、
   演示账号与一台 mock dev server，CI 自己做不到 —— 让主线因为「该去重扫了」
   而红，红的却不是代码问题。违规与失败步骤则任何时候都红。 */
const ciMode = process.argv.includes('--ci') || process.env.CI === 'true';
const expiredFatal = !ciMode && process.env.QA_BASELINE_EXPIRED_FATAL !== '0';
const BLOCKING = new Set(['critical', 'serious']);

const failures = [];
const warnings = [];

async function readJson(file) {
  try {
    return JSON.parse(await fs.readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

const baseline = await readJson(baselinePath);
if (!baseline) {
  failures.push('没有基线摘要 docs/design-qa-baseline.json：先跑 npm run qa:baseline');
} else {
  const ageDays = (Date.now() - Date.parse(baseline.generatedAt)) / 86_400_000;
  if (!Number.isFinite(ageDays)) {
    failures.push('基线摘要的 generatedAt 读不出来：' + baseline.generatedAt);
  } else if (ageDays > maxAgeDays) {
    const message =
      '基线过期：' + Math.round(ageDays) + ' 天前扫的（上限 ' + maxAgeDays + ' 天）。报告与代码已经脱节，重跑登录页的 design-qa 流水线与 npm run qa:auth:a11y，再 npm run qa:baseline';
    if (expiredFatal) failures.push(message);
    else warnings.push(message);
  }
  const blocking = (baseline.violations || []).filter(item => BLOCKING.has(item.impact));
  for (const item of blocking) {
    failures.push(
      '阻断级无障碍违规：' + item.scope + ' / ' + item.screen + ' / ' + item.id + '（' + item.impact + '，' + item.nodes + ' 个节点）',
    );
  }
  for (const label of baseline.failedSteps || []) {
    failures.push('扫描步骤失败：' + label);
  }
}

/* 本地有更新的报告时，用它判（更新 = 更近的一次扫描）。 */
for (const name of ['a11y.json', 'a11y-auth.json']) {
  const report = await readJson(path.join(reportsDir, name));
  if (!report) continue;
  if (baseline && Date.parse(report.generatedAt) <= Date.parse(baseline.generatedAt)) continue;
  for (const screen of report.screens || report.scans || []) {
    for (const violation of screen.violations || []) {
      if (!BLOCKING.has(violation.impact || 'unknown')) continue;
      failures.push(
        '本地新报告有阻断级违规：' + name + ' / ' + (screen.name ?? screen.screen) + ' / ' + violation.id,
      );
    }
  }
}

if (failures.length) {
  console.error('设计 QA 门禁未通过：');
  for (const item of failures) console.error(' - ' + item);
  for (const item of warnings) console.warn(' ! ' + item);
  process.exit(1);
}

for (const item of warnings) console.warn('! ' + item);

console.log(
  '设计 QA 门禁通过' +
    (baseline
      ? '（基线 ' + baseline.generatedAt + '，' + (baseline.violations || []).length + ' 条违规，0 条阻断级）'
      : ''),
);