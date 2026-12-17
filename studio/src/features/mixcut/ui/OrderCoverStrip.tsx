import { cn } from '@/shared/lib/cn';
import { ProtectedCoverImage } from '@/shared/ui';

interface OrderCoverStripProps {
  seeds: string[];
  /** 真实封面地址（最多 3 张）；缺省或单格缺图时回落为渐变占位。 */
  covers?: string[];
  className?: string;
}

export function OrderCoverStrip({ seeds, covers = [], className }: OrderCoverStripProps) {
  const base = seeds.join('-') || 'mixcut';
  const tiles = Array.from({ length: 3 }, (_, index) => ({
    seed: seeds[index] ?? `${base}-${index}`,
    cover: covers[index],
  }));
  return (
    <div className={cn('grid grid-cols-3 gap-px overflow-hidden bg-line-soft', className)}>
      {tiles.map(({ seed, cover }) => (
        <ProtectedCoverImage key={seed} src={cover} seed={seed} className="h-full w-full" />
      ))}
    </div>
  );
}
