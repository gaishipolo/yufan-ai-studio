import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

/**
 * 测试配置与 vite.config.ts 分开：
 * 构建配置只服务打包，测试配置独立演进（环境、setup、覆盖率）。
 * alias 必须与 tsconfig 的 paths 保持一致，否则测试里 `@/` 解析不到。
 */
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    /* 单条用例的上限。默认 5s 对这个套件太紧：实测（2026-12-07）同一份代码
       有一轮**整体**偏慢 —— 整轮 wall 92.38s、transform 累加 97.31s、
       tests 累加 401.76s；快的一轮分别是 26.67s / 10.85s / 169.79s。
       `SpecWorkspace.test.tsx` 的「配一个预设 → 加槽位点它」随之从 1269ms 变成
       5443ms（4.3 倍），正好越过 5s —— **慢**被误判成**红**。

       「整轮为什么慢」**原因未查清**：删掉 vite 的依赖预打包缓存没复现；
       CI 上从未出现过 `Test timed out`（历史上 4 次 CI 失败都不是超时）。
       同 describe 下的「同一预设重复插入」也在三轮里超时过，但**每一轮量到的
       耗时都远低于 5s**（774ms–1433ms），它为什么会突然越过上限仍未查清。
       15s 是给这个已实测的放大留余量（5443ms 的 2.8 倍），与成因无关；
       真挂死的用例仍然会被抓到 —— CI 的 job 上限另有 20 分钟。 */
    testTimeout: 15_000,
    // jsdom 测试没有原生模块依赖，用线程池比 fork 子进程更快，
    // 也避开子进程写临时缓存时的权限问题（曾导致测试文件被静默跳过）
    pool: 'threads',
    // 组件测试不需要真实 CSS 编译，跳过可显著提速
    css: false,
    restoreMocks: true,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: [
        'src/**/*.test.{ts,tsx}',
        'src/test/**',
        'src/mocks/**',
        'src/main.tsx',
        'src/vite-env.d.ts',
      ],
      // 覆盖率闸门：只卡 statements 与 branches。functions 只有 66.52% ——
      // 大量组件只被断言「渲染出了某个元素」，交互分支根本没跑，卡它等于
      // 逼着写「调用一次就算覆盖」的假用例。
      // 阈值是实测值（statements 82.13% / branches 81.31%）留缓冲后的水位：
      // 贴基线会让门禁变成随机事件。
      // 产品拆分后共享 studio 只保留公共层（公共层测试留在本包，产品页测试随产品应用走），
      // 实测共享层 statements 76.26% / branches 82.05%，阈值留 1 点缓冲。
      thresholds: {
        statements: 75,
        branches: 76,
      },
    },
  },
});
