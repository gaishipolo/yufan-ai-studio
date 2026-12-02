import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Archive,
  Folder,
  FolderOpen,
  Library,
  Package,
  Plus,
  Settings2,
  X,
} from 'lucide-react';
import type { LibraryAssetOut, MixcutAssetOut } from '@/shared/api/schema';
import { useCan } from '@/shared/access/use-access';
import { LibraryPicker } from '@/entities/library/ui/LibraryPicker';
import {
  useAddMixcutAssets,
  useBulkMixcutAssets,
  useMixcutAssets,
  useMixcutFolders,
  useMixcutProducts,
  useMixcutTaxonomy,
  useRemoveMixcutAsset,
} from '@/entities/mixcut/api/mixcut.queries';
import { AddToMixcutModal } from '@/features/mixcut/ui/AddToMixcutModal';
import { AssetDetailModal } from '@/features/mixcut/ui/AssetDetailModal';
import { FolderManagerModal } from '@/features/mixcut/ui/FolderManagerModal';
import { FolderTreePanel } from '@/features/mixcut/ui/FolderTreePanel';
import { MixcutSidebar } from '@/features/mixcut/ui/MixcutSidebar';
import { ProductManagerModal } from '@/features/mixcut/ui/ProductManagerModal';
import { TaxonomyManagerModal } from '@/features/mixcut/ui/TaxonomyManagerModal';
import { flattenFolders, folderBreadcrumb } from '@/features/mixcut/model/folderTree';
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
const UNFILED = 'unfiled';
/** 批量下拉里的「未归属 / 未归档」哨兵：空字符串留给「还没选」。 */
const CLEAR = '__clear';

type BulkAction =
  | 'setCategory'
  | 'remove'
  | 'addTags'
  | 'removeTags'
  | 'setProduct'
  | 'moveFolder';

/** 素材库的浏览位置：产品卡片墙 / 产品内目录 / 两个「未归属」视图 / 全量 / 失效。 */
type LocationView = 'products' | 'product' | 'all' | 'unassigned' | 'unfiled' | 'invalid';

const LOCATION_ITEMS: { value: LocationView; label: string; icon: typeof Package }[] = [
  { value: 'products', label: '全部产品', icon: Package },
  { value: 'all', label: '全部引用', icon: Library },
  { value: 'unassigned', label: '未归属', icon: Folder },
  { value: 'unfiled', label: '未归档', icon: FolderOpen },
  { value: 'invalid', label: '失效', icon: Archive },
];

