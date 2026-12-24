#!/usr/bin/env node
/* 构建可安装的扩展目录与 zip：注入部署地址并重写 manifest 的 API host_permissions。
 *
 *   node build.mjs --api-origin http://192.168.77.47:8080 --web-origin http://192.168.77.47:8080
 *   （也可用环境变量 CAPTURE_API_ORIGIN / CAPTURE_WEB_ORIGIN；默认 http://127.0.0.1:8080）
 */
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

const HERE = dirname(fileURLToPath(import.meta.url));

function arg(name, fallback) {
  const index = process.argv.indexOf('--' + name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

function normalizeOrigin(value, label) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(label + ' 不是合法地址：' + value);
  }
  if (!['http:', 'https:'].includes(url.protocol) || url.pathname !== '/' || url.search || url.hash) {
    throw new Error(label + ' 需为无路径的 http(s) 地址，例如 http://192.168.77.47:8080');
  }
  return url.origin;
}

const apiOrigin = normalizeOrigin(
  arg('api-origin', process.env.CAPTURE_API_ORIGIN || 'http://127.0.0.1:8080'),
  '--api-origin',
);
const webOrigin = normalizeOrigin(
  arg('web-origin', process.env.CAPTURE_WEB_ORIGIN || apiOrigin),
  '--web-origin',
);
const outDir = resolve(arg('out', join(HERE, 'dist')));
const distDir = join(outDir, 'capture-extension');
const zipPath = join(outDir, 'capture-extension.zip');

rmSync(distDir, { recursive: true, force: true });
mkdirSync(distDir, { recursive: true });

const FILES = [
  'background.js',
  'core.js',
  'hook.js',
  'content.js',
  'detail.js',
  'upload.js',
  'capture.html',
  'capture.css',
  'capture.js',
  'batches.html',
  'batches.css',
  'batches.js',
];
for (const name of FILES) cpSync(join(HERE, name), join(distDir, name));

const manifest = JSON.parse(readFileSync(join(HERE, 'manifest.json'), 'utf8'));
const localDefaults = new Set(['http://127.0.0.1:8080/*', 'http://localhost:8080/*']);
manifest.host_permissions = [
  ...new Set([...manifest.host_permissions.filter((item) => !localDefaults.has(item)), apiOrigin + '/*']),
];
writeFileSync(join(distDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
writeFileSync(
  join(distDir, 'config.js'),
  'globalThis.CREATIVE_CAPTURE_CONFIG = ' +
    JSON.stringify({ apiOrigin, webOrigin }, null, 2) +
    ';\n',
);

rmSync(zipPath, { force: true });
let zipped = false;
if (process.platform === 'win32') {
  const result = spawnSync(
    'powershell',
    [
      '-NoProfile',
      '-Command',
      "Compress-Archive -Path '" + join(distDir, '*') + "' -DestinationPath '" + zipPath + "' -Force",
    ],
    { stdio: 'ignore' },
  );
  zipped = result.status === 0 && existsSync(zipPath);
} else {
  const result = spawnSync('zip', ['-r', zipPath, '.'], { cwd: distDir, stdio: 'ignore' });
  zipped = result.status === 0 && existsSync(zipPath);
}

console.log('扩展目录：' + distDir);
console.log('API 地址：' + apiOrigin + '，工作台地址：' + webOrigin);
console.log(zipped ? '安装包：' + zipPath : '未生成 zip（可手动压缩扩展目录）');
