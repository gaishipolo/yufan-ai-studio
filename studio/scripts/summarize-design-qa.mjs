#!/usr/bin/env node
/**
 * 把 .design-qa/reports/ 里的扫描结果汇总成一份**入库**的基线摘要。
 *
 * 为什么要有这份摘要：
 *   1. .design-qa/ 整个目录被 studio/.gitignore 忽略 —— 原始报告与截图都不入库，
 *      CI 里根本没有东西可读；
 *   2. 报告与代码会脱节（评审 §6 的原话）。入库一份摘要，门禁就能判
 *      「有没有阻断级违规」「上次扫描是什么时候」「哪一步失败了」。
 *
 * 摘要只记录**结论**，不复制原始报告：原始报告留在本地 .design-qa/ 下。
 *
 *   node scripts/summarize-design-qa.mjs
 */
import fs from 'node:fs/promises';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/**
 * design.qa.yaml 里 screens 段的屏名。
 *
 * 用正则读而不是引 yaml 依赖：仓库没装 yaml，插件的 yaml 又在仓库外 ——
 * 门禁脚本必须只靠仓库里的东西跑得起来。
 * 匹配的是列表项（「- name: xxx」），project.name 没有那个短横线，匹配不到。
 */
function pipelineScreenNames(yamlText) {
  const names = [];
  let inScreens = false;
  for (const line of yamlText.split(/\r?\n/)) {
    if (/^screens:\s*$/.test(line)) {
      inScreens = true;
      continue;
    }
    if (inScreens && /^[a-zA-Z]/.test(line)) break;
    const hit = /^\s*-\s*name:\s*(\S+)\s*$/.exec(line);
    if (inScreens && hit) names.push(hit[1]);
  }
  return names;
}

/* studio 根目录：**必须**用 fileURLToPath —— new URL(...).pathname 是百分号编码的，
   检出路径里只要有空格或非 ASCII 字符（Windows 上很常见），根路径就错，
   读不到基线摘要，门禁会报「没有基线摘要」并退出 1 —— 别人的 npm run verify 平白变红。
   仓库的 D3 已经踩过同一类坑（check-visual-tokens.mjs）。 */
const studioRoot = path.resolve(fileURLToPath(new URL('..', import.meta.url)));
const reportsDir = path.join(studioRoot, process.env.QA_DESIGN_QA_DIR || '.design-qa', 'reports');
const outPath = path.join(studioRoot, '..', 'docs', 'design-qa-baseline.json');

/** axe 的 impact → 本仓库的严重度。critical/serious 拦门禁，其余只记录。 */
const BLOCKING = new Set(['critical', 'serious']);

async function readJson(name) {
  try {
    return JSON.parse(await fs.readFile(path.join(reportsDir, name), 'utf8'));
  } catch {
    return null;
  }
}

function pickViolations(report, scope) {
  const out = [];
  /* 插件的 a11y.json 用 scans（每项有 screen 字段），auth 报告用 screens（name 字段）。
     两种形状都读，否则登录页的违规会被静默丢掉、摘要 falsely 报绿。 */
  for (const screen of report?.screens || report?.scans || []) {
    for (const violation of screen.violations || []) {
      out.push({
        scope,
        screen: screen.name ?? screen.screen ?? 'unknown',
        id: violation.id,
        impact: violation.impact || 'unknown',
        nodes: (violation.nodes || []).length,
      });
    }
  }
  return out;
}

const login = await readJson('a11y.json');
const auth = await readJson('a11y-auth.json');
const run = await readJson('run-design-qa.json');
const visual = await readJson('visual-comparison.json');
/* 登录后那批屏的比对单独存一份：compare-images 每次都写同一个文件名，
   后跑的那次会把前一次盖掉。两份都读，登录页的算门禁、登录后的只记录。 */
const visualAuth = await readJson('visual-comparison-auth.json');

/* 流水线配置里的屏 = 门禁要管的屏（登录页）；其余屏的差异只记录。 */
const pipelineScreens = (() => {
  try {
    return pipelineScreenNames(readFileSync(path.join(studioRoot, 'design.qa.yaml'), 'utf8'));
  } catch {
    console.warn('读不到 design.qa.yaml：视觉比对这一项这次不拦门禁');
    return [];
  }
})();

if (!login && !auth && !run) {
  console.error('没有任何扫描报告：先跑 design-qa 流水线与 qa:auth:a11y');
  process.exit(2);
}

const violations = [
  ...pickViolations(login, 'login'),
  ...pickViolations(auth, 'auth'),
];

const failedSteps = (run?.executions || [])
  .filter(item => !item.ok)
  .map(item => item.label);

/* 视觉比对要单独读：**compare-images 的退出码恒为 0**，
   失败只写在报告的 ok 字段与每屏的 passed 里 —— 只看流水线步骤状态的话，
   「视觉比对失败」会一条不落地漏过去，门禁反而报绿。

   但**只有流水线配置里的屏**（登录页两屏）算门禁：登录页是静态的，比得动。
   登录后的页面数据每天都在变（mock 任务流、模板列表），仓库自己的注释也写着
   「这些页面数据每天变化，暂不做自动 diff」—— 把它们也当门禁，
   每天都会因为数据变了而红，红的却不是代码问题。那些屏的差异只记录、不拦。 */
const unstableComparisons = [];
for (const comparison of [...(visual?.comparisons || []), ...(visualAuth?.comparisons || [])]) {
  if (comparison.passed) continue;
  const ratio = (Number(comparison.diffPixelRatio ?? 0) * 100).toFixed(2);
  const message =
    '视觉比对未过：' + comparison.screen + '（差异 ' + ratio + '%，阈值 ' +
    (Number(comparison.maxDiffPixelRatio ?? 0) * 100).toFixed(2) + '%）';
  if (pipelineScreens.includes(comparison.screen)) failedSteps.push(message);
  else unstableComparisons.push(message);
}

const summary = {
  generatedAt: new Date().toISOString(),
  sources: {
    loginScan: Boolean(login),
    authScan: Boolean(auth),
    pipeline: Boolean(run),
    visualComparison: Boolean(visual),
    visualComparisonAuth: Boolean(visualAuth),
  },
  screens: {
    login: login ? (login.scans || []).length : 0,
    auth: auth ? (auth.screens || []).length : 0,
  },
  violations,
  blockingViolations: violations.filter(item => BLOCKING.has(item.impact)).length,
  failedSteps,
  /* 数据天天变的屏的视觉差异：记录，不拦。 */
  unstableComparisons,
};

await fs.mkdir(path.dirname(outPath), { recursive: true });
await fs.writeFile(outPath, JSON.stringify(summary, null, 2) + '\n', 'utf8');
console.log(
  JSON.stringify(
    { outPath, screens: summary.screens, violations: violations.length, blocking: summary.blockingViolations, failedSteps },
    null,
    2,
  ),
);