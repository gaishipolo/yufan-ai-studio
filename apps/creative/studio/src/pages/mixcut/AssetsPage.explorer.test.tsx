import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutFolderOut, MixcutProductOut } from '@/shared/api/schema';
import { ASSET_DRAG_MIME, FOLDER_DRAG_MIME } from '@app/features/mixcut/ui/FolderTreePanel';
import MixcutAssetsPage from './AssetsPage';

const {
  listMock,
  productsMock,
  foldersMock,
  bulkMock,
  copyMock,
  moveMock,
  copyFolderMock,
  folderMutations,
  toastMock,
  canMock,
} = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  bulkMock: vi.fn(),
  copyMock: vi.fn(),
  moveMock: vi.fn(),
  copyFolderMock: vi.fn(),
  folderMutations: {
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  },
  toastMock: vi.fn(),
  canMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => ({
    data: {
      categories: [{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 2 }],
      tags: [],
    },
  }),
  useMixcutAssetSummary: () => ({
    data: { allReferences: 4, unassigned: 1, unfiled: 2, invalid: 0 },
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
  useRemoveMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useBulkMixcutAssets: () => ({ mutate: bulkMock, isPending: false }),
  useCopyMixcutAssets: () => ({ mutate: copyMock, isPending: false }),
  useMoveMixcutAssets: () => ({ mutate: moveMock, isPending: false }),
  useCopyMixcutFolder: () => ({ mutate: copyFolderMock, isPending: false }),
  usePatchMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useMixcutAssetDetail: () => ({ data: undefined, isLoading: false }),
  useMixcutAssetVideo: () => ({ url: null, isLoading: false }),
  useProductMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
  useFolderMutations: () => folderMutations,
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

vi.mock('@/shared/access/use-access', () => ({ useCan: canMock }));
vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@app/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
vi.mock('@app/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@app/features/mixcut/ui/TaxonomyManagerModal', () => ({
  TaxonomyManagerModal: () => null,
}));
vi.mock('@app/features/mixcut/ui/ProductManagerModal', () => ({ ProductManagerModal: () => null }));
vi.mock('@app/features/mixcut/ui/FolderManagerModal', () => ({ FolderManagerModal: () => null }));

const PRODUCT: MixcutProductOut = {
  id: 'prod_1',
  name: '春装',
  sortOrder: 1,
  assetCount: 2,
  folderCount: 2,
};

function folder(id: string, name: string, parentId = '', assetCount = 0): MixcutFolderOut {
  return { id, productId: 'prod_1', parentId, name, sortOrder: 1, assetCount };
}

const FOLDERS = [
  folder('f_root', '根目录', '', 1),
  folder('f_child', '子目录', 'f_root', 2),
  folder('f_other', '另一个', '', 0),
];

function reference(id: string, name: string, folderId = 'f_child'): MixcutAssetOut {
  return {
    id,
    libraryAssetId: `lib_${id}`,
    productId: 'prod_1',
    folderId,
    name,
    kind: 'image',
    categoryId: 'cat_front',
    tagIds: [],
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
  };
}

const ITEMS = [reference('ref_1', '素材一'), reference('ref_2', '素材二')];

function queryOf(items: MixcutAssetOut[]) {
  return {
    data: { items, total: items.length, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  };
}

function renderExplorer(entry = '/mixcut/assets?view=product&product=prod_1&folder=f_child') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <MixcutAssetsPage />
    </MemoryRouter>,
  );
}

/** jsdom 没有完整 DataTransfer：只要类型、setData/getData 够页面判断即可。 */
function dragTransfer() {
  const store = new Map<string, string>();
  const transfer = {
    types: [] as string[],
    effectAllowed: '',
    dropEffect: '',
    setData(type: string, value: string) {
      store.set(type, value);
      transfer.types = [...store.keys()];
    },
    getData(type: string) {
      return store.get(type) ?? '';
    },
  };
  return transfer;
}

function selectAsset(name: string) {
  return screen.getByRole('checkbox', { name: `选择 ${name}` });
}

/** 目录名在树里和面包屑里都会出现：拖拽/右键一律定位树里的那一行。 */
function treeItem(name: string) {
  const tree = screen.getByRole('list', { name: '目录树' });
  return within(tree).getByText(name);
}

describe('镜头库 · 资源管理器（拖拽与剪贴板）', () => {
  beforeEach(() => {
    listMock.mockReset().mockReturnValue(queryOf(ITEMS));
    productsMock.mockReset().mockReturnValue({ data: [PRODUCT], isLoading: false });
    foldersMock.mockReset().mockReturnValue({ data: FOLDERS, isLoading: false });
    bulkMock.mockReset();
    copyMock.mockReset();
    moveMock.mockReset();
    copyFolderMock.mockReset();
    folderMutations.update.mutate.mockReset();
    folderMutations.remove.mutate.mockReset();
    toastMock.mockReset();
    canMock.mockReset().mockReturnValue(true);
  });

  it('Ctrl+C / Ctrl+V 把选中素材复制到当前目录，Ctrl+X / Ctrl+V 改为移动', async () => {
    const user = userEvent.setup();
    renderExplorer();

    await user.click(selectAsset('素材一'));
    await user.keyboard('{Control>}c{/Control}');
    expect(toastMock).toHaveBeenCalledWith('已复制 1 条素材');
    await user.keyboard('{Control>}v{/Control}');
    expect(copyMock).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: 'f_child' },
      expect.anything(),
    );

    await user.keyboard('{Control>}x{/Control}');
    expect(toastMock).toHaveBeenCalledWith('已剪切 1 条素材');
    await user.keyboard('{Control>}v{/Control}');
    expect(moveMock).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: 'f_child' },
      expect.anything(),
    );
  });

  it('移动成功后剪贴板清空，再按 Ctrl+V 不会重复移动', async () => {
    const user = userEvent.setup();
    renderExplorer();

    await user.click(selectAsset('素材一'));
    await user.keyboard('{Control>}x{/Control}');
    await user.keyboard('{Control>}v{/Control}');
    const options = moveMock.mock.calls[0]?.[1] as { onSuccess?: (result: unknown) => void };
    options.onSuccess?.({ moved: 1, skipped: 0 });
    expect(toastMock).toHaveBeenCalledWith('已移动 1 条素材');

    await user.keyboard('{Control>}v{/Control}');
    expect(moveMock).toHaveBeenCalledTimes(1);
  });

  it('右键素材可复制，再右键目录即可粘贴到该目录（跨层粘贴不靠拖拽）', async () => {
    const user = userEvent.setup();
    renderExplorer();

    fireEvent.contextMenu(screen.getByText('素材一'));
    const menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /复制/ }));
    expect(toastMock).toHaveBeenCalledWith('已复制 1 条素材');

    fireEvent.contextMenu(treeItem('根目录'));
    const folderMenu = await screen.findByRole('menu');
    await user.click(within(folderMenu).getByRole('menuitem', { name: /粘贴到「根目录」/ }));
    expect(copyMock).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: 'f_root' },
      expect.anything(),
    );
  });

  it('F2 给当前目录行内改名', async () => {
    const user = userEvent.setup();
    renderExplorer();

    await user.keyboard('{F2}');
    const input = await screen.findByRole('textbox', { name: '重命名 子目录' });
    await user.clear(input);
    await user.type(input, '新子目录{Enter}');
    expect(folderMutations.update.mutate).toHaveBeenCalledWith(
      { id: 'f_child', body: { name: '新子目录' } },
      expect.anything(),
    );
  });

  it('Delete 打开移出确认，确认后才删引用', async () => {
    const user = userEvent.setup();
    renderExplorer();

    await user.click(selectAsset('素材一'));
    await user.keyboard('{Delete}');
    expect(await screen.findByText('把选中的素材移出镜头库？')).toBeInTheDocument();
    expect(screen.getByText(/不会删除素材库原片/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '移出' }));
    expect(bulkMock).toHaveBeenCalledWith(
      expect.objectContaining({ assetIds: ['ref_1'], action: 'remove' }),
      expect.anything(),
    );
  });

  it('把素材拖到目录行就是移动到该目录', async () => {
    renderExplorer();
    const transfer = dragTransfer();
    fireEvent.dragStart(screen.getByText('素材一'), { dataTransfer: transfer });
    const target = treeItem('根目录');
    fireEvent.dragOver(target, { dataTransfer: transfer });
    fireEvent.drop(target, { dataTransfer: transfer });

    expect(moveMock).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: 'f_root' },
      expect.anything(),
    );
  });

  it('目录拖进自己的子树时 UI 拒绝，不发请求并提示原因', () => {
    renderExplorer();
    const transfer = dragTransfer();
    fireEvent.dragStart(treeItem('根目录'), { dataTransfer: transfer });
    expect(transfer.getData(FOLDER_DRAG_MIME)).toBe('f_root');

    const child = treeItem('子目录');
    fireEvent.dragOver(child, { dataTransfer: transfer });
    fireEvent.drop(child, { dataTransfer: transfer });

    expect(folderMutations.update.mutate).not.toHaveBeenCalled();
    expect(toastMock).toHaveBeenCalledWith('不能把目录移到自己的子目录');
    expect(transfer.getData(ASSET_DRAG_MIME)).toBe('');
  });

  it('素材拖到「产品根目录」= 清空目录（folderId 空串）', () => {
    renderExplorer();
    const transfer = dragTransfer();
    fireEvent.dragStart(screen.getByText('素材一'), { dataTransfer: transfer });
    const root = within(
      screen.getByRole('list', { name: '目录树' }).closest('aside') as HTMLElement,
    ).getByRole('button', { name: '春装' });
    fireEvent.dragOver(root, { dataTransfer: transfer });
    fireEvent.drop(root, { dataTransfer: transfer });

    expect(moveMock).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: '' },
      expect.anything(),
    );
  });

  it('产品根目录是粘贴位置：Ctrl+V 复制到 folderId 空串', async () => {
    const user = userEvent.setup();
    renderExplorer('/mixcut/assets?view=product&product=prod_1');

    await user.click(selectAsset('素材一'));
    await user.keyboard('{Control>}c{/Control}');
    await user.keyboard('{Control>}v{/Control}');

    expect(copyMock).toHaveBeenCalledWith(
      { assetIds: ['ref_1'], productId: 'prod_1', folderId: '' },
      expect.anything(),
    );
  });

  it('右键复制目录再粘到另一个目录 = 复制目录结构与引用', async () => {
    const user = userEvent.setup();
    renderExplorer();

    fireEvent.contextMenu(treeItem('根目录'));
    let menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /复制此目录/ }));

    fireEvent.contextMenu(treeItem('另一个'));
    menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /粘贴到「另一个」/ }));

    expect(copyFolderMock).toHaveBeenCalledWith(
      { id: 'f_root', body: { productId: 'prod_1', parentId: 'f_other' } },
      expect.anything(),
    );
  });

  it('复制目录到自己的子目录被拒绝，不发复制请求', async () => {
    const user = userEvent.setup();
    renderExplorer();

    fireEvent.contextMenu(treeItem('根目录'));
    let menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /复制此目录/ }));

    fireEvent.contextMenu(treeItem('子目录'));
    menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /粘贴到「子目录」/ }));

    expect(copyFolderMock).not.toHaveBeenCalled();
    expect(toastMock).toHaveBeenCalledWith('不能把目录移到自己的子目录');
  });

  it('只有素材管理权限时，目录菜单只给复制，不给改名/移动/删除', async () => {
    canMock.mockImplementation(
      (permission: string) => permission === 'mixcut:asset:manage',
    );
    renderExplorer();

    fireEvent.contextMenu(treeItem('根目录'));
    const menu = await screen.findByRole('menu');

    expect(within(menu).getByRole('menuitem', { name: /复制此目录/ })).toBeInTheDocument();
    expect(within(menu).queryByRole('menuitem', { name: /重命名/ })).not.toBeInTheDocument();
    expect(within(menu).queryByRole('menuitem', { name: /移动到/ })).not.toBeInTheDocument();
    expect(within(menu).queryByRole('menuitem', { name: /删除目录/ })).not.toBeInTheDocument();
  });

  it('剪切目录后粘到别的分支 = 改 parent，不进自己的子树', async () => {
    const user = userEvent.setup();
    renderExplorer();

    fireEvent.contextMenu(treeItem('子目录'));
    let menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /剪切此目录/ }));

    fireEvent.contextMenu(treeItem('另一个'));
    menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /粘贴到「另一个」/ }));

    expect(folderMutations.update.mutate).toHaveBeenCalledWith(
      { id: 'f_child', body: { parentId: 'f_other' } },
      expect.anything(),
    );
  });

  it('卡片里按 Shift+F10 或 ContextMenu 键打开同一套右键菜单', async () => {
    const user = userEvent.setup();
    renderExplorer();

    // 键盘用户不用摸鼠标：焦点在卡片的编辑按钮上，Shift+F10 就是右键
    screen.getByRole('button', { name: '编辑 素材一' }).focus();
    await user.keyboard('{Shift>}{F10}{/Shift}');

    const menu = await screen.findByRole('menu');
    expect(within(menu).getByRole('menuitem', { name: /复制/ })).toBeInTheDocument();

    fireEvent.keyDown(menu, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument());

    // ContextMenu 键是右键的另一个键盘等价物（菜单关掉后焦点回到卡片里的按钮）
    const edit = screen.getByRole('button', { name: '编辑 素材一' });
    edit.focus();
    fireEvent.keyDown(edit, { key: 'ContextMenu' });
    expect(await screen.findByRole('menu')).toBeInTheDocument();
  });
});