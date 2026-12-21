import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutFolderOut, MixcutProductOut } from '@/shared/api/schema';
import MixcutAssetsPage from './AssetsPage';

const { listMock, productsMock, foldersMock, bulkMock, removeMock, mutationsStub } =
  vi.hoisted(() => ({
    listMock: vi.fn(),
    productsMock: vi.fn(),
    foldersMock: vi.fn(),
    bulkMock: vi.fn(),
    removeMock: vi.fn(),
    mutationsStub: () => ({
      create: { mutate: vi.fn(), isPending: false },
      update: { mutate: vi.fn(), isPending: false },
      remove: { mutate: vi.fn(), isPending: false },
    }),
  }));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => ({
    data: {
      categories: [
        { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1 },
        { id: 'cat_mid', name: '中段', sortOrder: 2, assetCount: 0 },
        { id: 'cat_back', name: '后段', sortOrder: 3, assetCount: 0 },
      ],
      tags: [],
      unclassified: 1,
    },
  }),
  useMixcutAssetSummary: () => ({
    data: { allReferences: 4, unassigned: 1, unfiled: 2, unclassified: 2, invalid: 0 },
  }),
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useMixcutAssets: listMock,
  useMixcutReferencedLibraryIds: () => ({
    data: { libraryAssetIds: [], total: 0 },
    isPending: false,
    isError: false,
  }),
  useAddMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useRemoveMixcutAsset: () => ({ mutate: removeMock, isPending: false }),
  useBulkMixcutAssets: () => ({ mutate: bulkMock, isPending: false }),
  useCopyMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useMoveMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useCopyMixcutFolder: () => ({ mutate: vi.fn(), isPending: false }),
  usePatchMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useMixcutAssetDetail: () => ({ data: undefined, isLoading: false }),
  useMixcutAssetVideo: () => ({ url: null, isLoading: false }),
  useProductMutations: mutationsStub,
  useFolderMutations: mutationsStub,
  // AI 分类相关：本文件不打开弹窗，只补桩，避免以后打开审核视图因缺 hook 直接崩。
  useCreateMixcutClassifyTask: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelMixcutClassifyTask: () => ({ mutate: vi.fn(), isPending: false }),
  useMixcutClassifyTask: () => ({
    data: undefined,
    isError: false,
    error: null,
    isPending: false,
  }),
  useApplyMixcutClassifyTask: () => ({ mutate: vi.fn(), isPending: false }),
  useRetryMixcutClassifySuggestion: () => ({ mutate: vi.fn(), isPending: false }),
  useMixcutClassifyHistory: () => ({
    data: { items: [], total: 0, page: 1, pageSize: 10 },
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
  }),
}));

vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@/shared/lib/toast', () => ({ toast: vi.fn() }));

/* 弹窗型组件各自有自己的查询与行为，这里只验「浏览结构」，替掉省一层。 */
vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@app/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
vi.mock('@app/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@app/features/mixcut/ui/TaxonomyManagerModal', () => ({
  TaxonomyManagerModal: () => null,
}));

const REFERENCE: MixcutAssetOut = {
  id: 'ref_1',
  libraryAssetId: 'lib_1',
  productId: '',
  folderId: '',
  name: '前段素材.png',
  kind: 'image',
  categoryId: 'cat_front',
  tagIds: [],
  valid: true,
  createdAt: '2026-12-01T00:00:00Z',
};

const PRODUCT: MixcutProductOut = {
  id: 'prod_1',
  name: '春装',
  sortOrder: 1,
  assetCount: 3,
  folderCount: 2,
};

function folder(
  id: string,
  name: string,
  parentId = '',
  sortOrder = 0,
  assetCount = 0,
): MixcutFolderOut {
  return { id, productId: 'prod_1', parentId, name, sortOrder, assetCount };
}

const FOLDERS: MixcutFolderOut[] = [
  folder('f_root', '根目录', '', 1, 3),
  folder('f_child', '子目录', 'f_root', 1, 2),
];

