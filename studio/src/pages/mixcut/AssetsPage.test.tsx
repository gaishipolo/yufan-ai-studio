import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutAssetOut, MixcutProductOut } from '@/shared/api/schema';
import MixcutAssetsPage from './AssetsPage';

const { listMock, productsMock, foldersMock } = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => ({
    data: {
      categories: [
        { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1 },
        { id: 'cat_mid', name: '中段', sortOrder: 2, assetCount: 0 },
        { id: 'cat_back', name: '后段', sortOrder: 3, assetCount: 0 },
      ],
      tags: [],
    },
  }),
  useMixcutProducts: productsMock,
  useMixcutFolders: foldersMock,
  useMixcutAssets: listMock,
  useAddMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
  useRemoveMixcutAsset: () => ({ mutate: vi.fn(), isPending: false }),
  useBulkMixcutAssets: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@/shared/lib/toast', () => ({ toast: vi.fn() }));

/* 弹窗型组件各自有自己的查询与行为，这里只验「浏览结构」，替掉省一层。 */
vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
vi.mock('@/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@/features/mixcut/ui/TaxonomyManagerModal', () => ({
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

describe('剪辑素材库 · 产品卡片墙', () => {
  beforeEach(() => {
    listMock.mockReset().mockReturnValue(queryOf([]));
    productsMock.mockReset().mockReturnValue(productsOf([]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
  });

  it('没有产品时说清这是产品墙的空状态，并把建产品标成后续支持', () => {
    renderPage();

    expect(screen.getByText('还没有产品')).toBeInTheDocument();
    expect(screen.getByText(/产品和文件夹的创建与管理在后续版本开放/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '新建产品' })).toBeDisabled();
    // 产品墙不该顺手打一次引用列表：列表查询被显式关掉
    expect(lastListCall().options).toEqual({ enabled: false });
    // 目录树同理：没进产品就不拉全量文件夹
    expect(foldersMock.mock.calls.at(-1)?.[1]).toEqual({ enabled: false });
  });

  it('产品卡片显示引用数与目录数，点进去按产品筛引用', async () => {
    productsMock.mockReturnValue(
      productsOf([
        { id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 3, folderCount: 2 },
      ]),
    );
    const user = userEvent.setup();
    renderPage();

    const card = screen.getByRole('button', { name: /春装/ });
    expect(within(card).getByText('3 条引用 · 2 个目录')).toBeInTheDocument();

    await user.click(card);

    expect(lastListCall().params).toMatchObject({
      productId: 'prod_1',
      pageSize: 24,
    });
  });
});

describe('剪辑素材库 · 未归属 / 未归档视图', () => {
  beforeEach(() => {
    listMock.mockReset();
    productsMock.mockReset().mockReturnValue(productsOf([]));
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false, error: null });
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