export default function MixcutAssetsPage() {
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as LocationView | null) ?? 'products';
  const productId = params.get('product') ?? '';
  const folderParam = params.get('folder') ?? '';
  const categoryId = params.get('category') ?? 'all';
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
  const products = useMixcutProducts();
  const inProduct = view === 'product' && !!productId;
  // 产品墙不需要目录树：别在产品墙顺手拉一次全量文件夹
  const folders = useMixcutFolders(inProduct ? productId : undefined, { enabled: inProduct });
  const showsGrid = view !== 'products';

  const list = useMixcutAssets(
    {
      ...(inProduct ? { productId } : {}),
      ...(inProduct && folderParam && folderParam !== UNFILED
        ? { folderId: folderParam }
        : {}),
      ...(inProduct && folderParam === UNFILED ? { unfiled: true } : {}),
      ...(view === 'unassigned' ? { unassignedProduct: true } : {}),
      ...(view === 'unfiled' ? { unfiled: true } : {}),
      ...(view === 'invalid' ? { invalid: true } : { invalid: false }),
      categoryId: categoryId === 'all' ? undefined : categoryId,
      tagIds: tagIds.length ? tagIds : undefined,
      q: debouncedQ || undefined,
      page,
      pageSize: PAGE_SIZE,
    },
    // 产品卡片墙不查引用列表：空库进来不该顺手打一次列表接口
    { enabled: showsGrid },
  );
  const add = useAddMixcutAssets();
  const remove = useRemoveMixcutAsset();
  const bulk = useBulkMixcutAssets();

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkCategory, setBulkCategory] = useState('');
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pending, setPending] = useState<LibraryAssetOut[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [taxonomyOpen, setTaxonomyOpen] = useState(false);
  const [productsOpen, setProductsOpen] = useState(false);
  const [foldersOpen, setFoldersOpen] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<string | 'selected' | null>(null);
  const [bulkTagMode, setBulkTagMode] = useState<'addTags' | 'removeTags' | null>(null);
  const [bulkTagIds, setBulkTagIds] = useState<string[]>([]);
  const [bulkProduct, setBulkProduct] = useState('');
  const [bulkFolder, setBulkFolder] = useState('');
  // 入库弹窗要按产品过滤目录：只在弹窗打开时拉一次全量，产品墙不为此多打接口。
  const allFolders = useMixcutFolders(undefined, { enabled: addOpen });

  const categories = useMemo(() => taxonomy.data?.categories ?? [], [taxonomy.data?.categories]);
  const tags = taxonomy.data?.tags ?? [];
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const productRows = products.data ?? [];
  const folderRows = useMemo(() => flattenFolders(folders.data ?? []), [folders.data]);
  const activeProduct = productRows.find((product) => product.id === productId);
  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );
  const folderName = useMemo(
    () => new Map(folderRows.map((row) => [row.folder.id, row.folder.name])),
    [folderRows],
  );
  const breadcrumb = useMemo(
    () =>
      folderBreadcrumb(
        folderRows.map((row) => row.folder),
        folderParam === UNFILED ? '' : folderParam,
      ),
    [folderParam, folderRows],
  );

  const sidebarItems = useMemo(
    () =>
      LOCATION_ITEMS.map((item) => ({
        value: item.value,
        label: item.label,
        count:
          item.value === 'products'
            ? products.data?.length
            : item.value === view && !q && !tagIds.length && categoryId === 'all'
              ? total
              : undefined,
      })),
    [categoryId, products.data?.length, q, tagIds.length, total, view],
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

  const updateParams = (values: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    next.delete('page');
    resetSelection();
    setParams(next, { replace: true });
  };

  const toggleTag = (tagId: string) => {
    const next = new Set(tagIds);
    if (next.has(tagId)) next.delete(tagId);
    else next.add(tagId);
    updateParam('tags', [...next].join(','));
  };

  const toggleSelected = (referenceId: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(referenceId)) next.delete(referenceId);
      else next.add(referenceId);
      return next;
    });
  };

  const runBulk = (
    action: BulkAction,
    options: {
      categoryId?: string;
      tagIds?: string[];
      productId?: string;
      folderId?: string;
    } = {},
  ) => {
    if (selected.size === 0) return;
    bulk.mutate(
      {
        assetIds: [...selected],
        action,
        categoryId: options.categoryId,
        tagIds: options.tagIds ?? [],
        productId: options.productId,
        folderId: options.folderId,
      },
      {
        onSuccess: (result) => {
          toast(`已处理 ${result.affected} 条`);
          resetSelection();
          setBulkProduct('');
          setBulkFolder('');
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

  const emptyText = () => {
    if (q || tagIds.length || categoryId !== 'all') {
      return { title: '没有匹配的素材', description: '换个类别、标签或关键词试试。' };
    }
    if (view === 'unassigned') {
      return {
        title: '没有未归属的素材',
        description: '素材加入剪辑库时选了产品就会归到那个产品下；这里放还没归属的。',
      };
    }
    if (view === 'unfiled') {
      return {
        title: '没有未归档的素材',
        description: '这里列出还没放进任何目录的引用。',
      };
    }
    if (view === 'invalid') {
      return {
        title: '没有失效的素材',
        description: '原片被删除或进回收站后，这里能看到对应的引用。',
      };
    }
    if (inProduct) {
      return {
        title: '这个位置还没有素材',
        description: '换一个目录，或者从素材库添加素材到这个产品。',
      };
    }
    return {
      title: '剪辑素材库还是空的',
      description: '从素材库挑选视频或图片，设好类别后就能在这里管理。',
    };
  };

  const renderCard = (asset: MixcutAssetOut) => {
    const where = asset.folderId
      ? (folderName.get(asset.folderId) ?? '目录')
      : asset.productId
        ? '未归档'
        : '未归属产品';
    return (
      <div
        key={asset.id}
        role="button"
        tabIndex={0}
        onClick={() => setDetailId(asset.id)}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return;
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            setDetailId(asset.id);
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
              checked={selected.has(asset.id)}
              onClick={(event) => event.stopPropagation()}
              onChange={() => toggleSelected(asset.id)}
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
                  setConfirmRemove(asset.id);
                }}
              >
                <X size={13} />
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-meta text-ink-mute">
            <Chip>{categoryName.get(asset.categoryId) ?? '未分类'}</Chip>
            <Chip>{where}</Chip>
            <span>{asset.durationSec ? formatDuration(asset.durationSec) : '—'}</span>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="剪辑素材库"
        meta={view === 'products' ? `${productRows.length} 个产品` : `${total} 条引用`}
        actions={
          <div className="flex gap-1.5">
            {canManageTaxonomy && (
              <Button icon={<Package size={14} />} onClick={() => setProductsOpen(true)}>
                管理产品
              </Button>
            )}
            {canManageTaxonomy && (
              <Button icon={<Settings2 size={14} />} onClick={() => setTaxonomyOpen(true)}>
                管理类别/标签
              </Button>
            )}
            {canManage && showsGrid && (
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
        <div className="flex flex-col gap-3">
          <MixcutSidebar
            title="位置"
            items={sidebarItems}
            value={view}
            onChange={(value) => {
              if (value === 'product') return;
              updateParams({ view: value === 'products' ? '' : value, product: '', folder: '' });
            }}
          />

          {inProduct && (
            <FolderTreePanel
              folders={folders.data ?? []}
              value={folderParam}
              onChange={(value) => updateParam('folder', value)}
              canManage={canManageTaxonomy}
              onManage={() => setFoldersOpen(true)}
            />
          )}

          {showsGrid && (
            <MixcutSidebar
              title="类别"
              items={[
                { value: 'all', label: '全部类别' },
                ...categories.map((category) => ({
                  value: category.id,
                  label: category.name,
                  count: category.assetCount,
                })),
              ]}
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
          )}
        </div>

        <div className="flex min-w-0 flex-col gap-3">
          {view === 'products' ? (
            products.isLoading ? (
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
                {Array.from({ length: 4 }, (_, index) => (
                  <div key={index} className="h-28 animate-pulse rounded-panel bg-panel-soft" />
                ))}
              </div>
            ) : productRows.length === 0 ? (
              <EmptyState
                icon={<Package size={28} />}
                title="还没有产品"
                description="产品用来给混剪素材分组，一张工单只混一个产品。先建一个产品，再在它下面建目录、归档素材。"
                action={
                  <Button
                    variant="primary"
                    disabled={!canManageTaxonomy}
                    title={canManageTaxonomy ? undefined : '需要产品管理权限'}
                    onClick={() => setProductsOpen(true)}
                  >
                    新建产品
                  </Button>
                }
              />
            ) : (
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
                {productRows.map((product) => (
                  <button
                    key={product.id}
                    type="button"
                    onClick={() => updateParams({ view: 'product', product: product.id })}
                    className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-3 text-left hover:border-ink-soft"
                  >
                    <span className="flex items-center gap-2 text-xs font-semibold text-ink">
                      <Package size={14} className="text-ink-mute" />
                      <span className="min-w-0 truncate">{product.name}</span>
                      {product.archived && <Chip>已归档</Chip>}
                    </span>
                    <span className="text-meta text-ink-mute">
                      {product.assetCount ?? 0} 条引用 · {product.folderCount ?? 0} 个目录
                    </span>
                  </button>
                ))}
              </div>
            )
          ) : (
            <>
              {inProduct && (
                <nav
                  aria-label="当前位置"
                  className="flex flex-wrap items-center gap-1.5 text-xs"
                >
                  <button
                    type="button"
                    className="text-ink-mute hover:text-ink"
                    onClick={() => updateParams({ view: '', product: '', folder: '' })}
                  >
                    全部产品
                  </button>
                  <span className="text-ink-mute">/</span>
                  <button
                    type="button"
                    className="text-ink-mute hover:text-ink"
                    onClick={() => updateParam('folder', '')}
                  >
                    {activeProduct?.name ?? '未知产品'}
                  </button>
                  {breadcrumb.map((folder) => (
                    <span key={folder.id} className="flex items-center gap-1.5">
                      <span className="text-ink-mute">/</span>
                      {folder.id === folderParam ? (
                        <span className="font-semibold text-ink">{folder.name}</span>
                      ) : (
                        <button
                          type="button"
                          className="text-ink-mute hover:text-ink"
                          onClick={() => updateParam('folder', folder.id)}
                        >
                          {folder.name}
                        </button>
                      )}
                    </span>
                  ))}
                  {folderParam === UNFILED && (
                    <span className="flex items-center gap-1.5">
                      <span className="text-ink-mute">/</span>
                      <span className="font-semibold text-ink">未归档</span>
                    </span>
                  )}
                </nav>
              )}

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
                  <Select
                    aria-label="批量设产品"
                    value={bulkProduct}
                    options={[
                      { value: '', label: '设产品…' },
                      { value: CLEAR, label: '未归属产品' },
                      ...productRows.map((product) => ({
                        value: product.id,
                        label: product.name,
                      })),
                    ]}
                    onChange={(event) => setBulkProduct(event.target.value)}
                  />
                  <Button
                    size="sm"
                    disabled={!bulkProduct || bulk.isPending}
                    onClick={() =>
                      runBulk('setProduct', {
                        productId: bulkProduct === CLEAR ? '' : bulkProduct,
                      })
                    }
                  >
                    设产品
                  </Button>
                  {inProduct && (
                    <>
                      <Select
                        aria-label="批量移动目录"
                        value={bulkFolder}
                        options={[
                          { value: '', label: '移动到…' },
                          { value: CLEAR, label: '未归档' },
                          ...folderRows.map(({ folder, depth }) => ({
                            value: folder.id,
                            label: `${'　'.repeat(depth)}${folder.name}`,
                          })),
                        ]}
                        onChange={(event) => setBulkFolder(event.target.value)}
                      />
                      <Button
                        size="sm"
                        disabled={!bulkFolder || bulk.isPending}
                        onClick={() =>
                          runBulk('moveFolder', {
                            folderId: bulkFolder === CLEAR ? '' : bulkFolder,
                          })
                        }
                      >
                        移动
                      </Button>
                    </>
                  )}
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
                  title={emptyText().title}
                  description={emptyText().description}
                  action={
                    canManage && view === 'all' && !q && !tagIds.length && categoryId === 'all' ? (
                      <Button variant="primary" onClick={() => setPickerOpen(true)}>
                        从素材库添加
                      </Button>
                    ) : null
                  }
                />
              ) : (
                <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
                  {items.map(renderCard)}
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
            </>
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
        products={productRows}
        folders={allFolders.data ?? []}
        initialProductId={inProduct ? productId : ''}
        initialFolderId={folderParam && folderParam !== UNFILED ? folderParam : ''}
        busy={add.isPending}
        onClose={() => setAddOpen(false)}
        onConfirm={(nextCategoryId, nextTagIds, nextProductId, nextFolderId) => {
          add.mutate(
            {
              libraryAssetIds: pending.map((asset) => asset.id),
              categoryId: nextCategoryId,
              tagIds: nextTagIds,
              productId: nextProductId,
              folderId: nextFolderId,
            },
            {
              onSuccess: (result) => {
                toast(
                  result.skipped
                    ? `加入 ${result.added} 条，${result.skipped} 条重复`
                    : `已加入 ${result.added} 条`,
                );
                setAddOpen(false);
                setPending([]);
              },
            },
          );
        }}
      />

      <ProductManagerModal
        open={productsOpen}
        products={productRows}
        onClose={() => setProductsOpen(false)}
      />

      <FolderManagerModal
        open={foldersOpen}
        productId={productId}
        folders={folders.data ?? []}
        onClose={() => setFoldersOpen(false)}
      />

      <TaxonomyManagerModal
        open={taxonomyOpen}
        categories={categories}
        tags={tags}
        onClose={() => setTaxonomyOpen(false)}
      />

      <AssetDetailModal
        open={!!detailId}
        referenceId={detailId}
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
        description="只删除剪辑库里的这条引用（组织关系），不会删除素材库原片，也不影响同一原片在其他位置的引用。"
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