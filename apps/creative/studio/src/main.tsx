import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from '@/app/App';
import '@/index.css';
import { appRegistry } from '@app/registry';

if (import.meta.env.VITE_USE_MOCK === 'true') {
  // 构建期常量恒为 false：生产构建会把整块与 mock 数据一起剔除
  void import('@app/mocks-register');
}

const container = document.getElementById('root');
if (!container) {
  throw new Error('#root 节点不存在');
}

createRoot(container).render(
  <StrictMode>
    <App registry={appRegistry} />
  </StrictMode>,
);
