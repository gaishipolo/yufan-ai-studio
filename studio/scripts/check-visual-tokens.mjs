/* 视觉令牌守卫：圆角不许写死，内容类徽章不许用蓝色。
 *
 *   node scripts/check-visual-tokens.mjs
 *
 * 从哪个目录跑都一样：扫描根按脚本自身位置解析，不看 cwd。
 *
 * ## 为什么要有这条守卫
 *
 * 圆角写死成 `rounded-[9px]` 的时候，没人知道那个 9 是「比控件大一点、
 * 比卡片小一点」还是随手打的 —— 于是同一个界面里出现了 5、7、9、10、14
 * 五种圆角，而每一处单独看都说得过去。这就是「约定写在注释里但没有机制
 * 执行」的典型样子：规范里写着「圆角从 token 取」，代码里却一片随手值。
 *
 * ## 两条规矩
 *
 * 1. **圆角只能来自刻度**：类名走 tailwind.config.js 的圆角刻度，
 *    CSS 里写 `border-radius` 也只能落在同一套刻度上（滚动条那两处
 *    以前是裸的 8px / 999px，肉眼看不见，但规矩是「不许出现刻度外的值」）。
 *
 * 2. **颜色预算**：近黑 = 行动 · 蓝 = 选中/身份标记 · 青 = 在飞 · 红 = 失败，
 *    其余（模型名、类型、版本号、计数）一律中性。内容类徽章写成
 *    `<Chip tone="primary">` 就是违反预算 —— 一屏四张卡就有四块蓝底，
 *    真正该被看见的「生成中」反而被淹了。蓝色徽章只留给身份标记
 *    （比如「我」），并且必须登记在下面的白名单里。
 *
 * ## 扫描方式：整文件，不是逐行
 *
 * 逐行扫描有两个盲区，都真实发生过：
 *   - `<Chip key={kind} tone="primary">` —— `tone` 不是第一个属性就漏；
 *   - `<Chip\n  tone="primary"\n>` —— 属性换行就漏。
 * 所以这里对**整个文件**跑正则，再按匹配位置换算行号。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join, relative, resolve } from 'node:path';

/* 路径按脚本自身位置解析，不看当前工作目录 ——
   在仓库根跑 `node studio/scripts/check-visual-tokens.mjs` 与在 studio/ 下跑
   是同一件事。以前这里取 process.cwd()，换个目录就 ENOENT 崩掉，
   看起来像「守卫没跑」；另一套 design-qa 插件更糟：换个目录会扫到 0 个文件
   然后报绿。 */
const studioRoot = fileURLToPath(new URL('..', import.meta.url));
const root = resolve(studioRoot, 'src');
const SCAN_EXT = new Set(['.ts', '.tsx', '.css']);
const SKIP_DIR = new Set(['node_modules', 'dist', 'coverage']);
/* 测试文件不定义产品 UI：它们可能故意写出旧类名做断言。 */
const SKIP_FILE = /\.(?:test|spec)\.[tj]sx?$/;

/* 主题文件与产品固定色板允许出现裸色值：前者定义 token，后者是有意为之的
   六套封面兜底渐变（未进 token 体系，作为例外登记在这里）。 */
const RAW_COLOR_ALLOWLIST = new Set([
  'src/index.css',
  'src/shared/lib/gradient.ts',
]);

/* 圆角刻度（与 tailwind.config.js 的 borderRadius 保持一致）：
   0 / 6(xs) / 8(sm) / 10(md) / 12(lg) / 14(xl) / 16(card/2xl) / 20(panel/3xl) / 32(hero) / 999(pill) / 9999(full) */
const RADIUS_SCALE = new Set([0, 2, 3, 4, 6, 8, 10, 12, 14, 16, 20, 24, 32, 999, 9999]);

/* 蓝色徽章的白名单：只放「身份标记」—— 蓝色徽章唯一合理的用途。
   新增前先问：它表示「这是谁/这是我的」，还是「这是内容」？
   后者一律用中性 chip。 */
const CHIP_BLUE_ALLOWLIST = ['src/pages/user-access/UsersSection.tsx'];

