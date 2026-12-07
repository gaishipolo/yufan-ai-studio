import { cn } from '@/shared/lib/cn';
import { CoverImage } from '@/shared/ui';

interface OrderCoverStripProps {
  seeds: string[];
  className?: string;
}

export function OrderCoverStrip({ seeds, className }: OrderCoverStripProps) {
  const base = seeds.join('-') || 'mixcut';
  const tiles = Array.from({ length: 3 }, (_, index) => seeds[index] ?? `${base}-${index}`);
  return (
    <div className={cn('grid grid-cols-3 gap-px overflow-hidden bg-line-soft', className)}>
      {tiles.map((seed) => (
        <CoverImage key={seed} seed={seed} className="h-full w-full" />
      ))}
    </div>
  );
}