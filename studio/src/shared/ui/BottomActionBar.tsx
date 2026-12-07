import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

export interface BottomActionBarProps {
  children: ReactNode;
  className?: string;
}

/**
 * 窄屏底部的固定操作条。
 *
 * 窄屏下操作栏会落到内容下方，用户要滚完整页才够得着主按钮 ——
 * 模板库先用了这条（见 SpecLibrary），工作台与生图页后来也接上，
 * 三处共用这一份外观，不再各抄一遍类名。
 *
 * 固定定位会盖住页面底部：用它的页面要自己留出等高的下边距
 * （模板库是根容器上的 `pb-24 xl:pb-0`）。
 */
export function BottomActionBar({ children, className }: BottomActionBarProps) {
  return (
    <div
      className={cn(
        'fixed inset-x-0 bottom-0 z-drawer border-t border-line bg-panel/95 px-4 py-3',
        'pb-[calc(0.75rem+env(safe-area-inset-bottom))] shadow-pop backdrop-blur',
        className,
      )}
    >
      {children}
    </div>
  );
}
