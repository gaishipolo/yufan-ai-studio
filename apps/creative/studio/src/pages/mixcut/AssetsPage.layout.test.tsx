import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutFolderOut, MixcutProductOut } from '@/shared/api/schema';
import { ASSET_DRAG_MIME } from '@app/features/mixcut/ui/FolderTreePanel';
import MixcutAssetsPage from './AssetsPage';

const {
  listMock,
  productsMock,
  foldersMock,
  taxonomyMock,
  summaryMock,
  moveMutate,
  patchMutate,
  removeMock,
  folderMutations,
  toastMock,
  detailPropsMock,
} = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  taxonomyMock: vi.fn(),
  summaryMock: vi.fn(),
  moveMutate: vi.fn(),
  patchMutate: vi.fn(),
  removeMock: vi.fn(),
  folderMutations: {
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  },
  toastMock: vi.fn(),
  detailPropsMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: taxonomyMock,
  useMixcutAssetSummary: summaryMock,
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
  useBulkMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useCopyMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useMoveMixcutAssets: () => ({ mutate: moveMutate, isPending: false }),
  useCopyMixcutFolder: () => ({ mutate: vi.fn(), isPending: false }),
  usePatchMixcutAsset: () => ({ mutate: patchMutate, isPending: false }),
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

vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@app/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
/* 详情弹窗自己的查询与视觉另有测试：这里只记录页面传进去的 props。 */
vi.mock('@app/features/mixcut/ui/AssetDetailModal', () => ({
  AssetDetailModal: (props: Record<string, unknown>) => {
    detailPropsMock(props);
    return null;
  },
}));
vi.mock('@app/features/mixcut/ui/ProductManagerModal', () => ({ ProductManagerModal: () => null }));
vi.mock('@app/features/mixcut/ui/FolderManagerModal', () => ({ FolderManagerModal: () => null }));
vi.mock('@app/features/mixcut/ui/TaxonomyManagerModal', () => ({ TaxonomyManagerModal: () => null }));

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
      tags: [
        { id: 'tag_1', categoryId: 'cat_front', name: 'test1', sortOrder: 1, assetCount: 1 },
        { id: 'tag_2', categoryId: 'cat_mid', name: '中段标签', sortOrder: 2, assetCount: 1 },
      ],
    },
  });
  summaryMock.mockReset().mockReturnValue({
    data: { allReferences: 16, unassigned: 1, unfiled: 1, invalid: 0 },
  });
  moveMutate.mockReset();
  patchMutate.mockReset();
  removeMock.mockReset();
  folderMutations.update.mutate.mockReset();
  toastMock.mockReset();
  detailPropsMock.mockReset();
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

function lastListOptions() {
  return listMock.mock.calls.at(-1)?.[1] as { enabled?: boolean } | undefined;
}

