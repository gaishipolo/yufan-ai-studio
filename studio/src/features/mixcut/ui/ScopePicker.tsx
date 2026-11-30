import { useState } from 'react';
import { useMixcutAssets } from '@/entities/mixcut/api/mixcut.queries';
import { formatDuration } from '@/shared/lib/format';
import { Button, CoverImage, Modal } from '@/shared/ui';

interface ScopePickerProps {
  open: boolean;
  value: string[];
  onClose: () => void;
  onConfirm: (assetIds: string[]) => void;
}

export function ScopePicker({ open, value, onClose, onConfirm }: ScopePickerProps) {
  const [picked, setPicked] = useState<string[]>(value);
  const list = useMixcutAssets({ invalid: false, page: 1, pageSize: 200 });
  const items = list.data?.items ?? [];

  return (
    <Modal open={open} onClose={onClose} title="限定素材范围" width={820}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          不选就是整个剪辑素材库；选了以后只在这些素材里挑。
        </p>
        <div className="grid max-h-[50vh] grid-cols-2 gap-2 overflow-auto md:grid-cols-4">
          {items.map((asset) => {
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
          <p className="py-8 text-center text-xs text-ink-mute">剪辑素材库还没有有效素材。</p>
        )}
        <div className="flex items-center justify-between">
          <span className="text-xs text-ink-mute">已选 {picked.length} 条</span>
          <div className="flex gap-2">
            <Button onClick={onClose}>取消</Button>
            <Button
              variant="primary"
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
    </Modal>  );
}
