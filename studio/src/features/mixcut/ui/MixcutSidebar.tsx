import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';
import { SectionLabel } from './SectionLabel';

export interface MixcutSidebarItem {
  value: string;
  label: string;
  count?: number;
}

interface MixcutSidebarProps {
  title: string;
  items: MixcutSidebarItem[];
  value: string;
  onChange: (value: string) => void;
  children?: ReactNode;
  footer?: ReactNode;
  className?: string;
  /** 移动端横向排：产品快捷导航这类小列表用，桌面仍保持竖栏。 */
  mobileHorizontal?: boolean;
}

export function MixcutSidebar({
  title,
  items,
  value,
  onChange,
  children,
  footer,
  className,
  mobileHorizontal = false,
}: MixcutSidebarProps) {
  return (
    <aside
      className={cn(
        'flex flex-col gap-2 rounded-panel border border-line bg-panel p-2',
        className,
      )}
    >
      <SectionLabel className={cn('px-2 pt-1', mobileHorizontal && 'max-xl:hidden')}>
        {title}
      </SectionLabel>
      <div className={cn('flex flex-col', mobileHorizontal && 'max-xl:flex-row max-xl:flex-wrap')}>
        {items.map((item) => {
          const active = item.value === value;
          return (
            <button
              key={item.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(item.value)}
              className={cn(
                'flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors focus-ring',
                mobileHorizontal && 'max-xl:shrink-0',
                active
                  ? 'bg-panel-soft font-semibold text-ink'
                  : 'text-ink-soft hover:bg-panel-soft hover:text-ink',
              )}
            >
              <span className="min-w-0 truncate">{item.label}</span>
              {typeof item.count === 'number' && (
                <span className="min-w-4 text-right font-mono text-meta tabular-nums text-ink-mute">
                  {item.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {children && (
        <div className="flex flex-col gap-1.5 border-t border-line-soft px-2 pt-2">
          {children}
        </div>
      )}
      {footer && <div className="border-t border-line-soft px-2 pt-2">{footer}</div>}
    </aside>
  );
}