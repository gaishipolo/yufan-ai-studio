import { useMemo } from 'react';
import { RouterProvider } from 'react-router-dom';
import type { AppRegistry } from '@/shared/registry';
import { AppProviders } from './providers';
import { createAppRouter } from './router';

export function App({ registry }: { registry: AppRegistry }) {
  const router = useMemo(() => createAppRouter(registry), [registry]);
  return (
    <AppProviders registry={registry}>
      <RouterProvider router={router} />
    </AppProviders>
  );
}
