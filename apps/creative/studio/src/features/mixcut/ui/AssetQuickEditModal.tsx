import { useEffect, useState } from 'react';
import type { MixcutAssetOut, MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import { usePatchMixcutAsset } from '@app/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Modal, Select } from '@/shared/ui';
import { TagChipPicker } from './TagChipPicker';

export type AssetQuickEditMode = 'category' | 'tags';

interface AssetQuickEditModalProps {
  open: boolean;
  mode: AssetQuickEditMode;
  asset: MixcutAssetOut | null;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  onClose: () => void;
}

export function AssetQuickEditModal({
  open,
  mode,
  asset,
  categories,
  tags,
  onClose,
}: AssetQuickEditModalProps) {
  const patch = usePatchMixcutAsset();
  const [categoryId, setCategoryId] = useState('');
  const [tagIds, setTagIds] = useState<string[]>([]);

  useEffect(() => {
    if (!open || !asset) return;
    // 空串 = 未分类：下拉里显示「未分类」，保存时要求先选具体类别。
    setCategoryId(asset.categoryId ?? '');
    setTagIds(asset.tagIds ?? []);
  }, [open, asset]);

  if (!asset) return null;

  const unclassified = !asset.categoryId;
  const dirty =
    mode === 'category'
      ? categoryId !== (asset.categoryId ?? '')
      : [...tagIds].sort().join(',') !== [...(asset.tagIds ?? [])].sort().join(',');

  const save = () => {
    patch.mutate(
      {
        id: asset.id,
        body: mode === 'category' ? { categoryId } : { tagIds },
      },
      {
        onSuccess: () => {
          toast(mode === 'category' ? '已更新类别' : '已更新标签');
          onClose();
        },
        onError: (error) =>
          toast(error instanceof Error ? error.message : '保存失败'),
      },
    );
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={mode === 'category' ? '设置类别' : '设置标签'}
      width={480}
    >
      <div className="flex flex-col gap-3 p-4.5">
        <p className="truncate text-meta text-ink-mute" title={asset.name}>
          {asset.name}
        </p>

        {mode === 'category' ? (
          categories.length === 0 ? (
            <p className="text-meta text-ink-mute">
              还没有类别，先在「管理类别/标签」里创建。
            </p>
          ) : (
            <>
              <Select
                aria-label="类别"
                value={categoryId}
                options={[
                  // 只有本来就未分类的素材才需要这个占位项：已分类素材的
                  // 下拉保持原样，避免出现一个「选了也存不了」的选项。
                  ...(unclassified ? [{ value: '', label: '未分类' }] : []),
                  ...categories.map((category) => ({
                    value: category.id,
                    label: category.name,
                  })),
                ]}
                onChange={(event) => setCategoryId(event.target.value)}
              />
              <p className="text-meta text-ink-mute">
                切换类别后，原类别下的标签会自动清空；未分类素材不能带标签。
              </p>
            </>
          )
        ) : (
          <TagChipPicker
            tags={tags}
            value={tagIds}
            onChange={setTagIds}
            emptyText={
              unclassified ? '未分类素材没有标签，先设置类别' : '这个类别还没有标签'
            }
          />
        )}

        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>取消</Button>
          <Button
            variant="primary"
            disabled={!dirty || patch.isPending || !categoryId}
            loading={patch.isPending}
            onClick={save}
          >
            保存
          </Button>
        </div>
      </div>
    </Modal>
  );
}