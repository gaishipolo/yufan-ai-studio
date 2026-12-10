import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

export interface PageHeaderProps {
  title: string;
  meta?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

export function PageHeader({ title, meta, actions, className }: PageHeaderProps) {
  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div className="min-w-0">
          <h1 className="text-h1 font-semibold leading-[1.18] tracking-[-.02em] text-ink">
            {title}
          </h1>
          {meta && (
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 font-mono text-meta tracking-[.06em] text-ink-mute">
              {meta}
            </div>
          )}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2 md:justify-end">{actions}</div>}
      </div>

      {/* 精确 3px 香槟金双发丝分栏线（修复旧版被外层 gap-3 撑开到 15px 的间距问题） */}
      <div className="flex flex-col gap-[3px]">
        <div className="ink-rule h-[2px] w-full rounded-full bg-gold-rule" />
        <div className="h-px w-full bg-line" />
      </div>
    </div>
  );
}
