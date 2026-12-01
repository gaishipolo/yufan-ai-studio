import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Archive, Folder, Library, Plus, Settings2, X } from 'lucide-react';
import type { LibraryAssetOut } from '@/shared/api/schema';
import { useCan } from '@/shared/access/use-access';
import { LibraryPicker } from '@/entities/library/ui/LibraryPicker';
import {
  useAddMixcutAssets,
  useBulkMixcutAssets,
  useMixcutAssets,
  useMixcutTaxonomy,
  useRemoveMixcutAsset,
} from '@/entities/mixcut/api/mixcut.queries';
import { AddToMixcutModal } from '@/features/mixcut/ui/AddToMixcutModal';
import { AssetDetailModal } from '@/features/mixcut/ui/AssetDetailModal';
import { MixcutSidebar } from '@/features/mixcut/ui/MixcutSidebar';
import { TaxonomyManagerModal } from '@/features/mixcut/ui/TaxonomyManagerModal';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { formatDuration } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  Chip,
  ConfirmDialog,
  CoverImage,
  EmptyState,
  Modal,
  PageHeader,
  Pager,
  SearchInput,
  Select,
} from '@/shared/ui';

const PAGE_SIZE = 24;
const INVALID_TAB = 'invalid';

export default function MixcutAssetsPage() {
  const [params, setParams] = useSearchParams();
  const categoryId = params.get('category') ?? 'all';
  const isInvalidTab = categoryId === INVALID_TAB;
  const tagIds = useMemo(
    () => (params.get('tags') ?? '').split(',').filter(Boolean),
    [params],
  );
  const q = params.get('q') ?? '';
  const debouncedQ = useDebouncedValue(q, 250);
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1);

  const canManage = useCan('mixcut:asset:manage');
  const canManageTaxonomy = useCan('mixcut:taxonomy:manage');
  const taxonomy = useMixcutTaxonomy();
  const list = useMixcutAssets({
    categoryId: isInvalidTab || categoryId === 'all' ? undefined : categoryId,
    tagIds: tagIds.length ? tagIds : undefined,
    q: debouncedQ || undefined,
    invalid: isInvalidTab ? true : false,
    page,
    pageSize: PAGE_SIZE,
  });
  const add = useAddMixcutAssets();
  const remove = useRemoveMixcutAsset();
  const bulk = useBulkMixcutAssets();

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkCategory, setBulkCategory] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pending, setPending] = useState<LibraryAssetOut[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [taxonomyOpen, setTaxonomyOpen] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<string | 'selected' | null>(null);
  const [bulkTagMode, setBulkTagMode] = useState<'addTags' | 'removeTags' | null>(null);
  const [bulkTagIds, setBulkTagIds] = useState<string[]>([]);

  const categories = useMemo(() => taxonomy.data?.categories ?? [], [taxonomy.data?.categories]);
  const tags = taxonomy.data?.tags ?? [];
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );
  const sidebarItems = useMemo(
    () => [
      {
        value: 'all',
        label: '全部',
        count:
          !isInvalidTab && categoryId === 'all' && !q && !tagIds.length
            ? total
            : undefined,
      },
      ...categories.map((category) => ({
        value: category.id,
        label: category.name,
        count: category.assetCount,
      })),
      { value: INVALID_TAB, label: '失效' },
    ],
    [categories, categoryId, isInvalidTab, q, tagIds.length, total],
  );

  const resetSelection = () => setSelected(new Set());

  const updateParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== 'page') next.delete('page');
    resetSelection();
    setParams(next, { replace: true });
  };

  const toggleTag = (tagId: string) => {
    const next = new Set(tagIds);
    if (next.has(tagId)) next.delete(tagId);
    else next.add(tagId);
    updateParam('tags', [...next].join(','));
  };

  const toggleSelected = (id: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const runBulk = (
    action: 'setCategory' | 'remove' | 'addTags' | 'removeTags',
    options: { categoryId?: string; tagIds?: string[] } = {},
  ) => {
    if (selected.size === 0) return;
    bulk.mutate(
      {
        libraryAssetIds: [...selected],
        action,
        categoryId: options.categoryId,
        tagIds: options.tagIds ?? [],
      },
      {
        onSuccess: (result) => {
          toast(`已处理 ${result.affected} 条`);
          resetSelection();
        },
        onError: (error) => toast(error instanceof Error ? error.message : '操作失败'),
      },
    );
  };

  const openBulkTags = (mode: 'addTags' | 'removeTags') => {
    setBulkTagIds([]);
    setBulkTagMode(mode);
  };

  const applyBulkTags = () => {
    if (!bulkTagMode || bulkTagIds.length === 0) return;
    const mode = bulkTagMode;
    const ids = [...bulkTagIds];
    setBulkTagMode(null);
    setBulkTagIds([]);
    runBulk(mode, { tagIds: ids });
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="剪辑素材库"
        meta={`${total} 条`}
        actions={
          <div className="flex gap-1.5">
            {canManageTaxonomy && (
              <Button icon={<Settings2 size={14} />} onClick={() => setTaxonomyOpen(true)}>
                管理类别/标签
              </Button>
            )}
            {canManage && (
              <Button
                variant="primary"
                icon={<Plus size={14} />}
                onClick={() => setPickerOpen(true)}
              >
                从素材库添加
              </Button>
            )}
          </div>
        }
      />

      <div className="flex flex-col gap-4 xl:grid xl:grid-cols-[190px_minmax(0,1fr)] xl:items-start">
        <MixcutSidebar
          title="类别"
          items={sidebarItems}
          value={categoryId}
          onChange={(value) => updateParam('category', value === 'all' ? '' : value)}
        >
          {tags.length > 0 && (
            <>
              <p className="text-micro font-semibold tracking-[.1em] text-ink-mute">标签</p>
              <div className="flex flex-wrap gap-1">
                {tags.map((tag) => (
                  <button key={tag.id} type="button" onClick={() => toggleTag(tag.id)}>
                    <Chip tone={tagIds.includes(tag.id) ? 'primary' : 'default'}>
                      {tag.name} {tag.assetCount}
                    </Chip>
                  </button>
                ))}
              </div>
            </>
          )}
        </MixcutSidebar>

        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              aria-label="搜索剪辑素材"
              value={q}
              placeholder="搜索素材名…"
              onChange={(event) => updateParam('q', event.target.value)}
              wrapperClassName="w-56"
            />
            <div className="ml-auto flex gap-1.5">
              <Button
                size="sm"
                variant="ghost"
                icon={<Archive size={13} />}
                disabled
                title="后续支持"
              >
                回收站
              </Button>
              <Button
                size="sm"
                variant="ghost"
                icon={<Folder size={13} />}
                disabled
                title="后续支持"
              >
                文件夹
              </Button>
            </div>
          </div>

          {canManage && selected.size > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-panel border border-line bg-panel-soft px-3 py-2 text-xs">
              <span className="font-semibold text-ink">已选 {selected.size} 条</span>
              <Select
                value={bulkCategory}
                options={[
                  { value: '', label: '选类别…' },
                  ...categories.map((category) => ({
                    value: category.id,
                    label: category.name,
                  })),
                ]}
                onChange={(event) => setBulkCategory(event.target.value)}
              />
              <Button
                size="sm"
                disabled={!bulkCategory || bulk.isPending}
                onClick={() => runBulk('setCategory', { categoryId: bulkCategory })}
              >
                设类别
              </Button>
              <Button
                size="sm"
                disabled={bulk.isPending || tags.length === 0}
                onClick={() => openBulkTags('addTags')}
              >
                加标签
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={bulk.isPending || tags.length === 0}
                onClick={() => openBulkTags('removeTags')}
              >
                去标签
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={bulk.isPending}
                onClick={() => setConfirmRemove('selected')}
              >
                移出剪辑库
              </Button>
              <Button size="sm" variant="ghost" onClick={resetSelection}>
                取消选择
              </Button>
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
                  role="button"
                  tabIndex={0}
                  onClick={() => setDetailId(asset.libraryAssetId)}
                  onKeyDown={(event) => {
                    if (event.target !== event.currentTarget) return;
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault();
                      setDetailId(asset.libraryAssetId);
                    }
                  }}
                  className="group flex cursor-pointer flex-col overflow-hidden rounded-panel border border-line bg-panel hover:border-ink-soft"
                >
                  <div className="relative">
                    <CoverImage
                      src={asset.coverUrl ?? undefined}
                      seed={asset.libraryAssetId}
                      alt={asset.name}
                      className="aspect-video w-full"
                    />
                    {canManage && (
                      <input
                        type="checkbox"
                        aria-label={`选择 ${asset.name}`}
                        checked={selected.has(asset.libraryAssetId)}
                        onClick={(event) => event.stopPropagation()}
                        onChange={() => toggleSelected(asset.libraryAssetId)}
                        className="absolute left-2 top-2 h-4 w-4 accent-primary"
                      />
                    )}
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
                          onClick={(event) => {
                            event.stopPropagation();
                            setConfirmRemove(asset.libraryAssetId);
                          }}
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
                resetSelection();
                setParams(paramsNext, { replace: true });
              }}
            />
          )}
        </div>
      </div>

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

      <TaxonomyManagerModal
        open={taxonomyOpen}
        categories={categories}
        tags={tags}
        onClose={() => setTaxonomyOpen(false)}
      />

      <AssetDetailModal
        open={!!detailId}
        assetId={detailId}
        categories={categories}
        tags={tags}
        canManage={canManage}
        onClose={() => setDetailId(null)}
      />

      <Modal
        open={!!bulkTagMode}
        onClose={() => setBulkTagMode(null)}
        title={bulkTagMode === 'removeTags' ? '批量去标签' : '批量加标签'}
        width={480}
      >
        <div className="flex flex-col gap-3 p-4.5">
          <p className="text-meta text-ink-mute">
            已选 {selected.size} 条素材。选择要
            {bulkTagMode === 'removeTags' ? '移除' : '添加'}的标签。
          </p>
          <div className="flex flex-wrap gap-1.5">
            {tags.map((tag) => (
              <button
                key={tag.id}
                type="button"
                onClick={() =>
                  setBulkTagIds((current) =>
                    current.includes(tag.id)
                      ? current.filter((id) => id !== tag.id)
                      : [...current, tag.id],
                  )
                }
              >
                <Chip tone={bulkTagIds.includes(tag.id) ? 'primary' : 'default'}>
                  {tag.name}
                </Chip>
              </button>
            ))}
          </div>
          <div className="flex justify-end gap-2">
            <Button onClick={() => setBulkTagMode(null)}>取消</Button>
            <Button
              variant="primary"
              disabled={bulkTagIds.length === 0}
              loading={bulk.isPending}
              onClick={applyBulkTags}
            >
              应用
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!confirmRemove}
        title={confirmRemove === 'selected' ? '把选中的素材移出剪辑库？' : '把这条素材移出剪辑库？'}
        description="只删除剪辑库里的分类与标签引用，不会删除素材库原片。"
        details={[
          {
            label: '数量',
            value: confirmRemove === 'selected' ? `${selected.size} 条` : '1 条',
          },
        ]}
        confirmTone="danger"
        confirmLabel="移出"
        busy={bulk.isPending || remove.isPending}
        onCancel={() => setConfirmRemove(null)}
        onConfirm={() => {
          if (!confirmRemove) return;
          if (confirmRemove === 'selected') {
            runBulk('remove');
            setConfirmRemove(null);
            return;
          }
          remove.mutate(confirmRemove, {
            onSuccess: () => toast('已移出剪辑素材库'),
            onSettled: () => setConfirmRemove(null),
          });
        }}
      />
    </div>
  );
}