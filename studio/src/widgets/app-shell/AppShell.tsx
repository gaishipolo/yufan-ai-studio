import { Suspense } from 'react';
import { Outlet } from 'react-router-dom';
import { Slot } from '@/shared/registry/Slot';
import { CardSkeletonGrid, Skeleton, Toaster } from '@/shared/ui';
import { Sidebar } from '@/widgets/sidebar/Sidebar';
import { TopBar } from '@/widgets/top-bar/TopBar';

function PageFallback() {
  return (
    <div className="p-1">
      <Skeleton className="mb-4 h-6 w-36" />
      <CardSkeletonGrid count={8} />
    </div>
  );
}

/**
 * 应用外壳：只负责布局与插槽，不认识任何业务模块。
 */
export function AppShell() {
  return (
    <div className="min-h-screen">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-toast focus:rounded-md focus:bg-panel focus:px-3 focus:py-2 focus:text-body focus:text-ink focus:shadow-pop focus:outline-none focus:ring-2 focus:ring-primary/70"
      >
        跳到主要内容
      </a>
      <div id="app-content">
        <TopBar />
        <div className="grid grid-cols-1 items-start gap-5 px-4 pb-6 pt-4 md:grid-cols-[224px_minmax(0,1fr)] md:px-6 md:pb-7 xl:grid-cols-[240px_minmax(0,1fr)] 2xl:px-7">
          <Sidebar />
          <main
            id="main"
            tabIndex={-1}
            className="paper-surface min-h-[calc(100vh-116px)] min-w-0 rounded-panel px-4 py-4 pb-6 outline-none animate-fadeIn md:px-6 md:pb-7 md:pt-5 2xl:px-7"
          >
            <Suspense fallback={<PageFallback />}>
              <Outlet />
            </Suspense>
          </main>
        </div>
      </div>
      <Slot name="shell.overlay" />
      <Toaster />
    </div>
  );
}
