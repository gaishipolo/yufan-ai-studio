import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent as ReactDragEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Archive,
  ChevronRight,
  Folder,
  FolderOpen,
  History,
  Layers,
  Library,
  Package,
  Pencil,
  Play,
  Plus,
  Settings2,
  Sparkles,
  Tags,
  Trash2,
  X,
} from 'lucide-react';
import type {
  LibraryAssetOut,
  MixcutAssetOut,
  MixcutFolderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import type { MixcutAssetSort } from '@app/entities/mixcut/api/mixcut.api';
import { useCan } from '@/shared/access/use-access';
import { cn } from '@/shared/lib/cn';
import { LibraryPicker } from '@/entities/library/ui/LibraryPicker';
import {
  useAddMixcutAssets,
  useBulkMixcutAssets,
  useCopyMixcutAssets,
  useCopyMixcutFolder,
  useFolderMutations,
  useMixcutAssetSummary,
  useMixcutAssets,
  useMixcutAssetVideo,
  useMixcutFolders,
  useMixcutProducts,
  useMixcutReferencedLibraryIds,
  useMixcutTaxonomy,
  useMoveMixcutAssets,
  useRemoveMixcutAsset,
} from '@app/entities/mixcut/api/mixcut.queries';
import { AddToMixcutModal } from '@app/features/mixcut/ui/AddToMixcutModal';
import { LibraryUploadModal } from '@/features/library/LibraryUploadModal';
import { AssetDetailModal } from '@app/features/mixcut/ui/AssetDetailModal';
import { AssetPreviewModal } from '@app/features/mixcut/ui/AssetPreviewModal';
import { ClassifyHistoryDialog } from '@app/features/mixcut/ui/ClassifyHistoryDialog';
import { ClassifyTaskDialog } from '@app/features/mixcut/ui/ClassifyTaskDialog';
import {
  AssetQuickEditModal,
  type AssetQuickEditMode,
} from '@app/features/mixcut/ui/AssetQuickEditModal';
import {
  ExplorerContextMenu,
  type ExplorerMenuItem,
} from '@app/features/mixcut/ui/ExplorerContextMenu';
import { FolderManagerModal } from '@app/features/mixcut/ui/FolderManagerModal';
import { FolderMoveModal } from '@app/features/mixcut/ui/FolderMoveModal';
import { MixcutTagBar } from '@app/features/mixcut/ui/MixcutTagBar';
import {
  ASSET_DRAG_MIME,
  FOLDER_DRAG_MIME,
  FolderTreePanel,
  type FolderMenuTarget,
} from '@app/features/mixcut/ui/FolderTreePanel';

import { ProductManagerModal } from '@app/features/mixcut/ui/ProductManagerModal';
import { SectionLabel } from '@app/features/mixcut/ui/SectionLabel';
import { TagChipPicker } from '@app/features/mixcut/ui/TagChipPicker';
import { TaxonomyManagerModal } from '@app/features/mixcut/ui/TaxonomyManagerModal';
import {
  canDropFolderInto,
  clipboardSummary,
  pasteSummary,
  type ExplorerClipboard,
} from '@app/features/mixcut/model/explorer';
import { classifyBlockedReason } from '@app/features/mixcut/model/classify';
import { folderErrorMessage } from '@app/features/mixcut/model/folderMessages';
import { flattenFolders, folderBreadcrumb } from '@app/features/mixcut/model/folderTree';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { formatDuration, formatRelative } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  Chip,
  ConfirmDialog,
  CoverImage,
  EmptyState,
  IconButton,
  Modal,
  PageHeader,
  Pager,
  ProtectedCoverImage,
  SearchInput,
  Select,
  Skeleton,
} from '@/shared/ui';
import {
  useProtectedCoverState,
  useProtectedCoverUrl,
} from '@/shared/lib/useProtectedCoverUrl';

const PAGE_SIZE = 24;
const ASSET_SORT_OPTIONS: ReadonlyArray<{ value: MixcutAssetSort; label: string }> = [
  { value: '-createdAt', label: '最新创建' },
  { value: 'createdAt', label: '最早创建' },
  { value: 'name', label: '名称' },
  { value: 'duration', label: '时长从长到短' },
];
const ASSET_SORT_VALUES = new Set<string>(ASSET_SORT_OPTIONS.map((item) => item.value));
const ASSET_PANE_GRID =
  'grid gap-4 xl:grid-cols-[200px_minmax(0,1fr)] xl:items-start';
const ASSET_CARD_GRID =
  'grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 xl:grid-cols-7';
const UNFILED = 'unfiled';
/** `category` 参数里的未分类哨兵：不传具体类别 id，改走 `unclassified=true`。 */
const UNCLASSIFIED = '__unclassified';
/** 批量下拉里的「未归属 / 未归档」哨兵：空字符串留给「还没选」。 */
const CLEAR = '__clear';

type BulkAction =
  | 'setCategory'
  | 'remove'
  | 'addTags'
  | 'removeTags'
  | 'setProduct';

/** 素材库的浏览位置：产品卡片墙 / 产品内目录 / 三个「未归属」视图 / 全量 / 失效。 */
type LocationView =
  | 'products'
  | 'product'
  | 'all'
  | 'unassigned'
  | 'unfiled'
  | 'unclassified'
  | 'invalid';

const SPECIAL_VIEWS: {
  value: Exclude<LocationView, 'products' | 'product'>;
  label: string;
  description: string;
  icon: typeof Package;
  /** 进入视图时一并带上的类别筛选（未分类不是真实类别，用哨兵表达）。 */
  category?: string;
}[] = [
  { value: 'all', label: '全部素材', description: '所有产品的素材', icon: Library },
  { value: 'unassigned', label: '未归属', description: '还没选产品', icon: Package },
  { value: 'unfiled', label: '未归档', description: '停在产品根目录', icon: FolderOpen },
  {
    value: 'unclassified',
    label: '未分类',
    description: '还没设类别',
    icon: Tags,
    category: UNCLASSIFIED,
  },
  { value: 'invalid', label: '失效', description: '原片已删除', icon: Archive },
];

const SPECIAL_LABELS: Record<string, string> = {
  all: '全部素材',
  unassigned: '未归属',
  unfiled: '未归档',
  unclassified: '未分类',
  invalid: '失效',
};

/** URL 里的 `view` 只认这几个值：手改地址、旧链接带来的其他值一律回落产品墙。 */
const LOCATION_VIEW_VALUES: readonly LocationView[] = [
  'products',
  'product',
  'all',
  'unassigned',
  'unfiled',
  'unclassified',
  'invalid',
];

function normalizeView(raw: string | null, productId: string): LocationView {
  if (!raw || !LOCATION_VIEW_VALUES.includes(raw as LocationView)) return 'products';
  // 产品内视图离不开产品 id：缺了就回产品墙，别落到一个没有范围的空列表。
  if (raw === 'product' && !productId) return 'products';
  return raw as LocationView;
}

/** 页码取整数：`1.5`、非数字、小于 1 都按第 1 页查。 */
function normalizePage(raw: string | null): number {
  const value = Number(raw ?? 1);
  if (!Number.isFinite(value)) return 1;
  return Math.max(1, Math.floor(value));
}

function InlineAssetVideo({ asset, src }: { asset: MixcutAssetOut; src: string }) {
  const poster = useProtectedCoverUrl(asset.coverUrl);
  return (
    <video
      src={src}
      poster={poster}
      controls
      autoPlay
      playsInline
      aria-label={`播放 ${asset.name}`}
      className="h-full w-full bg-black object-contain"
    >
      <track kind="captions" />
    </video>
  );
}

/** 素材卡封面：取覆盖失败且素材有效时明确告知「无权预览」，不用渐变块伪装加载失败。 */
function AssetCardCover({ asset }: { asset: MixcutAssetOut }) {
  const cover = useProtectedCoverState(asset.coverUrl);
  return (
    <>
      <CoverImage
        src={cover.url}
        seed={asset.libraryAssetId}
        alt={asset.name}
        className="h-full w-full"
      />
      {asset.valid && cover.status === 'failed' && (
        <span
          title="原片可能未共享给你，或封面已不可用"
          className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-ink/55 text-xs font-semibold text-white"
        >
          无权预览
        </span>
      )}
    </>
  );
}

