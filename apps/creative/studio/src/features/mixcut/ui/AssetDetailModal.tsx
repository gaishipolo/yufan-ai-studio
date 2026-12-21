import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import {
  useMixcutAssetDetail,
  useMixcutAssetVideo,
  usePatchMixcutAsset,
} from '@app/entities/mixcut/api/mixcut.queries';
import { formatDuration } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, Modal, Notice, ProtectedCoverImage, Select } from '@/shared/ui';
import { TagChipPicker } from './TagChipPicker';

interface AssetDetailModalProps {
  open: boolean;
  /** 引用 id：详情与改类别/标签都按它定位 */
  referenceId: string | null;
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  canManage: boolean;
  /** 素材在目录树里的位置（如「春装 / F2」）；空串或缺省时不显示这一行 */
  location?: string;
  onClose: () => void;
}

export function AssetDetailModal({
  open,
  referenceId,
  categories,
  tags,
  canManage,
  location,
  onClose,
}: AssetDetailModalProps) {
  const detail = useMixcutAssetDetail(open ? referenceId : null);
  const patch = usePatchMixcutAsset();
  const navigate = useNavigate();
  const [categoryId, setCategoryId] = useState('');
  const [tagIds, setTagIds] = useState<string[]>([]);

  useEffect(() => {
    if (!detail.data) return;
    // 空串 = 未分类：下拉里显示「未分类」，保存时必须先选具体类别。
    setCategoryId(detail.data.categoryId ?? '');
    setTagIds(detail.data.tagIds ?? []);
  }, [detail.data]);

  const asset = detail.data;
  const video = useMixcutAssetVideo(
    asset?.kind === 'video' && asset.valid ? (asset.streamUrl ?? null) : null,
  );
  const dirty =
    !!asset &&
    (categoryId !== (asset.categoryId ?? '') ||
      [...tagIds].sort().join(',') !== [...(asset.tagIds ?? [])].sort().join(','));
  const categoryTags = tags.filter((tag) => tag.categoryId === categoryId);

  const changeCategory = (nextCategoryId: string) => {
    setCategoryId(nextCategoryId);
    const allowed = new Set(
      tags
        .filter((tag) => tag.categoryId === nextCategoryId)
        .map((tag) => tag.id),
    );
    setTagIds((current) => current.filter((id) => allowed.has(id)));
  };

  return (
    <Modal open={open} onClose={onClose} title="素材详情" width={620}>
      <div className="flex flex-col gap-3 p-4.5">
        {/* 失败态必须盖住「加载中」：请求已经结束，再转圈就是骗人 */}
        {detail.isError ? (
          <Notice tone="error" title="素材读取失败">
            {detail.error instanceof Error ? detail.error.message : '读取失败'}
          </Notice>
        ) : !asset ? (
          <p className="py-10 text-center text-xs text-ink-mute">加载中…</p>
        ) : (
          <>
            {video.url ? (
              <video
                src={video.url}
                controls
                playsInline
                className="aspect-video w-full rounded-md bg-black"
              >
                <track kind="captions" />
              </video>
            ) : (
              <ProtectedCoverImage
                src={asset.coverUrl ?? undefined}
                seed={asset.libraryAssetId}
                alt={asset.name}
                className="aspect-video w-full rounded-md"
              />
            )}
            <div className="flex items-center justify-between gap-2">
              <span className="min-w-0 truncate text-sm font-semibold text-ink">
                {asset.name}
              </span>
              <span className="text-meta text-ink-mute">
                {asset.durationSec ? formatDuration(asset.durationSec) : '—'}
                {asset.valid ? '' : ' · 已失效'}
              </span>
            </div>

            {location ? (
              <p className="-mt-1 truncate text-xs text-ink-soft" title={location}>
                位置：{location}
              </p>
            ) : null}

            {canManage ? (
              <>
                <div className="flex items-center gap-2 text-xs text-ink-soft">
                  <span>类别</span>
                  <Select
                    aria-label="类别"
                    value={categoryId}
                    options={[
                      // 只有本来就未分类的素材才显示这个占位项：已分类素材的
                      // 下拉保持原样，避免出现一个「选了也存不了」的选项。
                      ...(asset.categoryId ? [] : [{ value: '', label: '未分类' }]),
                      ...categories.map((category) => ({
                        value: category.id,
                        label: category.name,
                      })),
                    ]}
                    onChange={(event) => changeCategory(event.target.value)}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-ink-soft">标签</span>
                  <TagChipPicker
                    tags={categoryTags}
                    value={tagIds}
                    onChange={setTagIds}
                    emptyText={
                      categoryId ? '这个类别还没有标签' : '未分类素材没有标签，先设置类别'
                    }
                  />
                </div>
              </>
            ) : (
              <div className="flex flex-wrap items-center gap-1.5">
                <Chip>
                  {categories.find((category) => category.id === asset.categoryId)?.name ??
                    '未分类'}
                </Chip>
                {(asset.tagIds ?? []).map((tagId) => (
                  <Chip key={tagId}>
                    {tags.find((tag) => tag.id === tagId)?.name ?? tagId}
                  </Chip>
                ))}
              </div>
            )}

            <div className="flex justify-end gap-2">
              <Button
                onClick={() => {
                  onClose();
                  // 素材库原片深链仍用原片 id（素材库只认它）
                  navigate(`/library?asset=${asset.libraryAssetId}`);
                }}
              >
                打开原素材库
              </Button>
              <Button onClick={onClose}>关闭</Button>
              {canManage && (
                <Button
                  variant="primary"
                  disabled={!dirty || !categoryId || patch.isPending}
                  loading={patch.isPending}
                  onClick={() =>
                    patch.mutate(
                      { id: asset.id, body: { categoryId, tagIds } },
                      {
                        onSuccess: () => toast('已更新分类与标签'),
                        onError: (error) =>
                          toast(error instanceof Error ? error.message : '保存失败'),
                      },
                    )
                  }
                >
                  保存
                </Button>
              )}
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}