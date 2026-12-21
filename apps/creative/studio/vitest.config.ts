import path from 'node:path';
import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

const here = path.dirname(fileURLToPath(import.meta.url));
const shared = path.resolve(here, '../../../studio/src');

export default defineConfig({
  root: here,
  plugins: [react()],
  resolve: {
    alias: [
      { find: '@app', replacement: path.resolve(here, 'src') },
      { find: '@', replacement: shared },
    ],
  },
  test: {
    environment: 'jsdom',
    setupFiles: [path.resolve(shared, 'test/setup.ts')],
    include: ['src/**/*.test.{ts,tsx}'],
    testTimeout: 15_000,
    pool: 'threads',
    css: false,
    restoreMocks: true,
  },
});
