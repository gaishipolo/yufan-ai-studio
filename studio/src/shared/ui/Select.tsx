import { forwardRef, type SelectHTMLAttributes } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/shared/lib/cn';

export interface SelectOption {
  value: string;
  label: string;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'children'> {
  options: SelectOption[];
  block?: boolean;
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { options, block, className, ...rest },
  ref,
) {
  return (
    <div className={cn('relative inline-flex', block && 'w-full')}>
      <select
        ref={ref}
        className={cn(
          'h-8 w-full cursor-pointer appearance-none rounded-lg border border-line bg-panel pl-3 pr-8 text-xs text-ink-soft',
          '[&::picker-icon]:hidden',
          'transition-colors duration-150 hover:border-gold-line hover:text-ink focus:border-gold focus:outline-none focus:ring-2 focus:ring-primary/70',
          block && 'h-9',
          className,
        )}
        {...rest}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} className="bg-panel text-ink">
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown
        size={13}
        className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-gold"
      />
    </div>
  );
});
