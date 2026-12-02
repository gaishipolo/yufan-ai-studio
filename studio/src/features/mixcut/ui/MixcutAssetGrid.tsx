import type { MixcutAssetOut } from '@/shared/api/schema';
import { formatDuration } from '@/shared/lib/format';
import { CoverImage } from '@/shared/ui';

interface MixcutAssetGridProps {
  items: MixcutAssetOut[];
  /** 按引用 id 判断是否选中（同一原片可能有多条引用） */
  isPicked: (asset: MixcutAssetOut) => boolean;
  columnsClassName?: string;
  emptyText: string;
  onToggle: (asset: MixcutAssetOut) => void;
}

export function MixcutAssetGrid({
  items,
  isPicked,
  columnsClassName = 'grid-cols-2 md:grid-cols-3',
  emptyText,
  onToggle,
}: MixcutAssetGridProps) {
  return (
    <>
      <div
        className={`grid max-h-[50vh] gap-2 overflow-auto ${columnsClassName}`}
      >
        {items.map((asset) => {
          const checked = isPicked(asset);
          return (
            <button
              key={asset.id}
              type="button"
              aria-pressed={checked}
              onClick={() => onToggle(asset)}
              className={
                checked
                  ? 'overflow-hidden rounded-panel border-2 border-primary bg-panel text-left'
                  : 'overflow-hidden rounded-panel border border-line bg-panel text-left'
              }
            >
              <CoverImage
                src={asset.coverUrl ?? undefined}
                seed={asset.libraryAssetId}
                alt={asset.name}
                className="aspect-video w-full"
              />
              <div className="flex items-center justify-between gap-2 p-2 text-xs">
                <span className="min-w-0 truncate">{asset.name}</span>
                <span className="shrink-0 text-meta text-ink-mute">
                  {asset.durationSec ? formatDuration(asset.durationSec) : '—'}
                </span>
              </div>
            </button>
          );
        })}
      </div>
      {items.length === 0 && (
        <p className="py-8 text-center text-xs text-ink-mute">{emptyText}</p>
      )}
    </>
  );
}