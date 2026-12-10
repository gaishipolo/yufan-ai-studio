import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

/**
 * 光学磨砂玻璃面板：工作台的基本容器。
 */
export interface PanelProps {
  children: ReactNode;
  className?: string;
}

export function Panel({ children, className }: PanelProps) {
  return (
    <section className={cn('glass-panel rounded-card p-4.5 animate-slideUp', className)}>
      {children}
    </section>
  );
}

export interface PanelHeaderProps {
  title: ReactNode;
  /** 计数 / 状态，用等宽字：这一列要能竖着扫 */
  meta?: ReactNode;
  actions?: ReactNode;
  className?: string;
  stackActions?: boolean;
}

export function PanelHeader({
  title,
  meta,
  actions,
  className,
  stackActions = false,
}: PanelHeaderProps) {
  const heading = (
    <>
      <h2 className="text-lead font-semibold tracking-[-.01em] text-ink">{title}</h2>
      {meta && <span className="font-mono text-meta font-medium tabular-nums text-gold-deep">{meta}</span>}
    </>
  );

  if (!stackActions) {
    return (
      <header className={cn('mb-3.5 flex items-baseline gap-2', className)}>
        {heading}
        {actions && <div className="ml-auto flex shrink-0 items-center gap-1.5">{actions}</div>}
      </header>
    );
  }

  return (
    <header className={cn('mb-3.5 flex flex-col gap-2 sm:flex-row sm:items-baseline', className)}>
      <div className="flex items-baseline gap-2">{heading}</div>
      {actions && <div className="flex items-center gap-1.5 sm:ml-auto">{actions}</div>}
    </header>
  );
}
