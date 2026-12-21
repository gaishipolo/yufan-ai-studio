import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryAssetOut, MixcutAssetOut, MixcutFolderOut } from '@/shared/api/schema';
import MixcutAssetsPage from './AssetsPage';

const {
  listMock,
  productsMock,
  foldersMock,
  taxonomyMock,
  summaryMock,
  referencedMock,
  addMutate,
  toastMock,
  pickerProps,
  locationProps,
  fullProps,
  LIB_ASSET,
} = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  taxonomyMock: vi.fn(),
  summaryMock: vi.fn(),
  referencedMock: vi.fn(),
  addMutate: vi.fn(),
  toastMock: vi.fn(),
  pickerProps: {} as Record<string, unknown>,
  locationProps: {} as Record<string, unknown>,
  fullProps: {} as Record<string, unknown>,
  LIB_ASSET: {
    id: 'lib_1',
    name: '原片.mp4',
    kind: 'video',
    origin: 'upload',
    ownerId: 'user_1',
    visibility: 'personal',
    state: 'active',
    createdAt: '2026-12-01T00:00:00Z',
  } as LibraryAssetOut,
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: taxonomyMock,
  useMixcutAssetSummary: summaryMock,
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useMixcutAssets: listMock,
  useMixcutReferencedLibraryIds: referencedMock,
  useAddMixcutAssets: () => ({ mutate: addMutate, isPending: false }),
  useRemoveMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useBulkMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useCopyMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useMoveMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useCopyMixcutFolder: () => ({ mutate: vi.fn(), isPending: false }),
  usePatchMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useMixcutAssetDetail: () => ({ data: undefined, isLoading: false }),
  useMixcutAssetVideo: () => ({ url: null, isLoading: false }),
  useProductMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
  useFolderMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
  // AI 分类相关：本文件不打开弹窗，只补桩，避免缺 hook 直接崩。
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

/* 入库链路只验「失败有没有被说出来」：两个弹窗换成按钮，直接给出确认结果。
   props 顺手记下来，用于断言页面只给混剪入口开启了标签/全选/200 上限。 */
vi.mock('@/entities/library/ui/LibraryPicker', () => ({
  LibraryPicker: (props: {
    open: boolean;
    onConfirm: (assets: LibraryAssetOut[]) => void;
    onClose: () => void;
  }) => {
    Object.assign(pickerProps, props);
    return props.open ? (
      <>
        <button type="button" onClick={() => props.onConfirm([LIB_ASSET])}>
          确认选择
        </button>
        <button type="button" onClick={props.onClose}>
          取消
        </button>
      </>
    ) : null;
  },
}));

/* 两步弹窗：location = 选位置，full = 确认分类。props 按 mode 分开记录，
   两个实例同时挂载时不会互相覆盖。 */
vi.mock('@app/features/mixcut/ui/AddToMixcutModal', () => ({
  AddToMixcutModal: (props: {
    open: boolean;
    mode?: 'location' | 'full';
    initialProductId?: string;
    initialFolderId?: string;
    onClose: () => void;
    onConfirm: (
      categoryId: string,
      tagIds: string[],
      productId: string,
      folderId: string,
    ) => void;
  }) => {
    const location = props.mode === 'location';
    Object.assign(location ? locationProps : fullProps, props);
    if (!props.open) return null;
    return (
      <>
        {location ? (
          <button
            type="button"
            onClick={() =>
              props.onConfirm('', [], props.initialProductId ?? '', props.initialFolderId ?? '')
            }
          >
            下一步：选择素材
          </button>
        ) : (
          <button
            type="button"
            onClick={() =>
              props.onConfirm(
                'cat_front',
                [],
                props.initialProductId ?? '',
                props.initialFolderId ?? '',
              )
            }
          >
            确认入库
          </button>
        )}
        <button type="button" onClick={props.onClose}>
          取消
        </button>
      </>
    );
  },
}));

vi.mock('@app/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@app/features/mixcut/ui/ProductManagerModal', () => ({ ProductManagerModal: () => null }));
vi.mock('@app/features/mixcut/ui/FolderManagerModal', () => ({ FolderManagerModal: () => null }));
vi.mock('@app/features/mixcut/ui/TaxonomyManagerModal', () => ({ TaxonomyManagerModal: () => null }));

const REFERENCE: MixcutAssetOut = {
  id: 'ref_1',
  libraryAssetId: 'lib_1',
  productId: '',
  folderId: '',
  name: '前段素材.png',
  kind: 'image',
  categoryId: '',
  tagIds: [],
  valid: true,
  createdAt: '2026-12-01T00:00:00Z',
};

const FOLDER: MixcutFolderOut = {
  id: 'f_root',
  productId: 'prod_1',
  parentId: '',
  name: '根目录',
  sortOrder: 1,
  assetCount: 1,
};

