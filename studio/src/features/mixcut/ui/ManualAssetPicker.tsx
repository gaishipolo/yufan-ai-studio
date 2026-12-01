import { useEffect, useMemo, useState } from 'react';
import {
  useMixcutAssets,
  useMixcutTaxonomy,
} from '@/entities/mixcut/api/mixcut.queries';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { Button, Modal, Pager } from '@/shared/ui';
import { MixcutAssetFilters } from './MixcutAssetFilters';
import { MixcutAssetGrid } from './MixcutAssetGrid';

const PAGE_SIZE = 100;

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
  const [page, setPage] = useState(1);
  const [q, setQ] = useState('');
  const [tagIds, setTagIds] = useState<string[]>([]);
  const debouncedQ = useDebouncedValue(q, 250);
  const taxonomy = useMixcutTaxonomy();
  const list = useMixcutAssets({
    categoryId,
    invalid: false,
    q: debouncedQ || undefined,
    tagIds: tagIds.length ? tagIds : undefined,
    page,
    pageSize: PAGE_SIZE,
  });
  const items = useMemo(() => list.data?.items ?? [], [list.data?.items]);
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);

  useEffect(() => {
    if (open) {
      setPicked(value);
      setPage(1);
      setQ('');
      setTagIds([]);
    }
  }, [open, value]);

  const toggleTag = (tagId: string) => {
    setTagIds((current) =>
      current.includes(tagId)
        ? current.filter((id) => id !== tagId)
        : [...current, tagId],
    );
    setPage(1);
  };

  return (
    <Modal open={open} onClose={onClose} title="选择固定素材" width={760}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          只显示这个类别下有效的剪辑素材；出多条时会在选中的素材里随机。
        </p>
        <MixcutAssetFilters
          q={q}
          onQChange={(value) => {
            setQ(value);
            setPage(1);
          }}
          tags={taxonomy.data?.tags ?? []}
          tagIds={tagIds}
          onToggleTag={toggleTag}
        />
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