describe('镜头库 · 新布局', () => {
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

  it('产品根目录直接用产品名作为树根，不再重复“产品根目录”', () => {
    renderPage('/mixcut/assets?view=product&product=prod_1');

    const nav = screen.getByRole('navigation', { name: '当前位置' });
    expect(within(nav).getByText('春装')).toBeInTheDocument();
    expect(within(nav).queryByText('产品根目录')).not.toBeInTheDocument();

    const tree = screen.getByRole('list', { name: '目录树' }).closest('aside') as HTMLElement;
    expect(within(tree).getByRole('button', { name: '春装' })).toBeInTheDocument();
  });

  it('内容页不显示产品导航，类别计数按产品/目录范围请求', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    expect(screen.queryByText('产品快捷切换；归档产品保留入口。')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '回收站' })).not.toBeInTheDocument();
    expect(screen.getByRole('group', { name: '标签筛选' })).toBeInTheDocument();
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

  it('可以按名称/创建时间排序，当前页可全选', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    expect(lastListParams()).toMatchObject({ sort: '-createdAt' });
    await user.selectOptions(screen.getByLabelText('素材排序'), 'name');
    expect(lastListParams()).toMatchObject({ sort: 'name' });

    const checkbox = screen.getByRole('checkbox', { name: '选择 前段素材.png' });
    await user.click(screen.getByRole('button', { name: '全选本页' }));
    expect(checkbox).toBeChecked();
    expect(screen.getByText(/已选 1 条/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '取消全选本页' }));
    expect(checkbox).not.toBeChecked();
  });

  it('类别和标签是两级单选，标签只列当前类别', async () => {
    const user = userEvent.setup();
    renderPage(
      '/mixcut/assets?view=product&product=prod_1&folder=f_root&category=cat_front&tags=tag_1',
    );

    let tagGroup = screen.getByRole('group', { name: '标签筛选' });
    expect(within(tagGroup).getByRole('button', { name: /test1/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(within(tagGroup).queryByRole('button', { name: /中段标签/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^中段/ }));
    expect(lastListParams()).toMatchObject({ categoryId: 'cat_mid' });
    expect(lastListParams()?.tagIds).toBeUndefined();

    tagGroup = screen.getByRole('group', { name: '标签筛选' });
    const midTag = within(tagGroup).getByRole('button', { name: /中段标签/ });
    expect(within(tagGroup).queryByRole('button', { name: /test1/ })).not.toBeInTheDocument();
    await user.click(midTag);
    expect(lastListParams()).toMatchObject({ categoryId: 'cat_mid', tagIds: ['tag_2'] });
  });

  it('未选类别时点二级标签会自动选中父类别', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    await user.click(screen.getByRole('button', { name: /^中段标签/ }));
    expect(lastListParams()).toMatchObject({ categoryId: 'cat_mid', tagIds: ['tag_2'] });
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

  it('每张素材卡底部有单条操作，不必先进入批量', () => {
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    const group = screen.getByRole('group', { name: '操作 前段素材.png' });
    expect(within(group).getAllByRole('button')).toHaveLength(4);
    expect(within(group).getByRole('button', { name: '编辑 前段素材.png' })).toBeInTheDocument();

    fireEvent.click(within(group).getByRole('button', { name: '设置 前段素材.png 的标签' }));
    let dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('设置标签')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'test1' })).toHaveAttribute(
      'aria-pressed',
      'false',
    );
    fireEvent.click(within(dialog).getByRole('button', { name: '取消' }));

    fireEvent.click(within(group).getByRole('button', { name: '设置 前段素材.png 的类别' }));
    dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('设置类别')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('类别'), { target: { value: 'cat_mid' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '保存' }));
    expect(patchMutate).toHaveBeenCalledWith(
      { id: 'ref_1', body: { categoryId: 'cat_mid' } },
      expect.any(Object),
    );
    fireEvent.click(within(dialog).getByRole('button', { name: '取消' }));

    fireEvent.click(within(group).getByRole('button', { name: '移出 前段素材.png' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('把这条素材移出镜头库？')).toBeInTheDocument();
  });

  it('视频卡点击播放按钮在卡片内播放，不弹编辑框', () => {
    const video: MixcutAssetOut = {
      ...REFERENCE,
      id: 'ref_video',
      name: '片段.mp4',
      kind: 'video',
    };
    listMock.mockReturnValue(queryOf([video]));
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    fireEvent.click(screen.getByRole('button', { name: '播放 片段.mp4' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('视频暂时读不出来')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '收起 片段.mp4' })).toBeInTheDocument();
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

  it('页码超过总页数时自动回到最后一页，不留空列表', async () => {
    listMock.mockReturnValue({
      data: { items: [], total: 24, page: 2, pageSize: 24 },
      isLoading: false,
      isFetching: false,
      error: null,
    });
    renderPage('/mixcut/assets?view=all&page=2');

    await waitFor(() => expect(lastListParams()).toMatchObject({ page: 1 }));
  });

  it('翻页占位数据期间不能全选或勾选旧页素材', () => {
    listMock.mockReturnValue({
      data: { items: [REFERENCE], total: 30, page: 1, pageSize: 24 },
      isLoading: false,
      isFetching: true,
      isPlaceholderData: true,
      error: null,
    });
    renderPage('/mixcut/assets?view=all&page=2');

    expect(screen.getByRole('button', { name: '全选本页' })).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: '选择 前段素材.png' })).toBeDisabled();
  });

  it('批量栏禁用原因浮在栏上方，0px 高度抖动', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=all');

    await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));

    const bar = screen.getByRole('region', { name: '批量操作' });
    const reason = within(bar).getByText('只能对全部未分类的素材发起 AI 分类');
    /* 原因绝对定位 + 截断：脱离 flex 文档流，出现/消失不会改变 fixed 批量栏高度。 */
    expect(reason).toHaveClass('absolute');
    expect(reason).toHaveClass('truncate');
    expect(reason.parentElement).toBe(bar);
    expect(reason).toHaveAttribute('title', '只能对全部未分类的素材发起 AI 分类');
  });

  it('产品内页头同时说明当前层与产品总数', () => {
    renderPage('/mixcut/assets?view=product&product=prod_1');

    expect(screen.getByText('当前层 1 条 · 产品共 3 条')).toBeInTheDocument();
  });

  it('批量禁用原因使用中性提示，不再伪装成错误', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=all');

    await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));

    const reason = screen.getByText('只能对全部未分类的素材发起 AI 分类');
    expect(reason).toHaveClass('bg-panel-soft');
    expect(reason).not.toHaveClass('text-danger-deep');
  });

  it('单条移出成功后从选择集移除，避免已选条数虚高', async () => {
    const user = userEvent.setup();
    removeMock.mockImplementation(
      (_id: string, options: { onSuccess: () => void }) => options.onSuccess(),
    );
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
    expect(screen.getByText(/已选 1 条/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '移出 前段素材.png' }));
    fireEvent.click(screen.getByRole('button', { name: '移出' }));

    expect(screen.queryByText(/已选 1 条/)).not.toBeInTheDocument();
  });

  it('单条移出失败时给出接口错误，不静默关弹窗', async () => {
    removeMock.mockImplementation(
      (_id: string, options: { onError: (error: Error) => void }) =>
        options.onError(new Error('素材已失效')),
    );
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    fireEvent.click(screen.getByRole('button', { name: '移出 前段素材.png' }));
    fireEvent.click(screen.getByRole('button', { name: '移出' }));

    expect(toastMock).toHaveBeenCalledWith('素材已失效');
  });

  it('选中的素材卡有可见 ring，Esc 可取消选择', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    const article = screen.getByRole('button', { name: '打开 前段素材.png' }).closest('article');
    expect(article).not.toBeNull();

    await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
    expect(article).toHaveClass('shadow-selected');
    expect(screen.getByText(/已选 1 条/)).toBeInTheDocument();

    await user.keyboard('{Escape}');
    expect(screen.queryByText(/已选 1 条/)).not.toBeInTheDocument();
  });

  it('窄屏目录树默认收起：点「目录 · 当前层」才展开，桌面断点始终可见', async () => {
    const user = userEvent.setup();
    renderPage('/mixcut/assets?view=product&product=prod_1');

    const toggle = screen.getByRole('button', { name: '目录 · 春装' });
    const pane = screen.getByTestId('folder-tree-pane');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(pane).toHaveClass('hidden');
    // 桌面断点不受折叠影响：收起只对窄屏生效
    expect(pane).toHaveClass('xl:block');

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(pane).not.toHaveClass('hidden');
  });

  it('目录切换按钮按当前层命名：目录名 / 未归档 / 产品根目录', () => {
    const inFolder = renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');
    expect(screen.getByRole('button', { name: '目录 · 根目录' })).toBeInTheDocument();
    inFolder.unmount();

    const unfiled = renderPage('/mixcut/assets?view=product&product=prod_1&folder=unfiled');
    expect(screen.getByRole('button', { name: '目录 · 未归档' })).toBeInTheDocument();
    unfiled.unmount();

    renderPage('/mixcut/assets?view=product&product=prod_1');
    expect(screen.getByRole('button', { name: '目录 · 春装' })).toBeInTheDocument();
  });

  it('切换按钮与目录树同处一个 grid 子容器，桌面布局仍是两列', () => {
    renderPage('/mixcut/assets?view=product&product=prod_1');

    const pane = screen.getByTestId('folder-tree-pane');
    const container = pane.parentElement as HTMLElement;
    expect(screen.getByRole('button', { name: '目录 · 春装' }).parentElement).toBe(container);

    const grid = container.parentElement as HTMLElement;
    expect(grid).toHaveClass('xl:grid-cols-[200px_minmax(0,1fr)]');
    // 网格里只有「目录列 + 内容列」两个子项：多包一层会变成三列
    expect(grid.children).toHaveLength(2);
  });

  it('详情弹窗拿到「产品 / 目录」位置，并为它补拉全量目录', async () => {
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');

    fireEvent.click(screen.getByRole('button', { name: '编辑 前段素材.png' }));

    await waitFor(() =>
      expect(detailPropsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ referenceId: 'ref_1', location: '春装 / 根目录' }),
      ),
    );
    // 全量目录按需打开：位置名不依赖当前产品的目录树有没有加载过
    expect(foldersMock.mock.calls.at(-1)).toEqual([undefined, { enabled: true }]);
  });

  it('未归档与未归属素材的详情位置分别写明', async () => {
    listMock.mockReturnValue(
      queryOf([
        { ...REFERENCE, id: 'ref_unfiled', name: '未归档素材.png', folderId: '' },
        { ...REFERENCE, id: 'ref_free', name: '散料.png', productId: '' },
      ]),
    );
    renderPage('/mixcut/assets?view=all');

    fireEvent.click(screen.getByRole('button', { name: '编辑 未归档素材.png' }));
    await waitFor(() =>
      expect(detailPropsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ location: '春装 / 未归档' }),
      ),
    );

    fireEvent.click(screen.getByRole('button', { name: '编辑 散料.png' }));
    await waitFor(() =>
      expect(detailPropsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ location: '未归属产品' }),
      ),
    );
  });
});

