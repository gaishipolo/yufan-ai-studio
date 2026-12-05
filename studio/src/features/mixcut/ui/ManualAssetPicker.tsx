import { useEffect, useMemo, useState } from 'react';
import { useMixcutAssets } from '@/entities/mixcut/api/mixcut.queries';
import { Button, Modal } from '@/shared/ui';
import { MixcutAssetGrid } from './MixcutAssetGrid';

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

  useEffect(() => {
    if (open) setPicked(value);
  }, [open, value]);

  return (
    <Modal open={open} onClose={onClose} title="选择固定素材" width={760}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          只显示这个类别下有效的剪辑素材；出多条时会在选中的素材里随机。
        </p>
        <MixcutAssetGrid
          items={items}
          picked={picked}
          columnsClassName="grid-cols-2 md:grid-cols-3"
          emptyText="这个类别下还没有有效素材。"
          onToggle={(assetId) =>
            setPicked((current) =>
              current.includes(assetId)
                ? current.filter((id) => id !== assetId)
                : [...current, assetId],
            )
          }
        />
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