function setup() {
  listMock.mockReset().mockReturnValue({
    data: { items: [REFERENCE], total: 1, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  });
  productsMock.mockReset().mockReturnValue({
    data: [{ id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 1, folderCount: 1 }],
    isLoading: false,
    error: null,
  });
  foldersMock.mockReset().mockReturnValue({ data: [FOLDER], isLoading: false, error: null });
  taxonomyMock.mockReset().mockReturnValue({
    data: {
      categories: [{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1 }],
      tags: [],
      unclassified: 0,
    },
    isLoading: false,
    error: null,
  });
  summaryMock.mockReset().mockReturnValue({
    data: { allReferences: 1, unassigned: 1, unfiled: 1, invalid: 0 },
  });
  addMutate.mockReset();
  toastMock.mockReset();
  referencedMock.mockReset().mockReturnValue({
    data: { libraryAssetIds: [], total: 0 },
    isPending: false,
    isError: false,
  });
  for (const record of [pickerProps, locationProps, fullProps]) {
    for (const key of Object.keys(record)) delete record[key];
  }
}

function renderPage(initial = '/mixcut/assets?view=all') {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <MixcutAssetsPage />
    </MemoryRouter>,
  );
}

const nextStep = () => fireEvent.click(screen.getByRole('button', { name: '下一步：选择素材' }));
const confirmPicker = () =>
  fireEvent.click(screen.getByRole('button', { name: '确认选择' }));
const confirmAdd = () => fireEvent.click(screen.getByRole('button', { name: '确认入库' }));

describe('镜头库 · 入库失败提示', () => {
  beforeEach(setup);

  it('入库请求失败时把接口原因提示出来，不静默停在弹窗', () => {
    addMutate.mockImplementation(
      (_body: unknown, options: { onError: (error: Error) => void }) =>
        options.onError(new Error('原片已删除')),
    );
    renderPage();

    fireEvent.click(screen.getByRole('button', { name: '从素材库添加' }));
    nextStep();
    confirmPicker();
    confirmAdd();

    expect(addMutate).toHaveBeenCalledTimes(1);
    expect(toastMock).toHaveBeenCalledWith('原片已删除');
    // 失败停在步骤 3：弹窗与已选都还在，用户能改完再试。
    expect(fullProps.open).toBe(true);
  });
});

