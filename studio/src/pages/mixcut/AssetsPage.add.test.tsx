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
  addMutate,
  toastMock,
  LIB_ASSET,
} = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  taxonomyMock: vi.fn(),
  summaryMock: vi.fn(),
  addMutate: vi.fn(),
  toastMock: vi.fn(),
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

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: taxonomyMock,
  useMixcutAssetSummary: summaryMock,
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useMixcutAssets: listMock,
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

/* 入库链路只验「失败有没有被说出来」：两个弹窗换成按钮，直接给出确认结果。 */
vi.mock('@/entities/library/ui/LibraryPicker', () => ({
  LibraryPicker: ({
    open,
    onConfirm,
  }: {
    open: boolean;
    onConfirm: (assets: LibraryAssetOut[]) => void;
  }) =>
    open ? (
      <button type="button" onClick={() => onConfirm([LIB_ASSET])}>
        确认选择
      </button>
    ) : null,
}));

vi.mock('@/features/mixcut/ui/AddToMixcutModal', () => ({
  AddToMixcutModal: ({
    open,
    onConfirm,
  }: {
    open: boolean;
    onConfirm: (
      categoryId: string,
      tagIds: string[],
      productId: string,
      folderId: string,
    ) => void;
  }) =>
    open ? (
      <button type="button" onClick={() => onConfirm('', [], '', '')}>
        确认入库
      </button>
    ) : null,
}));

vi.mock('@/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@/features/mixcut/ui/ProductManagerModal', () => ({ ProductManagerModal: () => null }));
vi.mock('@/features/mixcut/ui/FolderManagerModal', () => ({ FolderManagerModal: () => null }));
vi.mock('@/features/mixcut/ui/TaxonomyManagerModal', () => ({ TaxonomyManagerModal: () => null }));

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
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/mixcut/assets?view=all']}>
      <MixcutAssetsPage />
    </MemoryRouter>,
  );
}

describe('剪辑素材库 · 入库失败提示', () => {
  beforeEach(setup);

  it('入库请求失败时把接口原因提示出来，不静默停在弹窗', () => {
    addMutate.mockImplementation(
      (_body: unknown, options: { onError: (error: Error) => void }) =>
        options.onError(new Error('原片已删除')),
    );
    renderPage();

    fireEvent.click(screen.getByRole('button', { name: '从素材库添加' }));
    fireEvent.click(screen.getByRole('button', { name: '确认选择' }));
    fireEvent.click(screen.getByRole('button', { name: '确认入库' }));

    expect(addMutate).toHaveBeenCalledTimes(1);
    expect(toastMock).toHaveBeenCalledWith('原片已删除');
  });
});