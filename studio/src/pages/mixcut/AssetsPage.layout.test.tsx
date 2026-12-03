import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutFolderOut, MixcutProductOut } from '@/shared/api/schema';
import { ASSET_DRAG_MIME } from '@/features/mixcut/ui/FolderTreePanel';
import MixcutAssetsPage from './AssetsPage';

const {
  listMock,
  productsMock,
  foldersMock,
  taxonomyMock,
  summaryMock,
  moveMutate,
  folderMutations,
  toastMock,
} = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  taxonomyMock: vi.fn(),
  summaryMock: vi.fn(),
  moveMutate: vi.fn(),
  folderMutations: {
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  },
  toastMock: vi.fn(),
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: taxonomyMock,
  useMixcutAssetSummary: summaryMock,
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useMixcutAssets: listMock,
  useAddMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useRemoveMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useBulkMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useCopyMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useMoveMixcutAssets: () => ({ mutate: moveMutate, isPending: false }),
  useCopyMixcutFolder: () => ({ mutate: vi.fn(), isPending: false }),
  useProductMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
  useFolderMutations: () => folderMutations,
}));

vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
vi.mock('@/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@/features/mixcut/ui/ProductManagerModal', () => ({ ProductManagerModal: () => null }));
vi.mock('@/features/mixcut/ui/FolderManagerModal', () => ({ FolderManagerModal: () => null }));
vi.mock('@/features/mixcut/ui/TaxonomyManagerModal', () => ({ TaxonomyManagerModal: () => null }));

const PRODUCTS: MixcutProductOut[] = [
  { id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 3, folderCount: 2 },
  { id: 'prod_2', name: '秋装', sortOrder: 2, assetCount: 1, folderCount: 1 },
];

function folder(
  id: string,
  name: string,
  parentId: string,
  sortOrder: number,
  assetCount: number,
): MixcutFolderOut {
  return { id, productId: 'prod_1', parentId, name, sortOrder, assetCount };
}

const FOLDERS: MixcutFolderOut[] = [
  folder('f_root', '根目录', '', 1, 2),
  folder('f_child', '子目录', 'f_root', 1, 1),
  folder('f_other', '另一个', '', 2, 1),
];

const REFERENCE: MixcutAssetOut = {
  id: 'ref_1',
  libraryAssetId: 'lib_1',
  productId: 'prod_1',
  folderId: 'f_root',
  name: '前段素材.png',
  kind: 'image',
  categoryId: 'cat_front',
  tagIds: [],
  valid: true,
  createdAt: '2026-12-01T00:00:00Z',
};

function queryOf(items: MixcutAssetOut[] = [REFERENCE]) {
  return {
    data: { items, total: items.length, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  };
}

function setup() {
  listMock.mockReset().mockReturnValue(queryOf());
  productsMock.mockReset().mockReturnValue({ data: PRODUCTS, isLoading: false });
  foldersMock.mockReset().mockReturnValue({ data: FOLDERS, isLoading: false });
  taxonomyMock.mockReset().mockReturnValue({
    data: {
      categories: [
        { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 2 },
        { id: 'cat_mid', name: '中段', sortOrder: 2, assetCount: 1 },
      ],
      tags: [{ id: 'tag_1', name: 'test1', sortOrder: 1, assetCount: 1 }],
    },
  });
  summaryMock.mockReset().mockReturnValue({
    data: { allReferences: 16, unassigned: 1, unfiled: 1, invalid: 0 },
  });
  moveMutate.mockReset();
  folderMutations.update.mutate.mockReset();
  toastMock.mockReset();
}

function renderPage(entry = '/mixcut/assets') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <MixcutAssetsPage />
    </MemoryRouter>,
  );
}

function lastListParams() {
  return listMock.mock.calls.at(-1)?.[0] as Record<string, unknown> | undefined;
}