describe('镜头库 · 素材选择器能力', () => {
  beforeEach(setup);

  it('只给混剪入口开启标签筛选、全选当前页与 200 条上限', () => {
    renderPage();

    fireEvent.click(screen.getByRole('button', { name: '从素材库添加' }));
    nextStep();

    expect(pickerProps.open).toBe(true);
    expect(pickerProps.enableTagFilter).toBe(true);
    expect(pickerProps.enableSelectAll).toBe(true);
    expect(pickerProps.maxSelection).toBe(200);
  });
});
describe('镜头库 · 落点前置与已添加排除', () => {
  beforeEach(setup);

  const openAddFlow = () => {
    fireEvent.click(screen.getByRole('button', { name: '从素材库添加' }));
  };

  it('先选位置再选素材；加入请求带锁定位置与所选类别', () => {
    renderPage();
    openAddFlow();

    // 步骤 1：只开位置弹窗，目标默认取当前视图（view=all → 未归属/未归档）
    expect(locationProps.open).toBe(true);
    expect(locationProps.mode).toBe('location');
    expect(locationProps.initialProductId).toBe('');
    expect(locationProps.initialFolderId).toBe('');
    expect(pickerProps.open).toBeFalsy();

    nextStep();

    // 步骤 2：选择器拿到排除能力，目标锁定
    expect(pickerProps.open).toBe(true);
    expect(pickerProps.excludeLibraryAssetIds).toBeUndefined();
    expect(pickerProps.excludeLoading).toBe(false);

    confirmPicker();

    // 步骤 3：位置只读，初始值就是步骤 1 选的目标
    expect(fullProps.mode).toBe('full');
    expect(fullProps.lockLocation).toBe(true);
    expect(fullProps.initialProductId).toBe('');
    expect(fullProps.initialFolderId).toBe('');
    expect(fullProps.open).toBe(true);

    confirmAdd();

    expect(addMutate).toHaveBeenCalledTimes(1);
    expect(addMutate.mock.calls[0][0]).toMatchObject({
      libraryAssetIds: ['lib_1'],
      categoryId: 'cat_front',
      productId: '',
      folderId: '',
    });
  });

  it('文件夹视图预填当前产品+目录；产品根与未归档预填产品+空目录', () => {
    const folderView = renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');
    openAddFlow();
    expect(locationProps.initialProductId).toBe('prod_1');
    expect(locationProps.initialFolderId).toBe('f_root');
    folderView.unmount();

    renderPage('/mixcut/assets?view=product&product=prod_1');
    openAddFlow();
    expect(locationProps.initialProductId).toBe('prod_1');
    expect(locationProps.initialFolderId).toBe('');
  });

  it('目标位置已添加 ≤200：选择器收到服务端排除集合与隐藏提示', () => {
    referencedMock.mockReturnValue({
      data: { libraryAssetIds: ['lib_1', 'lib_2'], total: 2 },
      isPending: false,
      isError: false,
    });
    renderPage();
    openAddFlow();
    nextStep();

    expect(pickerProps.excludeLibraryAssetIds).toEqual(['lib_1', 'lib_2']);
    expect(pickerProps.filterNote).toBe('已隐藏 2 条已在该位置的素材');
    expect(pickerProps.unavailableReason).toBeUndefined();
  });

  it('目标位置已添加 >200：不发 exclude，改为标记禁用并提示降级', () => {
    const ids = Array.from({ length: 201 }, (_, index) => `lib_${index}`);
    referencedMock.mockReturnValue({
      data: { libraryAssetIds: ids, total: ids.length },
      isPending: false,
      isError: false,
    });
    renderPage();
    openAddFlow();
    nextStep();

    expect(pickerProps.excludeLibraryAssetIds).toBeUndefined();
    expect(pickerProps.filterNote).toContain('超过 200 条预过滤上限');
    const reason = pickerProps.unavailableReason as
      | ((asset: LibraryAssetOut) => string | null)
      | undefined;
    expect(reason?.({ ...LIB_ASSET, id: 'lib_0' })).toBe('已在该位置');
    expect(reason?.({ ...LIB_ASSET, id: 'not-added' })).toBeNull();
  });

  it('读取中：排除集合未到时不发选择请求；读取失败：不排除、提示会在加入时跳过', () => {
    referencedMock.mockReturnValue({
      data: undefined,
      isPending: true,
      isError: false,
    });
    const view = renderPage();
    openAddFlow();
    nextStep();
    expect(pickerProps.excludeLoading).toBe(true);
    expect(pickerProps.excludeLibraryAssetIds).toBeUndefined();
    expect(pickerProps.filterNote).toBe('正在读取该位置已有素材…');
    view.unmount();

    setup();
    referencedMock.mockReturnValue({
      data: undefined,
      isPending: false,
      isError: true,
    });
    renderPage();
    openAddFlow();
    nextStep();
    expect(pickerProps.excludeLoading).toBe(false);
    expect(pickerProps.excludeLibraryAssetIds).toBeUndefined();
    expect(pickerProps.unavailableReason).toBeUndefined();
    expect(pickerProps.filterNote).toContain('重复将在加入时跳过');
  });

  it('全部被隐藏：给「该位置已全部加入」的专用空态', () => {
    referencedMock.mockReturnValue({
      data: { libraryAssetIds: ['lib_1'], total: 1 },
      isPending: false,
      isError: false,
    });
    renderPage();
    openAddFlow();
    nextStep();

    expect(pickerProps.emptyDescription).toContain('该位置可用的视频都已加入镜头库');
  });

  it('取消选择器会清空目标：重开回到位置步骤，且不再请求旧位置', () => {
    renderPage();
    openAddFlow();
    nextStep();
    expect(referencedMock.mock.calls.at(-1)?.[0]).toEqual({
      productId: '',
      folderId: '',
    });

    fireEvent.click(screen.getByRole('button', { name: '取消' }));

    expect(pickerProps.open).toBe(false);
    expect(referencedMock.mock.calls.at(-1)?.[0]).toBeNull();

    openAddFlow();
    expect(locationProps.open).toBe(true);
    expect(pickerProps.open).toBe(false);
  });

  it('位置步骤/确认分类取消都清空状态，重开从位置开始', () => {
    renderPage();
    openAddFlow();
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(locationProps.open).toBe(false);
    expect(pickerProps.open).toBe(false);

    openAddFlow();
    nextStep();
    confirmPicker();
    expect(fullProps.open).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(fullProps.open).toBe(false);
    expect(referencedMock.mock.calls.at(-1)?.[0]).toBeNull();

    openAddFlow();
    expect(locationProps.open).toBe(true);
    expect(fullProps.open).toBe(false);
  });

  it('加入成功：toast、清空弹窗与目标（referenced 查询回到禁用）', () => {
    addMutate.mockImplementation(
      (
        _body: unknown,
        options: { onSuccess: (result: { added: number; skipped: number }) => void },
      ) => options.onSuccess({ added: 1, skipped: 0 }),
    );
    renderPage();
    openAddFlow();
    nextStep();
    confirmPicker();
    confirmAdd();

    expect(toastMock).toHaveBeenCalledWith('已加入 1 条');
    expect(fullProps.open).toBe(false);
    expect(pickerProps.open).toBe(false);
    expect(referencedMock.mock.calls.at(-1)?.[0]).toBeNull();
  });
});
