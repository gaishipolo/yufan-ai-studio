import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Library, Plus, X } from 'lucide-react';
import type { LibraryAssetOut } from '@/shared/api/schema';
import { useCan } from '@/shared/access/use-access';
import { LibraryPicker } from '@/entities/library/ui/LibraryPicker';
import {
  useAddMixcutAssets,
  useMixcutAssets,
  useMixcutTaxonomy,
  useRemoveMixcutAsset,
} from '@/entities/mixcut/api/mixcut.queries';
import { AddToMixcutModal } from '@/features/mixcut/ui/AddToMixcutModal';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { formatDuration } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  Chip,
  CoverImage,
  EmptyState,
  PageHeader,
  Pager,
  SearchInput,
  Tabs,
} from '@/shared/ui';

const PAGE_SIZE = 24;

export default function MixcutAssetsPage() {
  const [params, setParams] = useSearchParams();
  const categoryId = params.get('category') ?? 'all';
  const tagIds = useMemo(
    () => (params.get('tags') ?? '').split(',').filter(Boolean),
    [params],
  );
  const q = params.get('q') ?? '';
  const debouncedQ = useDebouncedValue(q, 250);
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1);

  const canManage = useCan('mixcut:asset:manage');
  const taxonomy = useMixcutTaxonomy();
  const list = useMixcutAssets({
    categoryId: categoryId === 'all' ? undefined : categoryId,
    tagIds: tagIds.length ? tagIds : undefined,
    q: debouncedQ || undefined,
    page,
    pageSize: PAGE_SIZE,
  });
  const add = useAddMixcutAssets();
  const remove = useRemoveMixcutAsset();

  const [pickerOpen, setPickerOpen] = useState(false);
  const [pending, setPending] = useState<LibraryAssetOut[]>([]);
  const [addOpen, setAddOpen] = useState(false);

  const categories = useMemo(() => taxonomy.data?.categories ?? [], [taxonomy.data?.categories]);
  const tags = taxonomy.data?.tags ?? [];
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );

  const updateParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== 'page') next.delete('page');
    setParams(next, { replace: true });
  };

  const toggleTag = (tagId: string) => {
    const next = new Set(tagIds);
    if (next.has(tagId)) next.delete(tagId);
    else next.add(tagId);
    updateParam('tags', [...next].join(','));
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="剪辑素材库"
        meta={`${total} 条`}
        actions={
          canManage ? (
            <Button variant="primary" icon={<Plus size={14} />} onClick={() => setPickerOpen(true)}>
              从素材库添加
            </Button>
          ) : null
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-2">
        <Tabs
          items={[
            { value: 'all', label: '全部', count: total },
            ...categories.map((category) => ({
              value: category.id,
              label: category.name,
              count: category.assetCount,
            })),
          ]}
          value={categoryId}
          onChange={(value) => updateParam('category', value === 'all' ? '' : value)}
        />
        <SearchInput
          aria-label="搜索剪辑素材"
          value={q}
          placeholder="搜索素材名…"
          onChange={(event) => updateParam('q', event.target.value)}
          wrapperClassName="w-56"
        />
      </div>

      {tags.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-meta text-ink-mute">标签</span>
          {tags.map((tag) => (
            <button key={tag.id} type="button" onClick={() => toggleTag(tag.id)}>
              <Chip tone={tagIds.includes(tag.id) ? 'primary' : 'default'}>
                {tag.name} {tag.assetCount}
              </Chip>
            </button>
          ))}
        </div>
      )}

      {list.isLoading ? (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
          {Array.from({ length: 10 }, (_, index) => (
            <div key={index} className="h-44 animate-pulse rounded-panel bg-panel-soft" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Library size={28} />}
          title={q || tagIds.length || categoryId !== 'all' ? '没有匹配的素材' : '剪辑素材库还是空的'}
          description={
            q || tagIds.length || categoryId !== 'all'
              ? '换个类别、标签或关键词试试。'
              : '从素材库挑选视频或图片，设好类别后就能在这里管理。'
          }
          action={
            canManage && !q && !tagIds.length && categoryId === 'all' ? (
              <Button variant="primary" onClick={() => setPickerOpen(true)}>
                从素材库添加
              </Button>
            ) : null
          }
        />
      ) : (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
          {items.map((asset) => (
            <div
              key={asset.libraryAssetId}
              className="group flex flex-col overflow-hidden rounded-panel border border-line bg-panel"
            >
              <div className="relative">
                <CoverImage
                  src={asset.coverUrl ?? undefined}
                  seed={asset.libraryAssetId}
                  alt={asset.name}
                  className="aspect-video w-full"
                />
                {!asset.valid && (
                  <div className="absolute inset-0 flex items-center justify-center bg-ink/55 text-xs font-semibold text-white">
                    素材已失效
                  </div>
                )}
              </div>
              <div className="flex flex-1 flex-col gap-1.5 p-2.5">
                <div className="flex items-start justify-between gap-2">
                  <span className="min-w-0 truncate text-xs font-semibold text-ink" title={asset.name}>
                    {asset.name}
                  </span>
                  {canManage && (
                    <button
                      type="button"
                      aria-label={`移出 ${asset.name}`}
                      className="shrink-0 rounded p-0.5 text-ink-mute opacity-0 transition-opacity hover:text-danger focus-visible:opacity-100 group-hover:opacity-100"
                      onClick={() =>
                        remove.mutate(asset.libraryAssetId, {
                          onSuccess: () => toast('已移出剪辑素材库'),
                        })
                      }
                    >
                      <X size={13} />
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-1.5 text-meta text-ink-mute">
                  <Chip>{categoryName.get(asset.categoryId) ?? '未分类'}</Chip>
                  <span>{asset.durationSec ? formatDuration(asset.durationSec) : '—'}</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {totalPages > 1 && (
        <Pager
          page={page}
          totalPages={totalPages}
          busy={list.isFetching}
          onChange={(next) => {
            const paramsNext = new URLSearchParams(params);
            paramsNext.set('page', String(next));
            setParams(paramsNext, { replace: true });
          }}
        />
      )}

      <LibraryPicker
        open={pickerOpen}
        title="从素材库加入剪辑库"
        multiple
        kinds={['video', 'image']}
        onClose={() => setPickerOpen(false)}
        onConfirm={(assets) => {
          setPickerOpen(false);
          setPending(assets);
          setAddOpen(assets.length > 0);
        }}
      />

      <AddToMixcutModal
        open={addOpen}
        assets={pending}
        categories={categories}
        tags={tags}
        busy={add.isPending}
        onClose={() => setAddOpen(false)}
        onConfirm={(nextCategoryId, nextTagIds) => {
          add.mutate(
            {
              libraryAssetIds: pending.map((asset) => asset.id),
              categoryId: nextCategoryId,
              tagIds: nextTagIds,
            },
            {
              onSuccess: (result) => {
                toast(
                  result.skipped
                    ? `加入 ${result.added} 条，${result.skipped} 条已在剪辑库`
                    : `已加入 ${result.added} 条`,
                );
                setAddOpen(false);
                setPending([]);
              },
            },
          );
        }}
      />
    </div>
  );
}