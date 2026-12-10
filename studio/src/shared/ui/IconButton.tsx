import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: ReactNode;
  label: string;
  tone?: 'default' | 'soft';
}

export function IconButton({ icon, label, tone = 'default', className, ...rest }: IconButtonProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        /* 圆形图标控件：Oura 的 button-icon-circular —— 白底面 + 发丝边（soft），
           或安静的透明圆钮（default）。 */
        'grid h-[30px] w-[30px] place-items-center rounded-full transition-colors',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
        tone === 'default'
          ? 'text-ink-soft hover:bg-panel-soft hover:text-ink'
          : 'border border-line bg-panel text-ink-soft hover:border-line-strong hover:text-ink',
        className,
      )}
      {...rest}
    >
      {icon}
    </button>
  );
}
