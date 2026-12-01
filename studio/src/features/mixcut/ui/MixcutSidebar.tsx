import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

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
}

export function MixcutSidebar({
  title,
  items,
  value,
  onChange,
  children,
  footer,
  className,
}: MixcutSidebarProps) {
  return (
    <aside
      className={cn(
        'flex flex-col gap-2 rounded-panel border border-line bg-panel p-2',
        className,
      )}
    >
      <p className="px-2 pt-1 text-micro font-semibold tracking-[.1em] text-ink-mute">
        {title}
      </p>
      <div className="flex flex-col">
        {items.map((item) => {
          const active = item.value === value;
          return (
            <button
              key={item.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(item.value)}
              className={cn(
                'flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors',
                active
                  ? 'bg-panel-soft font-semibold text-ink'
                  : 'text-ink-soft hover:bg-panel-soft hover:text-ink',
              )}
            >
              <span className="min-w-0 truncate">{item.label}</span>
              {typeof item.count === 'number' && (
                <span className="font-mono text-meta tabular-nums text-ink-mute">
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