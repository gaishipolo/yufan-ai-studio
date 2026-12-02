import { useEffect, useState } from 'react';
import {
  useMixcutAssets,
  useMixcutTaxonomy,
} from '@/entities/mixcut/api/mixcut.queries';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { toast } from '@/shared/lib/toast';
import { Button, Modal, Pager } from '@/shared/ui';
import { useReferenceSelection } from '../model/referenceSelection';
import { MixcutAssetFilters } from './MixcutAssetFilters';
import { MixcutAssetGrid } from './MixcutAssetGrid';

const PAGE_SIZE = 100;
const MAX_SCOPE = 500;

interface ScopePickerProps {
  open: boolean;
  /** 已保存的素材库原片 id（工单范围 v1 仍按原片圈料） */
  value: string[];
  onClose: () => void;
  onConfirm: (libraryAssetIds: string[]) => void;
}

export function ScopePicker({ open, value, onClose, onConfirm }: ScopePickerProps) {
  const [page, setPage] = useState(1);
  const [q, setQ] = useState('');
  const [tagIds, setTagIds] = useState<string[]>([]);
  const debouncedQ = useDebouncedValue(q, 250);
  const taxonomy = useMixcutTaxonomy();
  const list = useMixcutAssets({
    invalid: false,
    q: debouncedQ || undefined,
    tagIds: tagIds.length ? tagIds : undefined,
    page,
    pageSize: PAGE_SIZE,
  });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const selection = useReferenceSelection(open, value);

  useEffect(() => {
    if (open) {
      setPage(1);
      setQ('');
      setTagIds([]);
    }
  }, [open]);

  const toggleTag = (tagId: string) => {
    setTagIds((current) =>
      current.includes(tagId)
        ? current.filter((id) => id !== tagId)
        : [...current, tagId],
    );
    setPage(1);
  };

  const toggle = (asset: Parameters<typeof selection.toggle>[0]) => {
    if (!selection.isPicked(asset) && selection.count >= MAX_SCOPE) {
      toast(`一次最多选择 ${MAX_SCOPE} 条素材`);
      return;
    }
    selection.toggle(asset);
  };

  return (
    <Modal open={open} onClose={onClose} title="限定素材范围" width={820}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          不选就是整个剪辑素材库；选了以后只在这些素材里挑。
        </p>
        <MixcutAssetFilters
          q={q}
          onQChange={(next) => {
            setQ(next);
            setPage(1);
          }}
          tags={taxonomy.data?.tags ?? []}
          tagIds={tagIds}
          onToggleTag={toggleTag}
        />
        <MixcutAssetGrid
          items={items}
          isPicked={selection.isPicked}
          columnsClassName="grid-cols-2 md:grid-cols-4"
          emptyText="剪辑素材库还没有有效素材。"
          onToggle={toggle}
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
          <span className="text-xs text-ink-mute">已选 {selection.count} 条</span>
          <div className="flex gap-2">
            <Button onClick={onClose}>取消</Button>
            <Button
              variant="primary"
              onClick={() => {
                onConfirm(selection.libraryAssetIds);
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