export default function MixcutAssetsPage() {
  const [params, setParams] = useSearchParams();
  const productId = params.get('product') ?? '';
  const view = normalizeView(params.get('view'), productId);
  const folderParam = params.get('folder') ?? '';
  const categoryId =
    params.get('category') ?? (view === 'unclassified' ? UNCLASSIFIED : 'all');
  const tagIds = useMemo(
    () => (params.get('tags') ?? '').split(',').filter(Boolean),
    [params],
  );
  const q = params.get('q') ?? '';
  // 搜索词进防抖前先 trim：带空格的 q 不能原样落到请求参数和缓存键上。
  const debouncedQ = useDebouncedValue(q.trim(), 250);
  // 清空搜索要立即生效；只有正在输入的内容才需要防抖。
  const listQ = q.trim() ? debouncedQ : '';
  const page = normalizePage(params.get('page'));
  const sortParam = params.get('sort') ?? '';
  const sort: MixcutAssetSort = ASSET_SORT_VALUES.has(sortParam)
    ? (sortParam as MixcutAssetSort)
    : '-createdAt';

  const canManage = useCan('mixcut:asset:manage');
  const canManageTaxonomy = useCan('mixcut:taxonomy:manage');
  /* 本地上传走资产库既有上传接口，权限跟资产库同一个码：只给混剪权限的账号
     能看到入口但会被 403，所以这里单独判、缺权限时按钮给出原因。 */
  const canUploadLibrary = useCan('library:create');
  // AI 分类会花钱，权限独立于「管理素材」；没有它入口仍然可见但禁用。
  const canClassify = useCan('mixcut:asset:classify');
  // 回看任务历史是审计需求：素材读权限或分类权限任一即可（与后端同一口径）。
  const canReadAssets = useCan('mixcut:asset:read');
  const canViewClassifyHistory = canClassify || canReadAssets;
  const canSelect = canManage || canClassify;
  const inProduct = view === 'product' && !!productId;
  const taxonomyScope = useMemo(() => {
    if (inProduct) {
      const scope: {
        productId: string;
        folderId?: string;
        unfiled?: boolean;
        invalid: boolean;
      } = { productId, invalid: false };
      if (folderParam && folderParam !== UNFILED) scope.folderId = folderParam;
      else scope.unfiled = true;
      return scope;
    }
    if (view === 'unassigned') return { unassignedProduct: true, invalid: false };
    if (view === 'unfiled') return { unfiled: true, invalid: false };
    if (view === 'unclassified') return { invalid: false };
    if (view === 'invalid') return { invalid: true };
    if (view === 'all') return { invalid: false };
    return {};
  }, [folderParam, inProduct, productId, view]);
  const taxonomy = useMixcutTaxonomy(taxonomyScope);
  const summary = useMixcutAssetSummary();
  const products = useMixcutProducts();
  // 产品墙不需要目录树：别在产品墙顺手拉一次全量文件夹
  const folders = useMixcutFolders(inProduct ? productId : undefined, { enabled: inProduct });
  const showsGrid = view !== 'products';

  const list = useMixcutAssets(
    {
      ...(inProduct ? { productId } : {}),
      ...(inProduct
        ? folderParam && folderParam !== UNFILED
          ? { folderId: folderParam }
          : { unfiled: true }
        : {}),
      ...(view === 'unassigned' ? { unassignedProduct: true } : {}),
      ...(view === 'unfiled' ? { unfiled: true } : {}),
      ...(view === 'unclassified' ? { unclassified: true } : {}),
      ...(view === 'invalid' ? { invalid: true } : { invalid: false }),
      ...(categoryId === UNCLASSIFIED ? { unclassified: true } : {}),
      // 未分类是独立维度：选了它就不再带具体类别，两者互斥。
      categoryId:
        categoryId === 'all' || categoryId === UNCLASSIFIED ? undefined : categoryId,
      tagIds: tagIds.length ? tagIds : undefined,
      q: listQ || undefined,
      sort,
      page,
      pageSize: PAGE_SIZE,
    },
    // 产品卡片墙不查引用列表：空库进来不该顺手打一次列表接口
    { enabled: showsGrid, keepPreviousData: page > 1 },
  );
  const add = useAddMixcutAssets();
  const remove = useRemoveMixcutAsset();
  const bulk = useBulkMixcutAssets();
  // 资源管理器：复制/移动素材、复制目录（跨产品粘贴也走这两个接口）。
  const copyAssets = useCopyMixcutAssets();
  const moveAssets = useMoveMixcutAssets();
  const copyFolder = useCopyMixcutFolder();
  const folderMutations = useFolderMutations();

  const [selected, setSelected] = useState<Set<string>>(new Set());
  // AI 分类弹窗：确认阶段带素材 id，运行阶段带任务 id；关闭只关弹窗，任务继续跑。
  const [classifySession, setClassifySession] = useState<{
    assetIds: string[];
    taskId: string | null;
    /** 从历史列表点进来的任务：关闭详情要退回历史，而不是直接回页面。 */
    fromHistory?: boolean;
  } | null>(null);
  // 任务历史：挑一条旧任务（含刚跑完的）重新打开进度/审核，不再依赖本地存的「最近一次」。
  const [classifyHistoryOpen, setClassifyHistoryOpen] = useState(false);
  // 从任务详情退回历史时跳过入场动画，避免遮罩淡入让页面明暗闪一下。
  const [classifyHistoryInstant, setClassifyHistoryInstant] = useState(false);
  const [bulkCategory, setBulkCategory] = useState('');
  /* 入库三步：位置（locationOpen）→ 素材（pickerOpen）→ 确认分类（addOpen）。
     `destination` 是前两步之间传递的锁定落点；任何一步取消都要清掉它。 */
  const [locationOpen, setLocationOpen] = useState(false);
  const [destination, setDestination] = useState<{
    productId: string;
    folderId: string;
  } | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pending, setPending] = useState<LibraryAssetOut[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  /* 素材库选择器里的本地上传：上传成功的资产先堆在这里，由 `selectionAdditions`
     注入选择器已选，再走现有的入库确认。`uploadRevision` 只在有新资产时递增，
     选择器按它触发注入；关闭/确认时一起清零（选择器同时关闭才会重置去重水位）。 */
  const [uploadOpen, setUploadOpen] = useState(false);
  /* 选择器「确认」后组件自己会再调一次 onClose（关闭弹窗）。那次不是取消，
     不能把刚落定的 destination 清掉；用 ref 区分「确认关闭」与「取消关闭」。 */
  const pickerConfirmed = useRef(false);
  const [uploadedForPicker, setUploadedForPicker] = useState<LibraryAssetOut[]>([]);
  const [uploadRevision, setUploadRevision] = useState(0);

  /* 目标位置一旦确定就去读「该位置已添加的原片」：选择器据此排除/禁用候选。
     目标为空（还没选 / 已取消）时不发请求。 */
  const referenced = useMixcutReferencedLibraryIds(destination);
  const referencedLoading = destination !== null && referenced.isPending;
  const referencedError = referenced.isError;
  const referencedTotal = referenced.data?.total ?? 0;
  const referencedIds = useMemo(
    () => referenced.data?.libraryAssetIds ?? [],
    [referenced.data?.libraryAssetIds],
  );
  /* >200 时改走「显示但禁用」的降级：不把两百多个 id 塞进 GET 查询串。 */
  const degradedIds = useMemo(
    () =>
      !referencedError && referencedTotal > 200
        ? new Set(referencedIds)
        : null,
    [referencedError, referencedIds, referencedTotal],
  );
  const excludeLibraryAssetIds =
    !referencedError && !referencedLoading && referencedTotal > 0 && referencedTotal <= 200
      ? referencedIds
      : undefined;
  const pickerUnavailableReason = useMemo(
    () =>
      degradedIds
        ? (asset: LibraryAssetOut) =>
            degradedIds.has(asset.id) ? '已在该位置' : null
        : undefined,
    [degradedIds],
  );
  /* 顶部提示：始终传串（空串也占位），异步结果到达时不把网格下推。 */
  const pickerFilterNote: string | undefined =
    destination === null
      ? undefined
      : referencedLoading
        ? '正在读取该位置已有素材…'
        : referencedError
          ? '无法读取已添加素材；重复将在加入时跳过'
          : degradedIds
            ? `该位置已有 ${referencedTotal} 条素材，已标记为不可选（超过 200 条预过滤上限）`
            : referencedTotal > 0
              ? `已隐藏 ${referencedTotal} 条已在该位置的素材`
              : '';
  /* 全部被服务端排除时用专用空态；读失败或降级时不冒充「已全部加入」。 */
  const pickerEmptyDescription =
    !referencedError && !referencedLoading && referencedTotal > 0 && referencedTotal <= 200
      ? '该位置可用的视频都已加入镜头库；换个位置或到镜头库查看'
      : undefined;
  /* 落点前置的默认值：产品内取当前产品/目录；产品根与未归档都落到产品 + 空目录；
     非产品视图与产品墙默认「未归属产品 + 未归档」。 */
  const addDefaultProductId = inProduct ? productId : '';
  const addDefaultFolderId =
    inProduct && folderParam && folderParam !== UNFILED ? folderParam : '';
  const [taxonomyOpen, setTaxonomyOpen] = useState(false);
  const [productsOpen, setProductsOpen] = useState(false);
  const [foldersOpen, setFoldersOpen] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [quickEdit, setQuickEdit] = useState<{
    asset: MixcutAssetOut;
    mode: AssetQuickEditMode;
  } | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<string | 'selected' | null>(null);
  const [bulkTagMode, setBulkTagMode] = useState<'addTags' | 'removeTags' | null>(null);
  const [bulkTagIds, setBulkTagIds] = useState<string[]>([]);
  const [bulkProduct, setBulkProduct] = useState('');
  // 窄屏目录树默认收起：<xl 用切换按钮按需展开，xl 起常显（由 xl:block 兜底）。
  const [treeOpen, setTreeOpen] = useState(false);
  // roving tabindex：整墙只留一张卡在 Tab 序列里，默认第一张，用户聚焦过哪张就记哪张。
  const [rovingId, setRovingId] = useState<string | null>(null);
  // 方向键移动焦点要拿真实 DOM 节点：卡片是 map 渲染的，用容器查比存一堆 ref 省事。
  const gridRef = useRef<HTMLDivElement | null>(null);
  // 资源管理器状态：剪贴板、右键菜单、行内改名、拖拽中的目录、目录删除确认。
  const [clipboard, setClipboard] = useState<ExplorerClipboard | null>(null);
  const [menu, setMenu] = useState<{
    x: number;
    y: number;
    items: ExplorerMenuItem[];
  } | null>(null);
  const [renamingFolderId, setRenamingFolderId] = useState<string | null>(null);
  const [draggingFolderId, setDraggingFolderId] = useState<string | null>(null);
  const [confirmFolderDelete, setConfirmFolderDelete] = useState<MixcutFolderOut | null>(null);
  const [movingFolder, setMovingFolder] = useState<MixcutFolderOut | null>(null);
  // 入库弹窗与素材详情都要按 id 认目录：只在需要时拉一次全量，产品墙不为此多打接口。
  // 位置步骤也要目录树：落点前置后，目录在选择器打开之前就要能选。
  const allFolders = useMixcutFolders(undefined, {
    enabled: locationOpen || addOpen || !!detailId,
  });

  const categories = useMemo(() => taxonomy.data?.categories ?? [], [taxonomy.data?.categories]);
  const tags = useMemo(() => taxonomy.data?.tags ?? [], [taxonomy.data?.tags]);
  const items = useMemo(() => list.data?.items ?? [], [list.data?.items]);
  /**
   * 哪张卡留在 Tab 序列里：记住的那张还在当前 `items` 里就用它，否则回落到第一张。
   * 翻页/换筛选后旧 id 不在列表里，不能留一个永远拿不到焦点的 0。
   */
  const rovingCardId = useMemo(
    () =>
      rovingId && items.some((item) => item.id === rovingId) ? rovingId : (items[0]?.id ?? null),
    [items, rovingId],
  );
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  // 翻页时 keepPreviousData 会先给出上一页的占位数据：这段窗口里的勾选/批量都算错页。
  const listPlaceholder = list.isPlaceholderData === true;
  const productRows = useMemo(() => products.data ?? [], [products.data]);
  const folderRows = useMemo(() => flattenFolders(folders.data ?? []), [folders.data]);
  const activeProduct = productRows.find((product) => product.id === productId);
  /**
   * 页头副标题：产品内要说清「这一层多少、整个产品多少」。
   *
   * 只报当前层条数时，页头写着 2 条而产品卡写着「14 条素材」，用户会以为
   * 目录里的素材丢了。加载中就只报状态，不先报 0 条。
   */
  const productTotal = inProduct ? (activeProduct?.assetCount ?? null) : null;
  const headerMeta =
    view === 'products'
      ? products.isLoading
        ? '正在读取产品…'
        : `${productRows.length} 个产品`
      : list.isLoading
        ? '正在读取素材…'
        : productTotal != null
          ? `当前层 ${total} 条 · 产品共 ${productTotal} 条`
          : `${total} 条素材`;
  const directFolders = useMemo(() => {
    if (!inProduct || folderParam === UNFILED) return [];
    return (folders.data ?? []).filter((folder) => (folder.parentId ?? '') === folderParam);
  }, [folderParam, folders.data, inProduct]);
  const showFolderCards =
    inProduct && folderParam !== UNFILED && (folderParam === '' || directFolders.length > 0);
  const unclassifiedCount = taxonomy.data?.unclassified ?? 0;
  // 「全部类别」是「不筛选」，所以它要包含未分类那部分，才和列表条数对得上。
  const scopeCategoryTotal =
    categories.reduce((sum, category) => sum + (category.assetCount ?? 0), 0) +
    unclassifiedCount;
  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );
  const selectedAssets = useMemo(
    () => items.filter((item) => selected.has(item.id)),
    [items, selected],
  );
  const selectedCategoryIds = useMemo(
    () => new Set(selectedAssets.map((item) => item.categoryId)),
    [selectedAssets],
  );
  const bulkTagCategoryId =
    selectedCategoryIds.size === 1 ? [...selectedCategoryIds][0] : null;
  const bulkTags = useMemo(
    () => (bulkTagCategoryId ? tags.filter((tag) => tag.categoryId === bulkTagCategoryId) : []),
    [bulkTagCategoryId, tags],
  );
  const selectedUnclassified = useMemo(
    () => selectedAssets.some((item) => !item.categoryId),
    [selectedAssets],
  );
  /** 批量加/去标签被禁用的原因：类别不一或含未分类（未分类没有合法标签）。 */
  const tagsBlockedReason =
    selectedCategoryIds.size > 1
      ? '所选素材类别不同，请先统一类别'
      : selectedUnclassified
        ? '未分类素材没有标签，请先设类别'
        : undefined;
  /** AI 分类入口被禁用的原因；空 = 可以发起。规则与后端发起校验一致。 */
  const classifyBlocked = classifyBlockedReason(selectedAssets, selected.size, canClassify);
  const quickEditTags = useMemo(
    () =>
      quickEdit
        ? tags.filter((tag) => tag.categoryId === quickEdit.asset.categoryId)
        : [],
    [quickEdit, tags],
  );
  const playingAsset = playingId
    ? (items.find((item) => item.id === playingId) ?? null)
    : null;
  const inlineVideo = useMixcutAssetVideo(
    playingAsset?.kind === 'video' && playingAsset.valid
      ? (playingAsset.streamUrl ?? null)
      : null,
  );

  useEffect(() => {
    if (playingId && !items.some((item) => item.id === playingId)) {
      setPlayingId(null);
    }
  }, [items, playingId]);
  const specialCount = (value: LocationView): number | string => {
    if (!summary.data) return '—';
    if (value === 'all') return summary.data.allReferences ?? 0;
    if (value === 'unassigned') return summary.data.unassigned ?? 0;
    if (value === 'unfiled') return summary.data.unfiled ?? 0;
    if (value === 'unclassified') return summary.data.unclassified ?? 0;
    if (value === 'invalid') return summary.data.invalid ?? 0;
    return 0;
  };
  /** 当前所在目录（产品根目录 / 未归档不是目录本身，返回 null）。 */
  const currentFolder = useMemo(
    () =>
      folderParam && folderParam !== UNFILED
        ? (folderRows.find((row) => row.folder.id === folderParam)?.folder ?? null)
        : null,
    [folderParam, folderRows],
  );
  /**
   * 粘贴落点：真实目录用目录 id；产品根目录和未归档都是 folderId 空串。
   * 只有不在产品内时没有落点。
   */
  const pasteTargetFolderId =
    currentFolder?.id ?? (folderParam === '' || folderParam === UNFILED ? '' : null);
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
  /** 窄屏切换按钮上的层名：目录名 / 未归档 / 产品根目录（产品名）。 */
  const treeLayerName = !inProduct
    ? '产品'
    : folderParam === UNFILED
      ? '未归档'
      : (currentFolder?.name ?? activeProduct?.name ?? '目录');
  const productNameById = useMemo(
    () => new Map(productRows.map((product) => [product.id, product.name])),
    [productRows],
  );
  const allFolderRows = useMemo(
    () => flattenFolders(allFolders.data ?? []),
    [allFolders.data],
  );
  /** 详情里的当前位置：产品 / 目录，未归档与未归属单独说清。 */
  const detailLocation = useMemo(() => {
    const asset = detailId ? items.find((item) => item.id === detailId) : null;
    if (!asset) return '';
    if (!asset.productId) return '未归属产品';
    const product = productNameById.get(asset.productId) ?? '产品';
    if (!asset.folderId) return `${product} / 未归档`;
    const folder = allFolderRows.find((row) => row.folder.id === asset.folderId)?.folder;
    return `${product} / ${folder?.name ?? '目录'}`;
  }, [allFolderRows, detailId, items, productNameById]);

  const resetSelection = useCallback(() => setSelected(new Set()), []);

  /**
   * 分页越界回收：删素材/换筛选后总页数变小，当前页可能已不存在。
   * 不把 URL 拉回最后一页，Pager 会因只剩 1 页而卸载，页面成死路。
   */
  useEffect(() => {
    if (!showsGrid || total <= 0 || page <= totalPages) return;
    const next = new URLSearchParams(params);
    next.set('page', String(totalPages));
    resetSelection();
    setParams(next, { replace: true });
  }, [page, totalPages, total, showsGrid, params, setParams, resetSelection]);

  /** 发起 AI 分类：先把当前选择快照进弹窗，确认后才真正建任务。 */
  const openClassify = () => {
    if (classifyBlocked || selected.size === 0) return;
    setClassifySession({ assetIds: [...selected], taskId: null });
  };

  /** 从历史里重新打开一条任务（弹窗关闭后任务仍在后台跑）。 */
  const openClassifyTask = (taskId: string) => {
    setClassifyHistoryOpen(false);
    setClassifySession({ assetIds: [], taskId, fromHistory: true });
  };

  /** 关闭分类详情；从历史进来的退回历史列表，历史列表重新挂载会刷新数据。 */
  const closeClassifySession = () => {
    const fromHistory = classifySession?.fromHistory;
    setClassifySession(null);
    if (fromHistory) {
      setClassifyHistoryInstant(true);
      setClassifyHistoryOpen(true);
    }
  };

  /** 历史任务已失效（404/403）：同样退回历史列表。 */
  const forgetClassifyTask = closeClassifySession;

  const updateParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== 'page') next.delete('page');
    resetSelection();
    setParams(next, { replace: true });
  };

  /** 标签是类别下的二级词表：换类别时旧标签筛选不再有意义，一并清掉。 */
  const setCategoryFilter = (nextCategoryId: string) => {
    const next = new URLSearchParams(params);
    // 「未分类」全站视图只筛未分类：点任何其它类别（含「全部类别」）都回到全量视图。
    if (view === 'unclassified' && nextCategoryId !== UNCLASSIFIED) {
      next.set('view', 'all');
    }
    if (nextCategoryId) next.set('category', nextCategoryId);
    else next.delete('category');
    next.delete('tags');
    next.delete('page');
    resetSelection();
    setParams(next, { replace: true });
  };

  /** 二级标签单选：点标签时若父类别未选中，自动切到它所属的类别。 */
  const setTagFilter = (tag: MixcutTagOut | null) => {
    const next = new URLSearchParams(params);
    if (!tag) {
      next.delete('tags');
    } else {
      next.set('tags', tag.id);
      if (categoryId !== tag.categoryId) next.set('category', tag.categoryId);
    }
    next.delete('page');
    resetSelection();
    setParams(next, { replace: true });
  };

  /**
   * 清掉筛选条件。
   *
   * 「未分类」视图的类别来自 view 本身（不是 category 参数），只删参数会原地
   * 不动——按钮看着像死控件。所以这里把它一并落回「全部素材」，点了就一定
   * 看到更宽的列表。
   */
  const clearFilters = () => {
    const next = new URLSearchParams(params);
    for (const key of ['category', 'tags', 'q', 'page']) next.delete(key);
    if (view === 'unclassified') next.set('view', 'all');
    resetSelection();
    setParams(next, { replace: true });
  };

  /** 切产品/特殊视图：清掉类别、标签、搜索和目录，避免带旧筛选进新范围。 */
  const goTo = (next: {
    view: LocationView;
    product?: string;
    folder?: string;
    category?: string;
  }) => {
    const nextParams = new URLSearchParams();
    if (next.view !== 'products') nextParams.set('view', next.view);
    if (next.product) nextParams.set('product', next.product);
    if (next.folder) nextParams.set('folder', next.folder);
    if (next.category) nextParams.set('category', next.category);
    resetSelection();
    setParams(nextParams, { replace: true });
  };

  const toggleSelected = (referenceId: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(referenceId)) next.delete(referenceId);
      else next.add(referenceId);
      return next;
    });
  };

  const allPageSelected =
    items.length > 0 && items.every((item) => selected.has(item.id));
  const toggleAllPage = () => {
    setSelected((current) => {
      const next = new Set(current);
      if (allPageSelected) {
        for (const item of items) next.delete(item.id);
      } else {
        for (const item of items) next.add(item.id);
      }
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

  const failAsset = (error: unknown) => toast(folderErrorMessage(error));
  const failFolder = (error: unknown) => toast(folderErrorMessage(error));

  /** 剪贴板里是素材还是目录，决定粘贴时允许谁来操作。 */
  const canPasteHere =
    !!clipboard &&
    inProduct &&
    (clipboard.kind === 'folder'
      ? clipboard.mode === 'copy'
        ? canManage
        : canManageTaxonomy
      : canManage);

  const rememberAssets = (mode: 'copy' | 'cut', ids: string[]) => {
    if (ids.length === 0) return;
    const next: ExplorerClipboard = {
      mode,
      kind: 'assets',
      ids,
      source: { productId, folderId: pasteTargetFolderId ?? '' },
    };
    setClipboard(next);
    toast(clipboardSummary(next));
  };

  const rememberFolder = (mode: 'copy' | 'cut', folder: MixcutFolderOut) => {
    const next: ExplorerClipboard = {
      mode,
      kind: 'folder',
      ids: [folder.id],
      source: { productId: folder.productId, folderId: folder.parentId ?? '' },
    };
    setClipboard(next);
    toast(clipboardSummary(next, folder.name));
  };

  const pasteFolderInto = (targetFolderId: string) => {
    if (!clipboard || clipboard.kind !== 'folder') return;
    const folderId = clipboard.ids[0];
    if (!folderId) return;
    const folder = folderRows.find((row) => row.folder.id === folderId)?.folder;
    if (clipboard.mode === 'cut') {
      // 目录属于产品：剪切粘贴 = 改 parent（同产品内），跨产品只能复制。
      if (clipboard.source.productId !== productId) {
        toast('目录不能跨产品移动，请改用复制');
        return;
      }
      if (!folder) {
        toast('原目录已不在当前产品');
        return;
      }
      const decision = canDropFolderInto(
        folderRows.map((row) => row.folder),
        folder.id,
        targetFolderId,
      );
      if (!decision.ok) {
        toast(decision.reason ?? '不能移动到该位置');
        return;
      }
      if ((folder.parentId ?? '') === targetFolderId) {
        setClipboard(null);
        return;
      }
      folderMutations.update.mutate(
        { id: folder.id, body: { parentId: targetFolderId } },
        {
          onSuccess: () => {
            toast(`已把「${folder.name}」移到新位置`);
            setClipboard(null);
          },
          onError: failFolder,
        },
      );
      return;
    }
    // 复制也要挡成环：后端会拒绝，但前端先说清楚原因，别等一次 422。
    // 原目录不在当前产品树上时拿不到祖先链（跨产品复制），交给后端兜底。
    if (folder) {
      const decision = canDropFolderInto(
        folderRows.map((row) => row.folder),
        folder.id,
        targetFolderId,
      );
      if (!decision.ok) {
        toast(decision.reason ?? '不能放到该位置');
        return;
      }
    }
    copyFolder.mutate(
      { id: folderId, body: { productId, parentId: targetFolderId } },
      {
        onSuccess: (result) => {
          const skipped = result.skipped > 0 ? `，${result.skipped} 条重复跳过` : '';
          toast(`已复制目录「${result.folder.name}」（${result.copiedAssets} 条素材${skipped}）`);
        },
        onError: failFolder,
      },
    );
  };

  const pasteInto = (targetFolderId: string) => {
    if (!clipboard) {
      toast('剪贴板是空的');
      return;
    }
    if (!inProduct) {
      toast('先进入一个产品再粘贴');
      return;
    }
    if (clipboard.kind === 'folder') {
      pasteFolderInto(targetFolderId);
      return;
    }
    const body = { assetIds: clipboard.ids, productId, folderId: targetFolderId };
    if (clipboard.mode === 'copy') {
      copyAssets.mutate(body, {
        onSuccess: (result) => toast(pasteSummary('复制', result.copied, result.skipped)),
        onError: failAsset,
      });
      return;
    }
    moveAssets.mutate(body, {
      onSuccess: (result) => {
        toast(pasteSummary('移动', result.moved, result.skipped));
        setClipboard(null);
        resetSelection();
      },
      onError: failAsset,
    });
  };

  /** 拖拽落点：素材只在本产品内移动；目录走 PATCH parent（同产品）。 */
  const moveAssetsTo = (targetFolderId: string, referenceIds: string[]) => {
    if (!inProduct || referenceIds.length === 0) return;
    if (pasteTargetFolderId !== null && targetFolderId === pasteTargetFolderId) return;
    moveAssets.mutate(
      { assetIds: referenceIds, productId, folderId: targetFolderId },
      {
        onSuccess: (result) => {
          toast(pasteSummary('移动', result.moved, result.skipped));
          if (result.moved > 0) resetSelection();
        },
        onError: failAsset,
      },
    );
  };

  const moveFolderTo = (targetFolderId: string, draggedFolderId: string) => {
    const folder = folderRows.find((row) => row.folder.id === draggedFolderId)?.folder;
    if (!folder) return;
    const decision = canDropFolderInto(
      folderRows.map((row) => row.folder),
      draggedFolderId,
      targetFolderId,
    );
    if (!decision.ok) {
      toast(decision.reason ?? '不能移动到该位置');
      return;
    }
    if ((folder.parentId ?? '') === targetFolderId) return;
    folderMutations.update.mutate(
      { id: draggedFolderId, body: { parentId: targetFolderId } },
      {
        onSuccess: () => toast(`已把「${folder.name}」移到新位置`),
        onError: failFolder,
      },
    );
  };

  const renameFolder = (folder: MixcutFolderOut, name: string) => {
    setRenamingFolderId(null);
    folderMutations.update.mutate(
      { id: folder.id, body: { name } },
      {
        onSuccess: () => toast('已改名'),
        onError: failFolder,
      },
    );
  };

  const deleteFolder = (folder: MixcutFolderOut) => {
    folderMutations.remove.mutate(folder.id, {
      onSuccess: () => {
        toast('已删除目录');
        if (folderParam === folder.id) updateParam('folder', folder.parentId ?? '');
      },
      onError: failFolder,
      onSettled: () => setConfirmFolderDelete(null),
    });
  };

  /** 在指定视口坐标打开素材菜单：鼠标右键与键盘（Shift+F10 / ContextMenu）共用。 */
  const openAssetMenuAt = (asset: MixcutAssetOut, x: number, y: number) => {
    const ids = selected.has(asset.id) ? [...selected] : [asset.id];
    if (!selected.has(asset.id)) setSelected(new Set([asset.id]));
    setMenu({
      x,
      y,
      items: [
        {
          key: 'copy',
          label: ids.length > 1 ? `复制 ${ids.length} 条` : '复制',
          shortcut: 'Ctrl+C',
          onSelect: () => rememberAssets('copy', ids),
        },
        {
          key: 'cut',
          label: ids.length > 1 ? `剪切 ${ids.length} 条` : '剪切',
          shortcut: 'Ctrl+X',
          onSelect: () => rememberAssets('cut', ids),
        },
        {
          key: 'paste',
          label: '粘贴到此处',
          shortcut: 'Ctrl+V',
          disabled: !canPasteHere,
          onSelect: () => pasteInto(asset.folderId ?? ''),
        },
        {
          key: 'remove',
          label: '移出镜头库',
          shortcut: 'Delete',
          danger: true,
          onSelect: () => setConfirmRemove('selected'),
        },
      ],
    });
  };

  const openAssetMenu = (event: ReactMouseEvent, asset: MixcutAssetOut) => {
    event.preventDefault();
    openAssetMenuAt(asset, event.clientX, event.clientY);
  };

  const openFolderMenu = (event: ReactMouseEvent, target: FolderMenuTarget) => {
    event.preventDefault();
    if (target.kind === 'folder') {
      const folder = target.folder;
      setMenu({
        x: event.clientX,
        y: event.clientY,
        items: [
          {
            key: 'paste',
            label: `粘贴到「${folder.name}」`,
            shortcut: 'Ctrl+V',
            disabled: !canPasteHere,
            onSelect: () => pasteInto(folder.id),
          },
          // 复制目录会创建素材引用，归 asset:manage；其余改目录结构归 taxonomy:manage。
          ...(canManage
            ? [
                {
                  key: 'copy',
                  label: '复制此目录',
                  shortcut: 'Ctrl+C',
                  onSelect: () => rememberFolder('copy', folder),
                },
              ]
            : []),
          ...(canManageTaxonomy
            ? [
                {
                  key: 'cut',
                  label: '剪切此目录',
                  shortcut: 'Ctrl+X',
                  onSelect: () => rememberFolder('cut', folder),
                },
                {
                  key: 'move',
                  label: '移动到…',
                  onSelect: () => setMovingFolder(folder),
                },
                {
                  key: 'rename',
                  label: '重命名',
                  shortcut: 'F2',
                  onSelect: () => setRenamingFolderId(folder.id),
                },
                {
                  key: 'delete',
                  label: '删除目录',
                  shortcut: 'Delete',
                  danger: true,
                  onSelect: () => setConfirmFolderDelete(folder),
                },
              ]
            : []),
        ],
      });
      return;
    }
    setMenu({
      x: event.clientX,
      y: event.clientY,
      items: [
        {
          key: 'paste',
          label: '粘贴到产品根目录',
          shortcut: 'Ctrl+V',
          disabled: !canPasteHere,
          onSelect: () => pasteInto(''),
        },
      ],
    });
  };

  /* 键盘：Shift+F10 / ContextMenu、Ctrl+C/X/V、F2、Delete。用 ref 拿最新闭包，避免每帧重挂监听。 */
  const keyHandler = useRef<(event: KeyboardEvent) => void>(() => {});
  keyHandler.current = (event) => {
    if (!showsGrid) return;
    const target = event.target as HTMLElement | null;
    if (target?.closest('textarea, select, [contenteditable="true"]')) return;
    if (
      target instanceof HTMLInputElement &&
      target.type !== 'checkbox' &&
      target.type !== 'radio'
    ) {
      return;
    }
    // 弹窗打开时键盘归弹窗（Modal 自己处理 Escape/Tab）
    if (document.querySelector('[role="dialog"]')) return;
    // Esc 退出批量选择：勾选后想撤掉选择，不用再去栏里找「取消选择」。
    if (event.key === 'Escape' && selected.size > 0) {
      resetSelection();
      return;
    }
    // 其余快捷键都是整理动作；只有 classify 权限的人用不上，别发出注定 403 的请求。
    if (!canManage) return;
    // 右键的键盘等价物：焦点在哪张卡里，就在那张卡左上角附近开同一套菜单。
    if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) {
      const card = (document.activeElement as HTMLElement | null)?.closest(
        '[data-asset-card]',
      ) as HTMLElement | null;
      const asset = card
        ? (items.find((item) => item.id === card.dataset.assetCard) ?? null)
        : null;
      if (!card || !asset) return;
      event.preventDefault();
      const rect = card.getBoundingClientRect();
      openAssetMenuAt(asset, rect.left + 8, rect.top + 8);
      return;
    }
    const mod = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();
    if (mod && key === 'c') {
      if (selected.size > 0) {
        event.preventDefault();
        rememberAssets('copy', [...selected]);
      } else if (currentFolder) {
        event.preventDefault();
        rememberFolder('copy', currentFolder);
      }
      return;
    }
    if (mod && key === 'x') {
      if (selected.size > 0) {
        event.preventDefault();
        rememberAssets('cut', [...selected]);
      } else if (currentFolder) {
        event.preventDefault();
        rememberFolder('cut', currentFolder);
      }
      return;
    }
    if (mod && key === 'v') {
      if (clipboard) {
        event.preventDefault();
        pasteInto(pasteTargetFolderId ?? '');
      }
      return;
    }
    if (key === 'f2') {
      if (selected.size > 0) {
        toast('素材名跟随素材库原片，这里只能改目录名');
        return;
      }
      if (currentFolder && canManageTaxonomy) {
        event.preventDefault();
        setRenamingFolderId(currentFolder.id);
      }
      return;
    }
    if (event.key === 'Delete') {
      if (selected.size > 0 && canManage) {
        event.preventDefault();
        setConfirmRemove('selected');
        return;
      }
      if (currentFolder && canManageTaxonomy) {
        event.preventDefault();
        setConfirmFolderDelete(currentFolder);
      }
    }
  };
  useEffect(() => {
    const handler = (event: KeyboardEvent) => keyHandler.current(event);
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, []);

  /**
   * 空状态文案：先回答「是不是筛选/搜索筛选掉了」，再说这个范围本身为什么空。
   *
   * 「未分类」视图的类别也是哨兵值，它算**范围**而不是筛选条件；先比它会
   * 让「在未分类里搜不到东西」显示成「素材都设好类别了」，与事实相反。
   */
  const emptyText = () => {
    const unclassifiedScope = categoryId === UNCLASSIFIED;
    if (q || tagIds.length || (!unclassifiedScope && categoryId !== 'all')) {
      return { title: '没有匹配的素材', description: '换个类别、标签或关键词试试。' };
    }
    if (unclassifiedScope) {
      return {
        title: '没有未分类的素材',
        description: '素材都设好类别了。入库时选「暂不分类」的素材会出现在这里。',
      };
    }
    if (view === 'unassigned') {
      return {
        title: '没有未归属的素材',
        description: '素材加入镜头库时选了产品就会归到那个产品下；这里放还没归属的。',
      };
    }
    if (view === 'unfiled') {
      return {
        title: '没有未归档的素材',
        description: '这里列出还没放进任何目录的素材。',
      };
    }
    if (view === 'invalid') {
      return {
        title: '没有失效的素材',
        description: '原片被删除或进回收站后，这里能看到对应的素材。',
      };
    }
    if (inProduct) {
      return {
        title: '这个位置还没有素材',
        description: '换一个目录，或者从素材库添加素材到这个产品。',
      };
    }
    return {
      title: '镜头库还是空的',
      description: '从素材库挑选视频或图片，设好类别后就能在这里管理。',
    };
  };

  /**
   * 卡片主操作：视频卡在卡片内播放，其余打开只读预览。
   * 覆盖全图的按钮与卡片本身的 Enter 共用，避免两套行为走偏。
   */
  const runCardPrimary = (asset: MixcutAssetOut) => {
    if (asset.kind === 'video' && asset.valid) {
      setPlayingId(asset.id);
      return;
    }
    setPlayingId(null);
    setPreviewId(asset.id);
  };

  /** 把焦点挪到指定卡片：焦点走真实 DOM，不靠状态驱动重渲染。 */
  const focusCardById = (id: string) => {
    const cards = gridRef.current?.querySelectorAll<HTMLElement>('[data-asset-card]');
    for (const card of Array.from(cards ?? [])) {
      if (card.dataset.assetCard === id) {
        card.focus();
        return;
      }
    }
  };

  /**
   * 卡片自身的键盘：左右按当前列表顺序移动、Home/End 到首尾、Enter 主操作、Space 选择。
   *
   * 只在事件目标就是卡片时才接管——卡内按钮的 Enter/Space 要留给按钮自己；
   * 带修饰键的组合（Ctrl+C/X/V、Shift+F10 等）一律放过，交给全局快捷键。
   */
  const handleCardKeyDown = (
    event: ReactKeyboardEvent<HTMLElement>,
    asset: MixcutAssetOut,
  ) => {
    if (event.target !== event.currentTarget) return;
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const index = items.findIndex((item) => item.id === asset.id);
    if (index < 0) return;

    const moveTo = (nextIndex: number) => {
      const next = items[nextIndex];
      if (!next || next.id === asset.id) return;
      event.preventDefault();
      focusCardById(next.id);
    };

    switch (event.key) {
      case 'ArrowRight':
        moveTo(index + 1);
        return;
      case 'ArrowLeft':
        moveTo(index - 1);
        return;
      case 'Home':
        moveTo(0);
        return;
      case 'End':
        moveTo(items.length - 1);
        return;
      case 'Enter':
        event.preventDefault();
        runCardPrimary(asset);
        return;
      case ' ':
      case 'Spacebar':
        // 和复选框同一口径：没有选择权限、或正停在上一页的占位数据上都不动。
        if (!canSelect || listPlaceholder) return;
        event.preventDefault();
        toggleSelected(asset.id);
        return;
      default:
        return;
    }
  };

  const renderCard = (asset: MixcutAssetOut) => {
    const where = asset.folderId
      ? (folderName.get(asset.folderId) ?? '目录')
      : asset.productId
        ? '未归档'
        : '未归属产品';
    const isPlaying =
      playingId === asset.id && asset.kind === 'video' && asset.valid;
    // 选中态要整张卡看得出来：只靠左上角的小复选框，扫一眼分不清选了哪几张。
    const isSelected = selected.has(asset.id);
    // 非当前卡的内部控件也移出 Tab 序列：否则卡片 roving 了，按钮仍会逐个占停靠点。
    const isRoving = rovingCardId === asset.id;
    const innerTabIndex = isRoving ? 0 : -1;
    return (
      /* 卡片是「复合控件容器」：焦点在卡片本身时方向键/Enter/Space 由它接管；
         只有当前卡（roving）的内部控件留在 Tab 序列里。jsx-a11y 只认交互角色，
         这里的交互由 roving tabindex 承担。 */
      // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
      <article
        key={asset.id}
        data-asset-card={asset.id}
        // roving tabindex：整墙只有一个 Tab 停靠点，卡与卡之间用方向键扫。
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 卡片自己承担网格键盘导航
        tabIndex={isRoving ? 0 : -1}
        onFocus={() => setRovingId(asset.id)}
        onKeyDown={(event) => handleCardKeyDown(event, asset)}
        draggable={canManage}
        onDragStart={(event) => {
          if (!canManage) return;
          const ids = selected.has(asset.id) ? [...selected] : [asset.id];
          event.dataTransfer?.setData(ASSET_DRAG_MIME, JSON.stringify(ids));
          if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
        }}
        onContextMenu={(event) => {
          if (canManage) openAssetMenu(event, asset);
        }}
        className={cn(
          'relative flex aspect-[9/16] flex-col overflow-hidden rounded-panel border bg-panel hover:border-ink-soft focus-within:ring-2 focus-within:ring-primary/70',
          // 卡片自己拿到焦点（roving）时也要看得见：卡内按钮的 ring 只在按钮上。
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 focus-visible:ring-offset-panel focus-visible:ring-primary/70',
          isSelected ? 'border-primary shadow-selected' : 'border-line',
        )}
      >
        <div className="relative min-h-0 flex-1">
          {isPlaying ? (
            inlineVideo.url ? (
              <InlineAssetVideo asset={asset} src={inlineVideo.url} />
            ) : (
              <>
                <ProtectedCoverImage
                  src={asset.coverUrl ?? undefined}
                  seed={asset.libraryAssetId}
                  alt={asset.name}
                  className="h-full w-full opacity-60"
                />
                <span className="absolute inset-0 flex items-center justify-center text-micro text-ink-soft">
                  {inlineVideo.isPending ? '正在读取视频…' : '视频暂时读不出来'}
                </span>
              </>
            )
          ) : (
            <>
              <AssetCardCover asset={asset} />
              {asset.kind === 'video' && asset.valid ? (
                <button
                  type="button"
                  aria-label={`播放 ${asset.name}`}
                  tabIndex={innerTabIndex}
                  onClick={() => runCardPrimary(asset)}
                  className="absolute inset-0 flex items-center justify-center bg-black/20 transition-colors hover:bg-black/35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/70"
                >
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-white/90 text-ink shadow">
                    <Play size={14} className="translate-x-[1px]" />
                  </span>
                </button>
              ) : (
                <button
                  type="button"
                  aria-label={`打开 ${asset.name}`}
                  tabIndex={innerTabIndex}
                  onClick={() => runCardPrimary(asset)}
                  className="absolute inset-0 cursor-zoom-in focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/70"
                />
              )}
              {!asset.valid && (
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-ink/55 text-xs font-semibold text-white">
                  素材已失效
                </div>
              )}
            </>
          )}
          {isPlaying && (
            <IconButton
              icon={<X size={13} />}
              label={`收起 ${asset.name}`}
              tabIndex={innerTabIndex}
              className="absolute right-1.5 top-1.5 z-10 bg-panel/90"
              onClick={() => setPlayingId(null)}
            />
          )}
        </div>
        <div className="flex shrink-0 flex-col gap-1 p-2">
          <span className="min-w-0 truncate text-xs font-semibold text-ink" title={asset.name}>
            {asset.name}
          </span>
          <div className="flex flex-wrap items-center gap-1 text-meta text-ink-mute">
            <Chip>
              {asset.categoryId ? (categoryName.get(asset.categoryId) ?? '未分类') : '未分类'}
            </Chip>
            <Chip>{where}</Chip>
            <span>{asset.durationSec ? formatDuration(asset.durationSec) : '—'}</span>
          </div>
        </div>

        {canSelect && (
          <label className="absolute left-1 top-1 z-10 grid h-6 w-6 cursor-pointer place-items-center rounded">
            <input
              type="checkbox"
              aria-label={`选择 ${asset.name}`}
              tabIndex={innerTabIndex}
              checked={selected.has(asset.id)}
              disabled={listPlaceholder}
              onChange={() => toggleSelected(asset.id)}
              className="h-4 w-4 accent-primary"
            />
          </label>
        )}

        {canManage && (
          <div
            role="group"
            aria-label={`操作 ${asset.name}`}
            className="flex shrink-0 items-stretch border-t border-line bg-panel"
          >
            <IconButton
              icon={<Pencil size={13} />}
              label={`编辑 ${asset.name}`}
              tabIndex={innerTabIndex}
              className="h-7 min-w-0 flex-1 rounded-none"
              onClick={() => {
                setPlayingId(null);
                setDetailId(asset.id);
              }}
            />
            <IconButton
              icon={<Tags size={13} />}
              label={`设置 ${asset.name} 的标签`}
              tabIndex={innerTabIndex}
              className="h-7 min-w-0 flex-1 rounded-none border-l border-line"
              onClick={() => setQuickEdit({ asset, mode: 'tags' })}
            />
            <IconButton
              icon={<Layers size={13} />}
              label={`设置 ${asset.name} 的类别`}
              tabIndex={innerTabIndex}
              className="h-7 min-w-0 flex-1 rounded-none border-l border-line"
              onClick={() => setQuickEdit({ asset, mode: 'category' })}
            />
            <IconButton
              icon={<Trash2 size={13} />}
              label={`移出 ${asset.name}`}
              tabIndex={innerTabIndex}
              className="h-7 min-w-0 flex-1 rounded-none border-l border-line"
              onClick={() => setConfirmRemove(asset.id)}
            />
          </div>
        )}
      </article>
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="镜头库"
        meta={headerMeta}
        actions={
          /* 420px 下四个操作按一行排会溢出：允许换行，右对齐保持与标题同侧。 */
          <div className="flex flex-wrap justify-end gap-1.5">
            {canViewClassifyHistory && (
              <Button
                icon={<History size={14} />}
                title="查看全部 AI 分类任务：运行中可继续看进度，结束后可回看并审核建议"
                onClick={() => {
                  setClassifyHistoryInstant(false);
                  setClassifyHistoryOpen(true);
                }}
              >
                分类任务历史
              </Button>
            )}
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
                onClick={() => setLocationOpen(true)}
              >
                从素材库添加
              </Button>
            )}
          </div>
        }
      />

      <div className={inProduct ? ASSET_PANE_GRID : 'flex flex-col gap-4'}>
        {inProduct && (
          /* 切换按钮和树放在同一个网格子项里：桌面网格仍是「目录列 + 内容列」两列。 */
          <div className="flex min-w-0 flex-col gap-2">
            <button
              type="button"
              aria-expanded={treeOpen}
              aria-controls="folder-tree-pane"
              onClick={() => setTreeOpen((open) => !open)}
              className="flex items-center justify-between gap-2 rounded-panel border border-line bg-panel px-3 py-2 text-left text-xs font-semibold text-ink transition-colors hover:border-ink-soft focus-ring xl:hidden"
            >
              <span className="min-w-0 truncate">目录 · {treeLayerName}</span>
              <ChevronRight
                size={14}
                aria-hidden
                className={cn(
                  'shrink-0 text-ink-mute transition-transform',
                  treeOpen && 'rotate-90',
                )}
              />
            </button>
            <div
              id="folder-tree-pane"
              data-testid="folder-tree-pane"
              className={cn('min-w-0', treeOpen ? 'block' : 'hidden xl:block')}
            >
              {folders.isLoading ? (
                <aside
                  aria-busy
                  className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-2"
                >
                  <Skeleton className="mx-2 mt-1 h-3 w-10 rounded" />
                  {Array.from({ length: 5 }, (_, index) => (
                    <Skeleton key={index} className="h-7 rounded-md" />
                  ))}
                </aside>
              ) : (
                <FolderTreePanel
                  folders={folders.data ?? []}
                  rootLabel={activeProduct?.name ?? (products.isLoading ? '读取中…' : '产品')}
                  value={folderParam}
                  onChange={(value) => updateParam('folder', value)}
                  canManage={canManageTaxonomy}
                  canOpenMenu={canManageTaxonomy || canManage}
                  onManage={() => setFoldersOpen(true)}
                  onDropAssets={moveAssetsTo}
                  onDropFolder={moveFolderTo}
                  onFolderDragStart={setDraggingFolderId}
                  onFolderDragEnd={() => setDraggingFolderId(null)}
                  draggingFolderId={draggingFolderId}
                  onContextMenu={openFolderMenu}
                  renamingId={renamingFolderId}
                  onRename={renameFolder}
                  onRenameCancel={() => setRenamingFolderId(null)}
                />
              )}
            </div>
          </div>
        )}

        <div className={`flex min-w-0 flex-col gap-3 ${view === 'products' ? '' : 'pb-24 max-xl:pb-40'}`}>
          {view === 'products' ? (
            <>
              <div className="flex items-end justify-between gap-3">
                <div>
                  <SectionLabel>产品</SectionLabel>
                  <p className="mt-1 text-meta text-ink-mute">进入产品后管理目录与素材。</p>
                </div>
                <span className="text-meta text-ink-mute">
                  {products.isLoading ? '读取中…' : `${productRows.length} 个`}
                </span>
              </div>

              {products.isLoading ? (
                <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
                  {Array.from({ length: 4 }, (_, index) => (
                    <Skeleton key={index} className="h-32 rounded-panel" />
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
                  {productRows.map((product) => {
                    const previews = product.previewAssets ?? [];
                    return (
                      <button
                        key={product.id}
                        type="button"
                        onClick={() => goTo({ view: 'product', product: product.id })}
                        className="group relative flex min-h-44 flex-col gap-2.5 rounded-panel border border-line bg-panel p-3 text-left transition-colors hover:border-ink-soft focus-ring"
                      >
                        <span className="flex min-w-0 items-center gap-2 text-xs font-semibold text-ink">
                          <Package size={14} className="shrink-0 text-ink-mute" />
                          <span className="min-w-0 truncate">{product.name}</span>
                          {product.archived && <Chip>已归档</Chip>}
                          <span
                            aria-hidden
                            className="ml-auto shrink-0 text-meta text-ink-mute transition-transform group-hover:translate-x-0.5"
                          >
                            →
                          </span>
                        </span>

                        <span aria-hidden className="grid grid-cols-4 gap-1.5">
                          {previews.map((preview) => (
                            <span
                              key={preview.referenceId}
                              className="relative aspect-[9/16] overflow-hidden rounded-md bg-line-soft"
                            >
                              <ProtectedCoverImage
                                src={preview.coverUrl ?? undefined}
                                seed={preview.referenceId}
                                className="h-full w-full"
                              />
                              {preview.durationSec ? (
                                <span className="absolute bottom-1 left-1 rounded bg-black/60 px-1 text-micro text-white">
                                  {formatDuration(Math.round(preview.durationSec))}
                                </span>
                              ) : null}
                            </span>
                          ))}
                          {Array.from(
                            { length: Math.max(0, 4 - previews.length) },
                            (_, index) => (
                              <span
                                key={`empty-${index}`}
                                className="aspect-[9/16] rounded-md border border-dashed border-line-soft bg-panel-soft/40"
                              />
                            ),
                          )}
                        </span>

                        <span className="mt-auto flex flex-col gap-1 text-meta text-ink-mute">
                          <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                            <span>
                              {product.assetCount ?? 0} 条素材 · {product.folderCount ?? 0} 个目录
                            </span>
                            {(product.videoCount ?? 0) > 0 && (
                              <>
                                <span aria-hidden>·</span>
                                <span>{product.videoCount} 视频</span>
                              </>
                            )}
                            {(product.imageCount ?? 0) > 0 && (
                              <>
                                <span aria-hidden>·</span>
                                <span>{product.imageCount} 图片</span>
                              </>
                            )}
                          </span>
                          <span className="flex flex-wrap items-center gap-x-2 text-micro">
                            {(product.totalDurationSec ?? 0) > 0 && (
                              <span>
                                总时长 {formatDuration(Math.round(product.totalDurationSec ?? 0))}
                              </span>
                            )}
                            {product.updatedAt && (
                              <span>最近更新 {formatRelative(product.updatedAt)}</span>
                            )}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="mt-2 flex items-end justify-between gap-3">
                <div>
                  <SectionLabel>全站视图</SectionLabel>
                  <p className="mt-1 text-meta text-ink-mute">跨产品查看与异常清理。</p>
                </div>
              </div>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
                {SPECIAL_VIEWS.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.value}
                      type="button"
                      onClick={() => goTo({ view: item.value, category: item.category })}
                      className="flex min-h-20 items-start gap-2.5 rounded-panel border border-dashed border-line-strong bg-panel/40 p-3 text-left transition-colors hover:border-ink-soft hover:bg-panel focus-ring"
                    >
                      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-line bg-panel text-ink-mute">
                        <Icon size={14} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-xs font-semibold text-ink">{item.label}</span>
                        <span className="mt-1 block text-meta leading-relaxed text-ink-mute">
                          {item.description}
                        </span>
                      </span>
                      <span className="min-w-7 shrink-0 text-right font-mono text-lead font-semibold tabular-nums text-ink">
                        {specialCount(item.value)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </>
          ) : (
            <>
              <nav
                aria-label="当前位置"
                className="flex flex-wrap items-center gap-1.5 text-xs"
              >
                <button
                  type="button"
                  className="text-ink-mute hover:text-ink"
                  onClick={() => goTo({ view: 'products' })}
                >
                  全部产品
                </button>
                <span className="text-ink-mute">/</span>
                {inProduct ? (
                  <>
                    {folderParam === '' ? (
                      <span className="font-semibold text-ink">
                        {activeProduct?.name ?? (products.isLoading ? '读取中…' : '未知产品')}
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="text-ink-mute hover:text-ink"
                        onClick={() => updateParam('folder', '')}
                      >
                        {activeProduct?.name ?? (products.isLoading ? '读取中…' : '未知产品')}
                      </button>
                    )}
                    {folderParam === UNFILED ? (
                      <>
                        <span className="text-ink-mute">/</span>
                        <span className="font-semibold text-ink">未归档</span>
                      </>
                    ) : folderParam ? (
                      breadcrumb.map((folder) => (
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
                      ))
                    ) : null}
                  </>
                ) : (
                  <span className="font-semibold text-ink">
                    {SPECIAL_LABELS[view] ?? '全部素材'}
                  </span>
                )}
              </nav>

              <div className="flex flex-wrap items-center gap-2 rounded-panel border border-line bg-panel px-3 py-2">
                <SearchInput
                  aria-label="搜索剪辑素材"
                  value={q}
                  placeholder="搜索素材名…"
                  onChange={(event) => updateParam('q', event.target.value)}
                  wrapperClassName="w-56"
                />
                <div className="w-36">
                  <Select
                    aria-label="素材排序"
                    value={sort}
                    options={ASSET_SORT_OPTIONS.map((item) => ({
                      value: item.value,
                      label: item.label,
                    }))}
                    onChange={(event) => updateParam('sort', event.target.value)}
                  />
                </div>
                {(q || tagIds.length > 0 || categoryId !== 'all') && (
                  <button
                    type="button"
                    className="text-meta text-ink-mute hover:text-primary"
                    onClick={clearFilters}
                  >
                    清除筛选
                  </button>
                )}
                {canSelect && items.length > 0 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="ml-auto"
                    disabled={listPlaceholder}
                    onClick={toggleAllPage}
                  >
                    {allPageSelected ? '取消全选本页' : '全选本页'}
                  </Button>
                )}
              </div>

              <MixcutTagBar
                categories={categories}
                tags={tags}
                categoryId={categoryId}
                unclassifiedId={UNCLASSIFIED}
                selectedTagId={tagIds[0] ?? null}
                unclassifiedCount={unclassifiedCount}
                scopeCategoryTotal={scopeCategoryTotal}
                loading={taxonomy.isLoading}
                onCategoryChange={setCategoryFilter}
                onTagChange={setTagFilter}
              />

              {inProduct && folderParam !== UNFILED && folders.isLoading ? (
                <>
                  <div className="mt-1 flex items-end justify-between gap-3">
                    <SectionLabel>文件夹</SectionLabel>
                    <p className="text-meta text-ink-mute">正在读取目录…</p>
                  </div>
                  <div aria-busy className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                    {Array.from({ length: 4 }, (_, index) => (
                      <Skeleton
                        key={index}
                        className="h-16 rounded-panel"
                      />
                    ))}
                  </div>
                </>
              ) : showFolderCards ? (
                <>
                  <div className="mt-1 flex items-end justify-between gap-3">
                    <SectionLabel>文件夹</SectionLabel>
                    <p className="text-meta text-ink-mute">
                      {folderParam === '' ? `当前层：${activeProduct?.name ?? '产品'}` : '当前层子目录'} · 点击进入
                    </p>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                    {directFolders.map((folder) => (
                      <FolderCard
                        key={folder.id}
                        name={folder.name}
                        count={folder.assetCount ?? 0}
                        onClick={() => updateParam('folder', folder.id)}
                        onDropAssets={(ids) => moveAssetsTo(folder.id, ids)}
                        onDropFolder={(id) => moveFolderTo(folder.id, id)}
                      />
                    ))}
                  </div>
                </>
              ) : null}

              {canSelect && selected.size > 0 && !listPlaceholder && (
                <div
                  role="region"
                  aria-label="批量操作"
                  className="fixed inset-x-4 bottom-4 z-drawer mx-auto flex max-w-6xl flex-wrap items-center gap-2 rounded-panel border border-line-strong bg-panel px-3 py-2 text-xs shadow-float"
                >
                  {classifyBlocked && (
                    /* 浮在栏上方并截断：绝不作为 flex 子项参与排版，
                       否则禁用原因出现/消失会让 fixed 浮层改高度、顶动页面。
                       颜色走中性提示：这是「暂时不能」，不是出错。 */
                    <span
                      className="pointer-events-none absolute inset-x-3 bottom-full mb-1 truncate rounded-md border border-line bg-panel-soft px-2 py-1 text-meta text-ink-soft shadow-float"
                      title={classifyBlocked}
                    >
                      {classifyBlocked}
                    </span>
                  )}
                  <span className="font-semibold text-ink">已选 {selected.size} 条</span>
                  <Button size="sm" variant="ghost" onClick={resetSelection}>
                    取消选择
                  </Button>
                  {canManage && (
                    <>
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
                    </>
                  )}
                  <Button
                    size="sm"
                    icon={<Sparkles size={13} />}
                    disabled={!!classifyBlocked || bulk.isPending}
                    title={classifyBlocked}
                    onClick={openClassify}
                  >
                    AI 分类
                  </Button>
                  {canManage && inProduct && (
                    /* 只在很宽的屏上露出来：420px～1440px 时这句长说明会把栏挤散。 */
                    <span className="text-ink-mute hidden 2xl:inline">
                      整理目录：Ctrl+X 剪切 → Ctrl+V 粘贴，或直接拖拽
                    </span>
                  )}
                  {canManage && tagsBlockedReason && (
                    <span className="text-meta text-ink-mute">{tagsBlockedReason}</span>
                  )}
                  {canManage && (
                    <>
                      <Button
                        size="sm"
                        disabled={bulk.isPending || bulkTags.length === 0}
                        title={tagsBlockedReason}
                        onClick={() => openBulkTags('addTags')}
                      >
                        加标签
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={bulk.isPending || bulkTags.length === 0}
                        title={tagsBlockedReason}
                        onClick={() => openBulkTags('removeTags')}
                      >
                        去标签
                      </Button>
                      {/* 发丝线把危险操作和普通操作分开：免得手滑点到「移出」。 */}
                      <span aria-hidden className="mx-1 h-4 w-px shrink-0 bg-line" />
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={bulk.isPending}
                        onClick={() => setConfirmRemove('selected')}
                      >
                        移出镜头库
                      </Button>
                    </>
                  )}
                </div>
              )}

              {list.isLoading ? (
                <div className={ASSET_CARD_GRID}>
                  {Array.from({ length: 16 }, (_, index) => (
                    <Skeleton key={index} className="aspect-[9/16] rounded-panel" />
                  ))}
                </div>
              ) : items.length === 0 ? (
                <EmptyState
                  icon={<Library size={28} />}
                  title={emptyText().title}
                  description={emptyText().description}
                  action={
                    canManage && view === 'all' && !q && !tagIds.length && categoryId === 'all' ? (
                      <Button variant="primary" onClick={() => setLocationOpen(true)}>
                        从素材库添加
                      </Button>
                    ) : null
                  }
                />
              ) : (
                <div className={ASSET_CARD_GRID} ref={gridRef}>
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

      {/* 步骤 1：先确定落点（产品 + 目录），之后的选择器才知道该排除哪里的已添加项。 */}
      <AddToMixcutModal
        open={locationOpen}
        mode="location"
        assets={[]}
        categories={categories}
        tags={tags}
        products={productRows}
        folders={allFolders.data ?? []}
        initialProductId={addDefaultProductId}
        initialFolderId={addDefaultFolderId}
        onClose={() => setLocationOpen(false)}
        onConfirm={(_categoryId, _tagIds, nextProductId, nextFolderId) => {
          setLocationOpen(false);
          setDestination({ productId: nextProductId, folderId: nextFolderId });
          setPickerOpen(true);
        }}
      />

      <LibraryPicker
        open={pickerOpen}
        title="从素材库加入镜头库（仅视频）"
        multiple
        kinds={['video']}
        /* 混剪入库才需要的候选收窄与排除：标签筛选、全选当前页、按目标位置
           排除已添加项。上限与后端 `MixcutAssetsIn.library_asset_ids` 对齐。 */
        enableTagFilter
        enableSelectAll
        maxSelection={200}
        excludeLibraryAssetIds={excludeLibraryAssetIds}
        excludeLoading={referencedLoading}
        filterNote={pickerFilterNote}
        emptyDescription={pickerEmptyDescription}
        unavailableReason={pickerUnavailableReason}
        onUpload={() => setUploadOpen(true)}
        uploadDisabledReason={canUploadLibrary ? undefined : '需要资产库上传权限'}
        selectionAdditions={
          uploadedForPicker.length
            ? { assets: uploadedForPicker, revision: uploadRevision }
            : undefined
        }
        onClose={() => {
          setPickerOpen(false);
          /* 确认后组件会紧跟着调 onClose；只有真正的取消才放弃落点，
             否则步骤 3 拿不到 destination，加入请求会丢位置。 */
          if (!pickerConfirmed.current) setDestination(null);
          pickerConfirmed.current = false;
          setUploadOpen(false);
          setUploadedForPicker([]);
          setUploadRevision(0);
        }}
        onConfirm={(assets) => {
          pickerConfirmed.current = true;
          setPickerOpen(false);
          setUploadOpen(false);
          setPending(assets);
          setUploadedForPicker([]);
          setUploadRevision(0);
          setAddOpen(assets.length > 0);
        }}
      />

      {/* 混剪入口只收 mp4：类型范围、提示文案都跟上传弹窗一起收窄；
          资产库标签与共享在这里没有上下文（混剪标签是另一套），整体关掉。
          条件挂载：没打开就不挂，避免页面一进来就跑上传/标签相关的 hook。 */}
      {uploadOpen && (
        <LibraryUploadModal
          open
          tags={[]}
          groups={[]}
          canShare={false}
          canShareDirect={false}
          allowedKinds={['video']}
          unsupportedMessage="此入口只支持 .mp4 视频"
          enableTags={false}
          onUploaded={(asset) => {
            setUploadedForPicker((previous) =>
              previous.some((item) => item.id === asset.id) ? previous : [...previous, asset],
            );
            setUploadRevision((value) => value + 1);
          }}
          onClose={() => setUploadOpen(false)}
        />
      )}

      {/* 步骤 3：位置只读（锁定步骤 1 的落点），只确认类别/标签。 */}
      <AddToMixcutModal
        open={addOpen}
        mode="full"
        lockLocation
        assets={pending}
        categories={categories}
        tags={tags}
        products={productRows}
        folders={allFolders.data ?? []}
        initialProductId={destination?.productId ?? ''}
        initialFolderId={destination?.folderId ?? ''}
        busy={add.isPending}
        onClose={() => {
          setAddOpen(false);
          setPending([]);
          // 取消确认分类也要清掉落点：重开回到步骤 1。
          setDestination(null);
        }}
        onConfirm={(nextCategoryId, nextTagIds) => {
          if (!destination) return;
          add.mutate(
            {
              libraryAssetIds: pending.map((asset) => asset.id),
              // 空串 = 暂不分类：请求里干脆不带 categoryId。
              categoryId: nextCategoryId || undefined,
              tagIds: nextTagIds,
              // 落点用步骤 1 锁定的目标：筛选与最终加入必须是同一个位置。
              productId: destination.productId,
              folderId: destination.folderId,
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
                setDestination(null);
              },
              // 失败要停在这步的提示里：弹窗还开着，用户能改完再试。
              onError: (error) =>
                toast(error instanceof Error ? error.message : '入组失败'),
            },
          );
        }}
      />

      <ProductManagerModal
        open={productsOpen}
        products={productRows}
        loading={products.isLoading}
        error={
          products.error
            ? products.error instanceof Error
              ? products.error.message
              : '产品读取失败'
            : null
        }
        onClose={() => setProductsOpen(false)}
      />

      <FolderManagerModal
        open={foldersOpen}
        productId={productId}
        folders={folders.data ?? []}
        loading={folders.isLoading}
        error={
          folders.error
            ? folders.error instanceof Error
              ? folders.error.message
              : '目录读取失败'
            : null
        }
        onClose={() => setFoldersOpen(false)}
      />

      <TaxonomyManagerModal
        open={taxonomyOpen}
        categories={categories}
        tags={tags}
        loading={taxonomy.isLoading}
        error={
          taxonomy.error
            ? taxonomy.error instanceof Error
              ? taxonomy.error.message
              : '类别读取失败'
            : null
        }
        onClose={() => setTaxonomyOpen(false)}
      />

      <AssetDetailModal
        open={!!detailId}
        referenceId={detailId}
        categories={categories}
        tags={tags}
        canManage={canManage}
        location={detailLocation}
        onClose={() => setDetailId(null)}
      />

      <AssetPreviewModal
        open={!!previewId}
        referenceId={previewId}
        onClose={() => setPreviewId(null)}
      />

      <AssetQuickEditModal
        open={!!quickEdit}
        mode={quickEdit?.mode ?? 'tags'}
        asset={quickEdit?.asset ?? null}
        categories={categories}
        tags={quickEditTags}
        onClose={() => setQuickEdit(null)}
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
          <TagChipPicker tags={bulkTags} value={bulkTagIds} onChange={setBulkTagIds} />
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
        title={confirmRemove === 'selected' ? '把选中的素材移出镜头库？' : '把这条素材移出镜头库？'}
        description="只删除镜头库里的这条素材（组织关系），不会删除素材库原片，也不影响同一原片在其他位置的素材。"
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
            onSuccess: () => {
              // 这条已经不在库里了：留着勾选会让「已选 N 条」比实际可见的多。
              setSelected((current) => {
                const next = new Set(current);
                next.delete(confirmRemove);
                return next;
              });
              toast('已移出镜头库');
            },
            onError: (error) => toast(error instanceof Error ? error.message : '移出失败'),
            onSettled: () => setConfirmRemove(null),
          });
        }}
      />

      <FolderMoveModal
        folder={movingFolder}
        folders={folders.data ?? []}
        busy={folderMutations.update.isPending}
        onClose={() => setMovingFolder(null)}
        onMove={(targetId) => {
          if (!movingFolder) return;
          moveFolderTo(targetId, movingFolder.id);
          setMovingFolder(null);
        }}
      />

      <ConfirmDialog
        open={!!confirmFolderDelete}
        title={`删除目录「${confirmFolderDelete?.name ?? ''}」？`}
        description="只能删除空目录：目录里还有子目录或素材时会拒绝，并列出占用明细。"
        confirmTone="danger"
        confirmLabel="删除"
        busy={folderMutations.remove.isPending}
        onCancel={() => setConfirmFolderDelete(null)}
        onConfirm={() => {
          if (confirmFolderDelete) deleteFolder(confirmFolderDelete);
        }}
      />

      {classifyHistoryOpen && (
        <ClassifyHistoryDialog
          onClose={() => setClassifyHistoryOpen(false)}
          onOpenTask={openClassifyTask}
          instant={classifyHistoryInstant}
        />
      )}

      {classifySession && (
        <ClassifyTaskDialog
          assetIds={classifySession.assetIds}
          taskId={classifySession.taskId}
          canClassify={canClassify}
          categories={categories}
          tags={tags}
          onClose={closeClassifySession}
          onBack={classifySession.fromHistory ? closeClassifySession : undefined}
          instant={classifySession.fromHistory}
          onCreated={(taskId) => {
            setClassifySession((current) =>
              current ? { ...current, taskId } : current,
            );
            // 任务已接管这批素材：旧选择继续挂着会和刷新后的列表对不上。
            resetSelection();
          }}
          onForget={forgetClassifyTask}
        />
      )}

      <ExplorerContextMenu
        position={menu ? { x: menu.x, y: menu.y } : null}
        items={menu?.items ?? []}
        onClose={() => setMenu(null)}
      />
    </div>
  );
}

function FolderCard({
  name,
  count,
  muted = false,
  onClick,
  onDropAssets,
  onDropFolder,
}: {
  name: string;
  count: number;
  muted?: boolean;
  onClick: () => void;
  onDropAssets: (ids: string[]) => void;
  onDropFolder: (folderId: string) => void;
}) {
  const [over, setOver] = useState(false);

  const acceptsDrop = (event: ReactDragEvent<HTMLButtonElement>) => {
    const types = Array.from(event.dataTransfer?.types ?? []);
    return types.includes(ASSET_DRAG_MIME) || types.includes(FOLDER_DRAG_MIME);
  };

  return (
    <button
      type="button"
      onClick={onClick}
      onDragOver={(event) => {
        if (!acceptsDrop(event)) return;
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        const folderId = event.dataTransfer?.getData(FOLDER_DRAG_MIME);
        if (folderId) {
          onDropFolder(folderId);
          return;
        }
        const raw = event.dataTransfer?.getData(ASSET_DRAG_MIME);
        if (!raw) return;
        try {
          const parsed = JSON.parse(raw) as unknown;
          if (Array.isArray(parsed)) {
            const ids = parsed.filter((item): item is string => typeof item === 'string');
            if (ids.length > 0) onDropAssets(ids);
          }
        } catch {
          /* 不是本页发出的拖拽载荷：忽略 */
        }
      }}
      className={`flex min-h-16 items-start gap-2.5 rounded-panel border p-3 text-left transition-colors focus-ring ${
        over
          ? 'border-primary-line bg-primary-soft/50'
          : muted
            ? 'border-dashed border-line-strong bg-panel/40 hover:bg-panel'
            : 'border-line bg-panel hover:border-ink-soft'
      }`}
    >
      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-panel-soft text-ink-mute">
        <Folder size={18} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-xs font-semibold text-ink">{name}</span>
        <span className="mt-1 block text-meta text-ink-mute">{count} 条素材</span>
      </span>
    </button>
  );
}