function queryOf(items: MixcutAssetOut[], total = items.length) {
  return {
    data: { items, total, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  };
}

function productsOf(items: MixcutProductOut[]) {
  return { data: items, isLoading: false, error: null };
}

function foldersOf(items: MixcutFolderOut[]) {
  return { data: items, isLoading: false, error: null };
}

function renderPage(entry = '/mixcut/assets') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <MixcutAssetsPage />
    </MemoryRouter>,
  );
}

/** `useMixcutAssets(params, options)` 的最后一组参数：查询条件与开关分开断言。 */
function lastListCall() {
  const call = listMock.mock.calls.at(-1);
  return {
    params: call?.[0] as Record<string, unknown> | undefined,
    options: call?.[1] as { enabled?: boolean } | undefined,
  };
}

describe('镜头库 · 产品卡片墙', () => {
  beforeEach(() => {
    listMock.mockReset().mockReturnValue(queryOf([]));
    productsMock.mockReset().mockReturnValue(productsOf([]));
    foldersMock.mockReset().mockReturnValue(foldersOf([]));
    bulkMock.mockReset();
  });

  it('没有产品时给出产品墙空状态，并可打开产品管理新建产品', async () => {
    const user = userEvent.setup();
    renderPage();

    expect(screen.getByText('还没有产品')).toBeInTheDocument();
    expect(screen.getByText(/先建一个产品/)).toBeInTheDocument();
    const create = screen.getByRole('button', { name: '新建产品' });
    expect(create).toBeEnabled();
    // 产品墙不该顺手打一次引用列表：列表查询被显式关掉
    expect(lastListCall().options).toEqual({ enabled: false, keepPreviousData: false });
    // 目录树同理：没进产品就不拉全量文件夹；入库弹窗没开也不拉
    expect(foldersMock.mock.calls.at(-1)?.[1]).toEqual({ enabled: false });

    await user.click(create);
    expect(within(screen.getByRole('dialog')).getByText('管理产品')).toBeInTheDocument();
  });

  it('产品卡片显示素材数与目录数，点进去按产品筛素材', async () => {
    productsMock.mockReturnValue(productsOf([PRODUCT]));
    const user = userEvent.setup();
    renderPage();

    const card = screen.getByRole('button', { name: /春装.*3 条素材 · 2 个目录/ });
    expect(within(card).getByText('3 条素材 · 2 个目录')).toBeInTheDocument();

    await user.click(card);

    expect(lastListCall().params).toMatchObject({
      productId: 'prod_1',
      pageSize: 24,
    });
  });
});

describe('镜头库 · 目录树与面包屑', () => {
  beforeEach(() => {
    listMock.mockReset().mockReturnValue(queryOf([REFERENCE]));
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCT]));
    foldersMock.mockReset().mockReturnValue(foldersOf(FOLDERS));
    bulkMock.mockReset();
  });

  it('进入产品后显示目录树，点目录按 folderId 筛选', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1');

    expect(lastListCall().params).toMatchObject({ productId: 'prod_1', unfiled: true });

    const tree = screen.getByLabelText('目录树');
    expect(within(tree).getByRole('button', { name: /^根目录/ })).toBeInTheDocument();
    expect(within(tree).getByRole('button', { name: /^子目录/ })).toBeInTheDocument();

    await user.click(within(tree).getByRole('button', { name: /^根目录/ }));

    expect(lastListCall().params).toMatchObject({ productId: 'prod_1', folderId: 'f_root' });
  });

  it('面包屑按父子关系展开，且中间层可点回上级', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_child');

    const nav = screen.getByRole('navigation', { name: '当前位置' });
    expect(within(nav).getByText('全部产品')).toBeInTheDocument();
    expect(within(nav).getByText('春装')).toBeInTheDocument();
    expect(within(nav).getByText('根目录')).toBeInTheDocument();
    expect(within(nav).getByText('子目录')).toBeInTheDocument();

    await user.click(within(nav).getByRole('button', { name: '根目录' }));
    expect(lastListCall().params).toMatchObject({ folderId: 'f_root' });
  });

  it('目录树可以收起和展开子目录', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1');

    const tree = screen.getByLabelText('目录树');
    expect(within(tree).getByRole('button', { name: /^子目录/ })).toBeInTheDocument();

    await user.click(within(tree).getByRole('button', { name: '收起 根目录' }));
    expect(within(tree).queryByRole('button', { name: /^子目录/ })).not.toBeInTheDocument();

    await user.click(within(tree).getByRole('button', { name: '展开 根目录' }));
    expect(within(tree).getByRole('button', { name: /^子目录/ })).toBeInTheDocument();
  });
});