describe('镜头库 · 卡片 roving tabindex', () => {
  beforeEach(setup);

  const SECOND: MixcutAssetOut = {
    ...REFERENCE,
    id: 'ref_2',
    libraryAssetId: 'lib_2',
    name: '中段素材.png',
  };

  /** 两张素材的列表：整墙只留一个 Tab 停靠点，其余靠方向键扫。 */
  function twoCards() {
    listMock.mockReturnValue(queryOf([REFERENCE, SECOND]));
    renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');
    const [first, second] = screen.getAllByRole('article');
    return { first, second };
  }

  it('整个列表只有第一张卡在 Tab 序列里，其余为 -1', () => {
    const { first, second } = twoCards();

    expect(first).toHaveAttribute('tabindex', '0');
    expect(second).toHaveAttribute('tabindex', '-1');
    // 非当前卡的内部按钮也不占 Tab 停靠点，否则整墙仍是几十个停靠点。
    expect(screen.getByRole('button', { name: '打开 前段素材.png' })).toHaveAttribute(
      'tabindex',
      '0',
    );
    expect(screen.getByRole('button', { name: '打开 中段素材.png' })).toHaveAttribute(
      'tabindex',
      '-1',
    );
  });

  it('卡片聚焦后左右键按列表顺序移动焦点，Home/End 到首尾', () => {
    const { first, second } = twoCards();

    first.focus();
    fireEvent.keyDown(first, { key: 'ArrowRight' });
    expect(second).toHaveFocus();
    expect(second).toHaveAttribute('tabindex', '0');
    expect(first).toHaveAttribute('tabindex', '-1');
    expect(screen.getByRole('button', { name: '打开 中段素材.png' })).toHaveAttribute(
      'tabindex',
      '0',
    );
    expect(screen.getByRole('button', { name: '打开 前段素材.png' })).toHaveAttribute(
      'tabindex',
      '-1',
    );

    fireEvent.keyDown(second, { key: 'ArrowLeft' });
    expect(first).toHaveFocus();

    fireEvent.keyDown(first, { key: 'End' });
    expect(second).toHaveFocus();

    fireEvent.keyDown(second, { key: 'Home' });
    expect(first).toHaveFocus();
  });

  it('Space 在有选择权限时勾选当前卡，再按一次取消', () => {
    const { first } = twoCards();
    const checkbox = screen.getByRole('checkbox', { name: '选择 前段素材.png' });

    first.focus();
    fireEvent.keyDown(first, { key: ' ' });
    expect(checkbox).toBeChecked();

    fireEvent.keyDown(first, { key: ' ' });
    expect(checkbox).not.toBeChecked();
  });

  it('Enter 触发主操作，不顺手打开编辑/批量弹窗', () => {
    const { first } = twoCards();

    first.focus();
    expect(() => fireEvent.keyDown(first, { key: 'Enter' })).not.toThrow();
    expect(screen.getByRole('button', { name: '打开 前段素材.png' })).toBeInTheDocument();
    expect(screen.queryByText('设置标签')).not.toBeInTheDocument();
    expect(screen.queryByText('把这条素材移出镜头库？')).not.toBeInTheDocument();
  });

  it('卡片内部按钮的方向键不被卡片抢走', () => {
    const { second } = twoCards();
    const open = screen.getByRole('button', { name: '打开 前段素材.png' });

    open.focus();
    fireEvent.keyDown(open, { key: 'ArrowRight' });
    expect(open).toHaveFocus();
    expect(second).not.toHaveFocus();
  });

  it('卡片上的 Shift+F10 / Ctrl+C 仍走全局快捷键，不被卡片的键盘逻辑拦下', async () => {
    const { first, second } = twoCards();
    first.focus();

    fireEvent.keyDown(first, { key: 'F10', shiftKey: true });
    const menu = await screen.findByRole('menu');
    fireEvent.keyDown(menu, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument());

    fireEvent.keyDown(first, { key: 'c', ctrlKey: true });
    expect(toastMock).toHaveBeenCalled();
    expect(second).not.toHaveFocus();
  });
});