describe('剪辑素材库 · 新布局', () => {
  beforeEach(setup);

  it('产品墙直接展示产品卡与四张特殊卡，不再显示左侧产品列表', () => {
    renderPage();

    expect(screen.getByText('春装')).toBeInTheDocument();
    expect(screen.queryByText('全部产品')).not.toBeInTheDocument();
    expect(screen.getByText('全部素材')).toBeInTheDocument();
    expect(screen.getByText('未归属')).toBeInTheDocument();
    expect(screen.getByText('未归档')).toBeInTheDocument();
    expect(screen.getByText('失效')).toBeInTheDocument();
    expect(screen.getByText('16')).toBeInTheDocument();
    expect(screen.queryByText(/全部类别/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('标签筛选')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('全部素材'));
    expect(lastListParams()).toMatchObject({ invalid: false });
    expect(taxonomyMock.mock.calls.at(-1)?.[0]).toEqual({ invalid: false });
  });

  it('内容页不显示产品导航，类别计数按产品/目录范围请求', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    expect(screen.queryByText('产品快捷切换；归档产品保留入口。')).not.toBeInTheDocument();
    expect(screen.getByLabelText('标签筛选')).toBeInTheDocument();
    expect(taxonomyMock).toHaveBeenCalledWith({
      productId: 'prod_1',
      folderId: 'f_root',
      invalid: false,
    });
    expect(lastListParams()).toMatchObject({
      productId: 'prod_1',
      folderId: 'f_root',
      invalid: false,
    });

    expect(screen.getAllByText('子目录').length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: /子目录.*1 条素材/ }));
    expect(lastListParams()).toMatchObject({
      productId: 'prod_1',
      folderId: 'f_child',
      invalid: false,
    });
  });

  it('切回产品墙再进另一个产品会清空类别、标签和搜索', async () => {
    const user = userEvent.setup();
    renderPage(
      '/mixcut/assets?view=product&product=prod_1&category=cat_front&tags=tag_1&q=abc',
    );

    await user.click(screen.getByRole('button', { name: '全部产品' }));
    const card = screen.getByRole('button', { name: /秋装.*1 条素材 · 1 个目录/ });
    await user.click(card);
    await new Promise((resolve) => setTimeout(resolve, 300));

    const params = lastListParams();
    expect(params).toMatchObject({ productId: 'prod_2', invalid: false });
    expect(params?.categoryId).toBeUndefined();
    expect(params?.tagIds).toBeUndefined();
    expect(params?.q).toBeUndefined();
  });

  it('素材卡不把 checkbox 和移除按钮嵌进打开按钮', () => {
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    const open = screen.getByRole('button', { name: '打开 前段素材.png' });
    expect(open.closest('article')).not.toBeNull();
    expect(within(open).queryByRole('checkbox')).toBeNull();
    expect(within(open).queryByRole('button')).toBeNull();
    expect(screen.getByRole('checkbox', { name: '选择 前段素材.png' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '移出 前段素材.png' })).toBeInTheDocument();
  });

  it('主区文件夹卡可作为素材拖拽落点', () => {
    renderPage('/mixcut/assets?view=product&product=prod_1');
    const card = screen.getByRole('button', { name: /根目录.*2 条素材/ });
    const store = new Map([[ASSET_DRAG_MIME, JSON.stringify(['ref_1'])]]);
    const transfer = {
      types: [ASSET_DRAG_MIME],
      getData: (type: string) => store.get(type) ?? '',
      setData: vi.fn(),
      effectAllowed: '',
      dropEffect: '',
    };
    fireEvent.dragOver(card, { dataTransfer: transfer });
    fireEvent.drop(card, { dataTransfer: transfer });
    expect(moveMutate).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: 'f_root' },
      expect.any(Object),
    );
  });

  it('目录右键「移动到…」打开选择器并把合法目标交给移动接口', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1');

    const tree = screen.getByRole('list', { name: '目录树' });
    fireEvent.contextMenu(within(tree).getByText('根目录'));
    await user.click(screen.getByText('移动到…'));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '另一个' }));
    await user.click(screen.getByRole('button', { name: '移动到此处' }));

    expect(folderMutations.update.mutate).toHaveBeenCalledWith(
      { id: 'f_root', body: { parentId: 'f_other' } },
      expect.any(Object),
    );
  });
});