import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutProductOut } from '@/shared/api/schema';
import MixcutAssetsPage from './AssetsPage';

const { listMock, productsMock, foldersMock, coverStateMock } = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  coverStateMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => ({
    data: {
      categories: [{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1 }],
      tags: [],
      unclassified: 0,
    },
  }),
  useMixcutAssetSummary: () => ({
    data: { allReferences: 1, unassigned: 0, unfiled: 0, unclassified: 0, invalid: 0 },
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
vi.mock('@/shared/lib/useProtectedCoverUrl', () => ({
  useProtectedCoverState: (src?: string | null) => coverStateMock(src),
  useProtectedCoverUrl: (src?: string | null) =>
    (coverStateMock(src) as { url?: string } | undefined)?.url,
}));

/* 弹窗型组件各自有自己的查询与行为，这里只验素材卡封面态，替掉省一层。 */
vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@app/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
vi.mock('@app/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@app/features/mixcut/ui/TaxonomyManagerModal', () => ({
  TaxonomyManagerModal: () => null,
}));

const PRODUCT: MixcutProductOut = {
  id: 'prod_1',
  name: '春装',
  sortOrder: 1,
  assetCount: 1,
  folderCount: 0,
};

function makeAsset(overrides: Partial<MixcutAssetOut> = {}): MixcutAssetOut {
  return {
    id: 'ref_1',
    libraryAssetId: 'lib_1',
    productId: 'prod_1',
    folderId: '',
    name: '前段素材.mp4',
    kind: 'video',
    categoryId: 'cat_front',
    tagIds: [],
    valid: true,
    coverUrl: '/api/v1/library/assets/lib_1/thumbnail',
    createdAt: '2026-12-01T00:00:00Z',
    ...overrides,
  };
}

function renderPage(items: MixcutAssetOut[]) {
  listMock.mockReturnValue({
    data: { items, total: items.length, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  });
  return render(
    <MemoryRouter initialEntries={['/mixcut/assets?view=product&product=prod_1']}>
      <MixcutAssetsPage />
    </MemoryRouter>,
  );
}

describe('镜头库 · 素材卡封面无权预览', () => {
  beforeEach(() => {
    listMock.mockReset();
    productsMock.mockReset().mockReturnValue({ data: [PRODUCT], isLoading: false, error: null });
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
    coverStateMock.mockReset();
  });

  it('可读素材卡取封面失败时显示「无权预览」', () => {
    coverStateMock.mockReturnValue({ url: undefined, status: 'failed' });

    renderPage([makeAsset()]);

    expect(screen.getByText('前段素材.mp4')).toBeInTheDocument();
    const badge = screen.getByText('无权预览');
    expect(badge).toHaveAttribute('title', '原片可能未共享给你，或封面已不可用');
    expect(coverStateMock).toHaveBeenCalledWith('/api/v1/library/assets/lib_1/thumbnail');
  });

  it('封面已就绪时不显示「无权预览」', () => {
    coverStateMock.mockReturnValue({ url: 'blob:cover', status: 'ready' });

    renderPage([makeAsset()]);

    expect(screen.getByText('前段素材.mp4')).toBeInTheDocument();
    expect(screen.queryByText('无权预览')).not.toBeInTheDocument();
  });

  it('失效素材只显示「素材已失效」，不叠加「无权预览」', () => {
    coverStateMock.mockReturnValue({ url: undefined, status: 'failed' });

    renderPage([makeAsset({ valid: false })]);

    expect(screen.getByText('素材已失效')).toBeInTheDocument();
    expect(screen.queryByText('无权预览')).not.toBeInTheDocument();
  });

  it('没有封面（empty）时不显示「无权预览」', () => {
    coverStateMock.mockReturnValue({ url: undefined, status: 'empty' });

    renderPage([makeAsset({ coverUrl: undefined })]);

    expect(screen.getByText('前段素材.mp4')).toBeInTheDocument();
    expect(screen.queryByText('无权预览')).not.toBeInTheDocument();
  });
});
