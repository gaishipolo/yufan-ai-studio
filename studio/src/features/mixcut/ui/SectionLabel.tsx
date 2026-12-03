import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

interface SectionLabelProps {
  children: ReactNode;
  className?: string;
  id?: string;
  as?: 'p' | 'span';
}

/** 素材区的小节标题：字号、字重、字距只有一个来源。 */
export function SectionLabel({
  children,
  className,
  id,
  as: Tag = 'p',
}: SectionLabelProps) {
  return (
    <Tag id={id} className={cn('text-micro font-semibold tracking-widest text-ink-mute', className)}>
      {children}
    </Tag>
  );
}