describe('镜头库 · URL 参数归一', () => {
  beforeEach(setup);

  it('非法 view 回落产品墙，且不查引用列表', () => {
    renderPage('/mixcut/assets?view=bogus');

    expect(screen.getByText('春装')).toBeInTheDocument();
    expect(screen.queryByText('全部产品')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('标签筛选')).not.toBeInTheDocument();
    expect(lastListOptions()).toMatchObject({ enabled: false });
  });

  it('view=product 但缺产品参数时同样回产品墙', () => {
    renderPage('/mixcut/assets?view=product');

    expect(screen.getByText('春装')).toBeInTheDocument();
    expect(screen.queryByLabelText('标签筛选')).not.toBeInTheDocument();
    expect(lastListOptions()).toMatchObject({ enabled: false });
  });

  it('page 取整：page=1.5 按第 1 页查询', () => {
    listMock.mockReturnValue({
      data: { items: [], total: 100, page: 1, pageSize: 24 },
      isLoading: false,
      isFetching: false,
      error: null,
    });
    renderPage('/mixcut/assets?view=all&page=1.5');

    expect(lastListParams()).toMatchObject({ page: 1 });
  });

  it('搜索词防抖后去掉首尾空格再发给后端', async () => {
    renderPage('/mixcut/assets?view=all&q=%20abc%20');

    await waitFor(() => expect(lastListParams()).toMatchObject({ q: 'abc' }));
  });
});
