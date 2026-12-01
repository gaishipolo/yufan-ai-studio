import { useEffect, useState } from 'react';
import { useMixcutAssets } from '@/entities/mixcut/api/mixcut.queries';
import { Button, Modal, Pager } from '@/shared/ui';
import { MixcutAssetGrid } from './MixcutAssetGrid';

const PAGE_SIZE = 100;

interface ScopePickerProps {
  open: boolean;
  value: string[];
  onClose: () => void;
  onConfirm: (assetIds: string[]) => void;
}

export function ScopePicker({ open, value, onClose, onConfirm }: ScopePickerProps) {
  const [picked, setPicked] = useState<string[]>(value);
  const [page, setPage] = useState(1);
  const list = useMixcutAssets({ invalid: false, page, pageSize: PAGE_SIZE });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);

  useEffect(() => {
    if (open) {
      setPicked(value);
      setPage(1);
    }
  }, [open, value]);

  return (
    <Modal open={open} onClose={onClose} title="限定素材范围" width={820}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          不选就是整个剪辑素材库；选了以后只在这些素材里挑。
        </p>
        <MixcutAssetGrid
          items={items}
          picked={picked}
          columnsClassName="grid-cols-2 md:grid-cols-4"
          emptyText="剪辑素材库还没有有效素材。"
          onToggle={(assetId) =>
            setPicked((current) =>
              current.includes(assetId)
                ? current.filter((id) => id !== assetId)
                : [...current, assetId],
            )
          }
        />
        {totalPages > 1 && (
          <Pager
            page={page}
            totalPages={totalPages}
            busy={list.isFetching}
            onChange={setPage}
          />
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
    </Modal>
  );
}