describe('镜头库 · 批量整理', () => {
  beforeEach(() => {
    listMock.mockReset().mockReturnValue(queryOf([REFERENCE]));
    productsMock.mockReset().mockReturnValue(
      productsOf([PRODUCT, { id: 'prod_2', name: '秋装', sortOrder: 2 }]),
    );
    foldersMock.mockReset().mockReturnValue(foldersOf(FOLDERS));
    bulkMock.mockReset();
  });

  it('未归属视图可以批量移出镜头库', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=unassigned');

    await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
    await user.click(screen.getByRole('button', { name: '移出镜头库' }));
    await user.click(screen.getByRole('button', { name: '移出' }));

    expect(bulkMock).toHaveBeenCalledWith(
      expect.objectContaining({ assetIds: ['ref_1'], action: 'remove' }),
      expect.anything(),
    );
  });

  it('批量设产品发出 setProduct；目录移动走资源管理器拖拽/剪贴板，不再有「移动到…」长列表', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1');

    await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
    await user.selectOptions(screen.getByLabelText('批量设产品'), 'prod_2');
    await user.click(screen.getByRole('button', { name: '设产品' }));

    expect(bulkMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ assetIds: ['ref_1'], action: 'setProduct', productId: 'prod_2' }),
      expect.anything(),
    );
    expect(screen.queryByLabelText('批量移动目录')).not.toBeInTheDocument();
  });
});

