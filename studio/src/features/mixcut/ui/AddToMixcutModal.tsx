import { useEffect, useMemo, useState } from 'react';
import type {
  LibraryAssetOut,
  MixcutCategoryOut,
  MixcutFolderOut,
  MixcutProductOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { flattenFolders } from '@/features/mixcut/model/folderTree';
import { Button, Chip, Modal, Select } from '@/shared/ui';

interface AddToMixcutModalProps {
  open: boolean;
  assets: LibraryAssetOut[];
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  products: MixcutProductOut[];
  /** 全部产品的目录：按选中的产品过滤，避免切产品时再打一次接口。 */
  folders: MixcutFolderOut[];
  initialProductId?: string;
  initialFolderId?: string;
  busy?: boolean;
  /**
   * `location` = 落点前置的第一步：只选产品 + 目录（类别/标签/已选数量都不显示），
   * 确认后由调用方打开素材选择器。默认 `full`，现有调用语义不变。
   */
  mode?: 'location' | 'full';
  /**
   * full 模式下把位置显示为只读：落点在选素材前已确定，确认分类时不能偷换，
   * 否则「按 A 位置筛掉的已添加项」会被加到 B 位置。
   */
  lockLocation?: boolean;
  onClose: () => void;
  /** `categoryId` 为空串 = 暂不分类（不传类别、也不传标签）。 */
  onConfirm: (
    categoryId: string,
    tagIds: string[],
    productId: string,
    folderId: string,
  ) => void;
}

/**
 * 入库表单：类别可选（空 = 暂不分类），产品/目录可选；**选了产品才能选目录**。
 *
 * 目录属于产品，先选产品能把「产品 A 的目录」从下拉里排除掉——否则后端会用
 * 422 拒绝，用户白填一遍。标签是类别下的二级词表：暂不分类时不可选，换类别
 * 时清空，列表也只看当前类别的标签。
 */
export function AddToMixcutModal({
  open,
  assets,
  categories,
  tags,
  products,
  folders,
  initialProductId = '',
  initialFolderId = '',
  busy,
  mode = 'full',
  lockLocation = false,
  onClose,
  onConfirm,
}: AddToMixcutModalProps) {
  const pickingLocation = mode === 'location';
  const [categoryId, setCategoryId] = useState(categories[0]?.id ?? '');
  const [tagIds, setTagIds] = useState<string[]>([]);
  const [productId, setProductId] = useState(initialProductId);
  const [folderId, setFolderId] = useState(initialProductId ? initialFolderId : '');

  useEffect(() => {
    if (!open) return;
    setCategoryId(categories[0]?.id ?? '');
    setTagIds([]);
    setProductId(initialProductId);
    // 没有产品就没有合法目录；外部传入的目录位置只在产品内生效。
    setFolderId(initialProductId ? initialFolderId : '');
  }, [open, categories, initialProductId, initialFolderId]);

  const folderRows = useMemo(() => flattenFolders(folders), [folders]);
  const unclassified = !categoryId;
  const categoryTags = useMemo(
    () => (categoryId ? tags.filter((tag) => tag.categoryId === categoryId) : []),
    [categoryId, tags],
  );

  const folderOptions = useMemo(
    () => [
      { value: '', label: productId ? '未归档（产品根目录）' : '先选择产品' },
      ...folderRows
        .filter(({ folder }) => folder.productId === productId)
        .map(({ folder, depth }) => ({
          value: folder.id,
          label: `${'　'.repeat(depth)}${folder.name}`,
        })),
    ],
    [folderRows, productId],
  );

  /* 只读位置：产品/目录的名字在这里说清，空串分别是「未归属产品 / 未归档」。 */
  const locationText = `${
    productId
      ? (products.find((product) => product.id === productId)?.name ?? '未知产品')
      : '未归属产品'
  } / ${
    folderId
      ? (folderRows.find(({ folder }) => folder.id === folderId)?.folder.name ?? '未知目录')
      : '未归档（产品根目录）'
  }`;

  const locationFields = (
    <div className="grid grid-cols-2 gap-2">
      <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
        <span>产品</span>
        <Select
          block
          aria-label="产品"
          value={productId}
          options={[
            { value: '', label: '未归属产品' },
            ...products.map((product) => ({
              value: product.id,
              label: product.archived ? `${product.name}（已归档）` : product.name,
            })),
          ]}
          onChange={(event) => {
            setProductId(event.target.value);
            // 换产品后旧目录必然不属于新产品，直接清空，别让用户以为还选着。
            setFolderId('');
          }}
        />
      </div>
      <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
        <span>目录</span>
        <Select
          block
          aria-label="目录"
          value={folderId}
          disabled={!productId}
          options={folderOptions}
          onChange={(event) => setFolderId(event.target.value)}
        />
      </div>
    </div>
  );

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={pickingLocation ? '选择加入位置' : '加入剪辑素材库'}
      width={520}
    >
      <div className="flex flex-col gap-4 p-4.5">
        <p className="text-meta text-ink-mute">
          {pickingLocation
            ? '先确定产品与目录。下一步再挑素材，已经在该位置的素材不会再出现。'
            : `已选 ${assets.length} 条素材。可以选一个类别全部按这个类别加入，也可以暂不分类；产品、目录和标签可选。`}
        </p>

        {lockLocation && !pickingLocation ? (
          <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
            <span>位置</span>
            <span className="text-meta text-ink">{locationText}</span>
          </div>
        ) : (
          locationFields
        )}

        {!pickingLocation && (
          <>
            <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
              <span>类别</span>
              <Select
                block
                aria-label="类别"
                value={categoryId}
                options={[
                  ...categories.map((category) => ({
                    value: category.id,
                    label: category.name,
                  })),
                  { value: '', label: '暂不分类' },
                ]}
                onChange={(event) => {
                  setCategoryId(event.target.value);
                  // 标签属于旧类别：换类别（或转未分类）后原选择不再成立。
                  setTagIds([]);
                }}
              />
              {unclassified && (
                <span className="text-meta text-ink-mute">
                  暂不分类的素材没有标签，之后可以在剪辑素材库里手动补类别，或用 AI 分类。
                </span>
              )}
            </div>

            {unclassified ? null : categoryTags.length > 0 ? (
              <div className="flex flex-col gap-1.5 text-xs text-ink-soft">
                标签
                <div className="flex flex-wrap gap-1.5">
                  {categoryTags.map((tag) => {
                    const checked = tagIds.includes(tag.id);
                    return (
                      <button
                        key={tag.id}
                        type="button"
                        aria-pressed={checked}
                        onClick={() =>
                          setTagIds((current) =>
                            checked
                              ? current.filter((id) => id !== tag.id)
                              : [...current, tag.id],
                          )
                        }
                      >
                        <Chip tone={checked ? 'primary' : 'default'}>{tag.name}</Chip>
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : (
              <p className="text-meta text-ink-mute">这个类别还没有标签，直接加入即可。</p>
            )}
          </>
        )}

        <div className="flex justify-end gap-2">
          <Button onClick={onClose} disabled={busy}>
            取消
          </Button>
          {pickingLocation ? (
            <Button
              variant="primary"
              onClick={() => onConfirm('', [], productId, folderId)}
            >
              下一步：选择素材
            </Button>
          ) : (
            <Button
              variant="primary"
              loading={busy}
              onClick={() => onConfirm(categoryId, tagIds, productId, folderId)}
            >
              加入
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}