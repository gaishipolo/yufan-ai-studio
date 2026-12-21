import type { ReactNode } from 'react';
import { QueryClientProvider } from '@tanstack/react-query';
import { AccessProvider } from '@/shared/access/AccessProvider';
import { useSessionStore } from '@/shared/access/session';
import { queryClient } from '@/shared/api/query-client';
import { RegistryProvider } from '@/shared/registry/RegistryProvider';
import type { AppRegistry } from '@/shared/registry';
import { SessionBootstrap } from './SessionBootstrap';

/**
 * 全局 Provider 组合。身份来自 session store（登录模块写入），
 * 注册表由产品应用入口传入（工作台 / 混剪+拆解各自装配自己的模块清单）。
 */
export function AppProviders({
  children,
  registry,
}: {
  children: ReactNode;
  registry: AppRegistry;
}) {
  const subject = useSessionStore((state) => state.subject);

  return (
    <QueryClientProvider client={queryClient}>
      <SessionBootstrap>
        <AccessProvider subject={subject}>
          <RegistryProvider registry={registry}>{children}</RegistryProvider>
        </AccessProvider>
      </SessionBootstrap>
    </QueryClientProvider>
  );
}