const RULES = [
  {
    label: '写死的圆角',
    pattern: /rounded-\[(\d+(?:\.\d+)?(?:px|rem|em|%))\]/g,
    hint: '圆角取自 tailwind.config.js 的刻度：rounded-xs / sm / md / lg / xl / 2xl / card / panel / hero / pill / full',
  },
  {
    label: '内容类徽章用了强调色',
    /* `<Chip` 后面允许有别的属性，也允许换行 —— 只匹配「属性名叫 tone
       且值是 primary」这一件事，不关心它排第几个。 */
    pattern: /<Chip\b[^>]*\btone="primary"/g,
    hint: '内容（模型名、类型、版本、计数）用中性 <Chip>；墨色与朱红只留给行动、选中与状态，且必须登记在守卫白名单里',
    allowlist: CHIP_BLUE_ALLOWLIST,
  },
  {
    label: 'CSS 里的裸圆角',
    pattern: /border-radius:\s*(\d+(?:\.\d+)?)px/g,
    hint: 'CSS 里的 border-radius 也要落在刻度上（4/6/8/12/16/20/24/32/999）',
    /* 值在刻度上就放过 —— 8px 是 rounded-lg、999px 是 pill，都合法 */
    validate: (match) => !RADIUS_SCALE.has(Number(match[1])),
  },
  {
    label: '裸十六进制颜色',
    pattern: /(?:^|[^\w])#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})(?![\w])/g,
    hint: '颜色取 tailwind.config.js 的 token；主题文件与封面兜底色板已登记在脚本 allowlist',
    allowlist: [...RAW_COLOR_ALLOWLIST],
  },
  {
    label: '任意 z-index',
    pattern: /\bz-\[[^\]]+\]/g,
    hint: '层级取自 token：z-media / z-overlay / z-drawer / z-popover / z-toast',
  },
  {
    label: '任意字号',
    pattern: /\btext-\[[^\]]+\]/g,
    hint: '字号取自刻度：micro / meta / xs / body / lead / title / display / h1 / stat / hero',
  },
  {
    label: '任意阴影',
    pattern: /\bshadow-\[[^\]]+\]/g,
    hint: '阴影取自 token：card / float / pop / ring / selected / well / thumb / avatar / badge …',
  },
  {
    label: '任意渐变',
    pattern: /\bbg-\[(?:linear|radial|conic)-gradient[^\]]*\]/g,
    hint: '渐变取自 backgroundImage token：cover-shade / login-glow / page-wash …',
  },
  {
    label: '18px 间距又写成任意值',
    pattern: /(?<![\w-])(?:p|px|py|pt|pb|pl|pr|m|mx|my|mt|mb|ml|mr|gap|space-[xy])-\[18px\]/g,
    hint: '18px 已有 spacing token：写 p-4.5 / px-4.5 / py-4.5 …',
  },
  {
    label: '焦点环对比度不足',
    pattern: /(?:focus|focus-visible|focus-within|peer-focus-visible):ring-primary\/(?:10|20|25|30|40|50)\b/g,
    hint: '焦点指示与背景至少 3:1：用 ring-primary/70（墨色 70%）；不要用 /10–/50',
  },
];

const files = [];
(function walk(dir) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (!SKIP_DIR.has(entry)) walk(full);
      continue;
    }
    if (SKIP_FILE.test(entry)) continue;
    if (SCAN_EXT.has(full.slice(full.lastIndexOf('.')))) files.push(full);
  }
})(root);

const offenders = [];
for (const file of files) {
  const source = readFileSync(file, 'utf8');
  const relPath = relative(studioRoot, file).replace(/\\/g, '/');
  for (const rule of RULES) {
    if (rule.allowlist?.includes(relPath)) continue;
    rule.pattern.lastIndex = 0;
    let match = rule.pattern.exec(source);
    while (match) {
      if (!rule.validate || rule.validate(match)) {
        offenders.push({
          file: relPath,
          line: source.slice(0, match.index).split(/\r?\n/).length,
          label: rule.label,
          snippet: match[0].replace(/\s+/g, ' ').trim(),
          hint: rule.hint,
        });
      }
      match = rule.pattern.exec(source);
    }
  }
}

if (offenders.length > 0) {
  console.error('视觉令牌违规：\n');
  for (const item of offenders) {
    console.error(`  ${item.file}:${item.line}  ${item.label}  ${item.snippet}`);
    console.error(`      → ${item.hint}`);
  }
  console.error(`\n共 ${offenders.length} 处。视觉取值必须来自 token；颜色、字号、阴影、层级与 18px 间距不允许任意值。`);
  process.exitCode = 1;
} else {
  console.log(
    `视觉令牌检查通过（${files.length} 个文件：颜色/字号/阴影/层级/18px 间距与圆角均来自 token）`,
  );
}
