import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

export interface BottomActionBarProps {
  children: ReactNode;
  className?: string;
}

/**
 * 窄屏底部的固定光学玻璃操作条。
 * md+ 视口下左边缘避让侧栏，不再横穿左侧导航。
 */
export function BottomActionBar({ children, className }: BottomActionBarProps) {
  return (
    <div
      className={cn(
        'fixed inset-x-0 bottom-0 z-drawer border-t border-line bg-panel/85 px-4 py-3 md:left-[256px] xl:left-[276px]',
        'pb-[calc(0.75rem+env(safe-area-inset-bottom))] shadow-pop backdrop-blur-2xl',
        className,
      )}
    >
      {children}
    </div>
  );
}