describe('镜头库 · 未归属 / 未归档视图', () => {
  beforeEach(() => {
    listMock.mockReset();
    productsMock.mockReset().mockReturnValue(productsOf([]));
    foldersMock.mockReset().mockReturnValue(foldersOf([]));
    bulkMock.mockReset();
  });

  it('未归属视图只查未归属引用，卡片标出位置', () => {
    listMock.mockReturnValue(queryOf([REFERENCE]));
    renderPage('/mixcut/assets?view=unassigned');

    expect(lastListCall().params).toMatchObject({ unassignedProduct: true });
    // 未归属视图不能顺手带上产品筛选，否则永远查不到东西
    expect(lastListCall().params).not.toHaveProperty('productId');
    expect(screen.getByText('前段素材.png')).toBeInTheDocument();
    expect(screen.getByText('未归属产品')).toBeInTheDocument();
  });

  it('未归档视图查 folderId 为空的引用', () => {
    listMock.mockReturnValue(queryOf([{ ...REFERENCE, id: 'ref_2', productId: 'prod_1' }]));
    renderPage('/mixcut/assets?view=unfiled');

    expect(lastListCall().params).toMatchObject({ unfiled: true });
    // 侧栏位置项 + 卡片位置 chip 都写「未归档」
    expect(screen.getAllByText('未归档').length).toBeGreaterThan(1);
  });

  it('没有未归属素材时给出这个视图专属的空状态', () => {
    listMock.mockReturnValue(queryOf([]));
    renderPage('/mixcut/assets?view=unassigned');

    expect(screen.getByText('没有未归属的素材')).toBeInTheDocument();
  });
});
describe('镜头库 · 未分类', () => {
  beforeEach(() => {
    listMock.mockReset();
    productsMock.mockReset().mockReturnValue(productsOf([PRODUCT]));
    foldersMock.mockReset().mockReturnValue(foldersOf(FOLDERS));
    bulkMock.mockReset();
  });

  it('产品墙有未分类全站入口，点进去只查未分类素材', async () => {
    listMock.mockReturnValue(queryOf([]));
    const user = userEvent.setup();
    renderPage();

    const card = screen.getByRole('button', { name: /未分类/ });
    expect(within(card).getByText('还没设类别')).toBeInTheDocument();
    // 计数来自 /mixcut/assets/summary 的 unclassified
    expect(within(card).getByText('2')).toBeInTheDocument();

    await user.click(card);

    expect(lastListCall().params).toMatchObject({ unclassified: true, invalid: false });
    expect(lastListCall().params?.categoryId).toBeUndefined();
  });

  it('未分类素材卡显示「未分类」，不显示任何类别名', () => {
    listMock.mockReturnValue(
      queryOf([
        { ...REFERENCE, id: 'ref_u', name: '待整理.png', categoryId: null, tagIds: [] },
      ]),
    );
    renderPage('/mixcut/assets?view=all');

    const card = screen.getByText('待整理.png').closest('article') as HTMLElement;
    expect(within(card).getByText('未分类')).toBeInTheDocument();
    expect(within(card).queryByText('前段')).not.toBeInTheDocument();
  });

  it('产品内可按未分类筛选，计数跟当前范围走且标签筛选不可用', async () => {
    listMock.mockReturnValue(queryOf([{ ...REFERENCE, categoryId: null }]));
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1');

    const chip = screen.getByRole('button', { name: /未分类/ });
    expect(chip).toHaveTextContent('1');
    expect(chip).toHaveAttribute('aria-pressed', 'false');

    await user.click(chip);

    expect(lastListCall().params).toMatchObject({
      productId: 'prod_1',
      unclassified: true,
    });
    expect(lastListCall().params?.categoryId).toBeUndefined();
    // 未分类素材没有标签：标签行只说明原因，不给可点的“全部标签”。
    expect(
      within(screen.getByRole('group', { name: '标签筛选' })).getByText(
        '未分类素材没有标签',
      ),
    ).toBeInTheDocument();
  });

  it('从全站未分类视图点具体类别会离开这个视图', async () => {
    listMock.mockReturnValue(queryOf([]));
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=unclassified&category=__unclassified');

    await user.click(screen.getByRole('button', { name: /前段/ }));

    expect(lastListCall().params).toMatchObject({ categoryId: 'cat_front' });
    expect(lastListCall().params).not.toHaveProperty('unclassified');
  });

  it('没有未分类素材时给出专属空状态', () => {
    listMock.mockReturnValue(queryOf([]));
    // 手写链接只带 view、不带 category 哨兵：筛选与高亮都要落在未分类上
    renderPage('/mixcut/assets?view=unclassified');

    expect(lastListCall().params).toMatchObject({ unclassified: true });
    expect(screen.getByRole('button', { name: /未分类/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(screen.getByText('没有未分类的素材')).toBeInTheDocument();
  });

  it('未分类视图里搜不到东西时说「没有匹配」，不说「素材都设好类别了」', () => {
    listMock.mockReturnValue(queryOf([]));
    renderPage('/mixcut/assets?view=unclassified&q=zzz');

    // 搜索是筛选条件，优先级高于范围本身：否则文案与事实相反。
    expect(screen.getByText('没有匹配的素材')).toBeInTheDocument();
    expect(screen.queryByText('没有未分类的素材')).not.toBeInTheDocument();
  });

  it('未分类视图的「清除筛选」会回到全部素材，不做死控件', async () => {
    listMock.mockReturnValue(queryOf([]));
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=unclassified');

    await user.click(screen.getByRole('button', { name: '清除筛选' }));

    expect(lastListCall().params).not.toHaveProperty('unclassified');
    expect(lastListCall().params?.categoryId).toBeUndefined();
    // 回到了全站范围：类别高亮落在「全部类别」上。
    expect(screen.getByRole('button', { name: /全部类别/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });
});
