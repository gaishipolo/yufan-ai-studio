import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

const here = path.dirname(fileURLToPath(import.meta.url));
const sharedRoot = path.resolve(here, '../../../studio');
const shared = path.resolve(sharedRoot, 'src');

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, sharedRoot, ''), ...loadEnv(mode, here, '') };
  const proxyTarget = env.VITE_API_PROXY_TARGET;
  return {
    root: here,
    // env（VITE_API_BASE_URL / 代理目标）和 public 资产都在公共 studio 目录
    envDir: sharedRoot,
    publicDir: path.resolve(sharedRoot, 'public'),
    plugins: [react()],
    resolve: {
      alias: [
        { find: '@app', replacement: path.resolve(here, 'src') },
        { find: '@', replacement: shared },
      ],
    },
    server: {
      port: 5173,
      host: true,
      proxy: proxyTarget
        ? {
            '/api': { target: proxyTarget, changeOrigin: true },
            '/static': { target: proxyTarget, changeOrigin: true },
          }
        : undefined,
    },
    build: {
      outDir: 'dist',
      emptyOutDir: true,
      sourcemap: mode !== 'production',
      rollupOptions: {
        output: {
          manualChunks: {
            react: ['react', 'react-dom', 'react-router-dom'],
            query: ['@tanstack/react-query', 'axios'],
            three: ['three'],
          },
        },
      },
    },
  };
});
