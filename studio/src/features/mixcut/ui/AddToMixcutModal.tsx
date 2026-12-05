import { useEffect, useState } from 'react';
import type { LibraryAssetOut, MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import { Button, Chip, Modal, Select } from '@/shared/ui';

interface AddToMixcutModalProps {
  open: boolean;
  assets: LibraryAssetOut[];
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  busy?: boolean;
  onClose: () => void;
  onConfirm: (categoryId: string, tagIds: string[]) => void;
}

export function AddToMixcutModal({
  open,
  assets,
  categories,
  tags,
  busy,
  onClose,
  onConfirm,
}: AddToMixcutModalProps) {
  const [categoryId, setCategoryId] = useState(categories[0]?.id ?? '');
  const [tagIds, setTagIds] = useState<string[]>([]);

  useEffect(() => {
    if (!open) return;
    setCategoryId(categories[0]?.id ?? '');
    setTagIds([]);
  }, [open, categories]);

  return (
    <Modal open={open} onClose={onClose} title="加入剪辑素材库" width={520}>
      <div className="flex flex-col gap-4 p-4.5">
        <p className="text-meta text-ink-mute">
          已选 {assets.length} 条素材。选一个类别，全部按这个类别加入；标签可选。
        </p>
        <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
          <span>类别</span>
          <Select
            block
            aria-label="类别"
            value={categoryId}
            options={categories.map((category) => ({
              value: category.id,
              label: category.name,
            }))}
            onChange={(event) => setCategoryId(event.target.value)}
          />
        </div>

        {tags.length > 0 && (
          <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
            标签
            <div className="flex flex-wrap gap-1.5">
              {tags.map((tag) => {
                const checked = tagIds.includes(tag.id);
                return (
                  <button
                    key={tag.id}
                    type="button"
                    aria-pressed={checked}
                    onClick={() =>
                      setTagIds((current) =>
                        checked ? current.filter((id) => id !== tag.id) : [...current, tag.id],
                      )
                    }
                  >
                    <Chip tone={checked ? 'primary' : 'default'}>{tag.name}</Chip>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="flex justify-end gap-2">
          <Button onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            variant="primary"
            loading={busy}
            disabled={!categoryId}
            onClick={() => onConfirm(categoryId, tagIds)}
          >
            加入
          </Button>
        </div>
      </div>
    </Modal>
  );
}