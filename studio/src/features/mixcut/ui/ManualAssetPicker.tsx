import { useMemo, useState } from 'react';
import type { MixcutAssetOut } from '@/shared/api/schema';
import { useMixcutAssets } from '@/entities/mixcut/api/mixcut.queries';
import { formatDuration } from '@/shared/lib/format';
import { Button, CoverImage, Modal } from '@/shared/ui';

interface ManualAssetPickerProps {
  open: boolean;
  categoryId: string;
  value: string[];
  onClose: () => void;
  onConfirm: (assetIds: string[]) => void;
}

export function ManualAssetPicker({
  open,
  categoryId,
  value,
  onClose,
  onConfirm,
}: ManualAssetPickerProps) {
  const [picked, setPicked] = useState<string[]>(value);
  const list = useMixcutAssets({
    categoryId,
    invalid: false,
    page: 1,
    pageSize: 100,
  });
  const items = useMemo(() => list.data?.items ?? [], [list.data?.items]);

  return (
    <Modal open={open} onClose={onClose} title="选择固定素材" width={760}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          只显示这个类别下有效的剪辑素材；出多条时会在选中的素材里随机。
        </p>
        <div className="grid max-h-[50vh] grid-cols-2 gap-2 overflow-auto md:grid-cols-3">
          {items.map((asset: MixcutAssetOut) => {
            const checked = picked.includes(asset.libraryAssetId);
            return (
              <button
                key={asset.libraryAssetId}
                type="button"
                aria-pressed={checked}
                onClick={() =>
                  setPicked((current) =>
                    checked
                      ? current.filter((id) => id !== asset.libraryAssetId)
                      : [...current, asset.libraryAssetId],
                  )
                }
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
          <p className="py-8 text-center text-xs text-ink-mute">这个类别下还没有有效素材。</p>
        )}
        <div className="flex items-center justify-between">
          <span className="text-xs text-ink-mute">已选 {picked.length} 条</span>
          <div className="flex gap-2">
            <Button onClick={onClose}>取消</Button>
            <Button
              variant="primary"
              disabled={picked.length === 0}
              onClick={() => {
                onConfirm(picked);
                onClose();
              }}
            >
              确定
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}