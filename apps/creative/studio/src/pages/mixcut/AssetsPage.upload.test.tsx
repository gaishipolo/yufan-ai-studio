/**
 * 混剪「镜头库」· 本地上传入口（页面级，真实组件链路）。
 *
 * 这里**不 mock** `LibraryPicker` / `LibraryUploadModal`：两个组件用 spy 包装层记录
 * 收到的 props，但渲染的仍是真实组件。这样「上传成功 → 自动进入已选 → 随确认返回」
 * 走的是真实状态流，而不是只验证页面传给 mock 的参数；页面级 mock 接线漏了，
 * 这条链路会红。
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryAssetOut, MixcutAssetOut, MixcutFolderOut } from '@/shared/api/schema';
import type { LibraryPickerProps } from '@/entities/library/ui/LibraryPicker';
import type * as LibraryPickerModule from '@/entities/library/ui/LibraryPicker';
import type { LibraryUploadModalProps } from '@/features/library/LibraryUploadModal';
import type * as LibraryUploadModalModule from '@/features/library/LibraryUploadModal';
import MixcutAssetsPage from './AssetsPage';

const h = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  taxonomyMock: vi.fn(),
  summaryMock: vi.fn(),
  addMutate: vi.fn(),
  uploadMock: vi.fn(),
  patchMock: vi.fn(),
  shareMock: vi.fn(),
  toastMock: vi.fn(),
  canMock: vi.fn(),
  pickerSpy: vi.fn(),
  uploadModalSpy: vi.fn(),
  selection: { items: [] as unknown[], total: 0 },
  UPLOADED: {
    id: 'up_1',
    name: '新上传.mp4',
    kind: 'video',
    origin: 'upload',
    ownerId: 'user_1',
    visibility: 'personal',
    state: 'active',
    createdAt: '2026-12-08T00:00:00Z',
  } as LibraryAssetOut,
  UPLOADED_2: {
    id: 'up_2',
    name: '第二次上传.mp4',
    kind: 'video',
    origin: 'upload',
    ownerId: 'user_1',
    visibility: 'personal',
    state: 'active',
    createdAt: '2026-12-08T00:01:00Z',
  } as LibraryAssetOut,
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: h.taxonomyMock,
  useMixcutAssetSummary: h.summaryMock,
  useMixcutProducts: h.productsMock,
  useMixcutFolders: h.foldersMock,
  useMixcutAssets: h.listMock,
  useMixcutReferencedLibraryIds: () => ({
    data: { libraryAssetIds: [], total: 0 },
    isPending: false,
    isError: false,
  }),
  useAddMixcutAssets: () => ({ mutate: h.addMutate, isPending: false }),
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

/* 选择器与上传弹窗的**数据来源**换掉即可；组件本身保持真实。 */
vi.mock('@/entities/library/api/library.queries', () => ({
  useLibrarySelection: () => ({
    data: { items: h.selection.items, total: h.selection.total },
    isPending: false,
  }),
  /* 真实 LibraryPicker 会按 enableTagFilter 读标签词表；本文件只验上传链路，
     词表给空即可（不会渲染标签下拉）。 */
  useLibraryTags: () => ({ data: [], isPending: false, isError: false }),
  useUploadAsset: () => ({ mutateAsync: h.uploadMock, isPending: false }),
  usePatchAsset: () => ({ mutateAsync: h.patchMock, isPending: false }),
  useCreateShareRequest: () => ({ mutateAsync: h.shareMock, isPending: false }),
}));

vi.mock('@/shared/access/use-access', () => ({
  useCan: (code: string) => h.canMock(code),
}));
vi.mock('@/shared/lib/toast', () => ({ toast: h.toastMock }));

/* spy 包装层：渲染真实组件，只额外记录 props。 */
vi.mock('@/entities/library/ui/LibraryPicker', async (importOriginal) => {
  const actual = await importOriginal<typeof LibraryPickerModule>();
  return {
    LibraryPicker: (props: LibraryPickerProps) => {
      h.pickerSpy(props);
      return <actual.LibraryPicker {...props} />;
    },
  };
});

vi.mock('@/features/library/LibraryUploadModal', async (importOriginal) => {
  const actual = await importOriginal<typeof LibraryUploadModalModule>();
  return {
    LibraryUploadModal: (props: LibraryUploadModalProps) => {
      h.uploadModalSpy(props);
      return <actual.LibraryUploadModal {...props} />;
    },
  };
});

/* 入库表单本身有独立测试；这里只保留「位置 → 确认 → 调用 add」这几步。
   落点前置后第一屏是 location 模式，必须先点「下一步」才会出现选择器。 */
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
    if (!props.open) return null;
    return props.mode === 'location' ? (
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
            '',
            [],
            props.initialProductId ?? '',
            props.initialFolderId ?? '',
          )
        }
      >
        确认入库
      </button>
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
  h.listMock.mockReset().mockReturnValue({
    data: { items: [REFERENCE], total: 1, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  });
  h.productsMock.mockReset().mockReturnValue({
    data: [{ id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 1, folderCount: 1 }],
    isLoading: false,
    error: null,
  });
  h.foldersMock.mockReset().mockReturnValue({ data: [FOLDER], isLoading: false, error: null });
  h.taxonomyMock.mockReset().mockReturnValue({
    data: {
      categories: [{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1 }],
      tags: [],
      unclassified: 0,
    },
    isLoading: false,
    error: null,
  });
  h.summaryMock.mockReset().mockReturnValue({
    data: { allReferences: 1, unassigned: 1, unfiled: 1, invalid: 0 },
  });
  h.addMutate.mockReset();
  h.uploadMock.mockReset().mockResolvedValue(h.UPLOADED);
  h.patchMock.mockReset().mockResolvedValue({ id: 'up_1' });
  h.shareMock.mockReset();
  h.toastMock.mockReset();
  h.canMock.mockReset().mockImplementation(() => true);
  h.pickerSpy.mockReset();
  h.uploadModalSpy.mockReset();
  h.selection.items = [];
  h.selection.total = 0;
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{`${location.pathname}${location.search}`}</div>;
}

function renderPage(initial = '/mixcut/assets?view=all') {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <MixcutAssetsPage />
      <LocationProbe />
    </MemoryRouter>,
  );
}

const lastPickerProps = () =>
  h.pickerSpy.mock.calls[h.pickerSpy.mock.calls.length - 1]?.[0] as
    | LibraryPickerProps
    | undefined;
const lastUploadProps = () =>
  h.uploadModalSpy.mock.calls[h.uploadModalSpy.mock.calls.length - 1]?.[0] as
    | LibraryUploadModalProps
    | undefined;

function openPicker() {
  fireEvent.click(screen.getByRole('button', { name: '从素材库添加' }));
  // 落点前置：第一屏是位置步骤，选完（默认值）才打开素材选择器。
  fireEvent.click(screen.getByRole('button', { name: '下一步：选择素材' }));
}

function openUpload() {
  fireEvent.click(screen.getByRole('button', { name: '本地上传' }));
}

function pickFile(name: string) {
  fireEvent.change(screen.getByLabelText('选择上传文件'), {
    target: { files: [new File(['x'], name, { type: 'video/mp4' })] },
  });
}

function startUpload() {
  fireEvent.click(screen.getByRole('button', { name: '开始上传' }));
}

function confirmSelection() {
  fireEvent.click(screen.getByRole('button', { name: '确认选择' }));
}

function confirmAdd() {
  fireEvent.click(screen.getByRole('button', { name: '确认入库' }));
}

describe('镜头库 · 本地上传入口与权限', () => {
  beforeEach(setup);

  it('上传按钮只出现在混剪页的选择器里，缺 library:create 时禁用并说明原因', () => {
    h.canMock.mockImplementation((code: string) => code !== 'library:create');
    renderPage();

    openPicker();

    const upload = screen.getByRole('button', { name: /本地上传/ });
    expect(upload).toBeDisabled();
    expect(upload).toHaveAttribute('title', '需要资产库上传权限');

    fireEvent.click(upload);
    expect(screen.queryByLabelText('选择上传文件')).not.toBeInTheDocument();
  });

  it('有 library:create 时按钮可用，点上打开上传弹窗', () => {
    renderPage();
    openPicker();
    openUpload();

    expect(screen.getByLabelText('选择上传文件')).toBeInTheDocument();
  });

  it('mixcut:asset:manage 仍是打开面板的前提', () => {
    h.canMock.mockImplementation((code: string) => code !== 'mixcut:asset:manage');
    renderPage();

    expect(screen.queryByRole('button', { name: '从素材库添加' })).not.toBeInTheDocument();
  });
});

describe('镜头库 · 上传弹窗的混剪配置', () => {
  beforeEach(setup);

  it('只收 mp4、无标签区、无共享区，文案不再提图片/音频/文本', () => {
    renderPage();
    openPicker();
    openUpload();

    const props = lastUploadProps();
    expect(props?.allowedKinds).toEqual(['video']);
    expect(props?.unsupportedMessage).toBe('此入口只支持 .mp4 视频');
    expect(props?.enableTags).toBe(false);
    expect(props?.canShare).toBe(false);
    expect(props?.canShareDirect).toBe(false);
    expect(props?.tags).toEqual([]);
    expect(props?.groups).toEqual([]);

    expect(screen.getByLabelText('选择上传文件')).toHaveAttribute('accept', '.mp4');
    expect(screen.queryByText('给这批文件统一打标签（可选）')).not.toBeInTheDocument();
    expect(screen.queryByText('上传后共享')).not.toBeInTheDocument();

    // 文案只描述真的要收的东西
    expect(screen.getByText('拖到这里，或选择视频')).toBeInTheDocument();
    expect(screen.getByText('单个视频 ≤ 300 MB')).toBeInTheDocument();
    expect(screen.queryByText(/图片/)).not.toBeInTheDocument();
    expect(screen.queryByText(/音频/)).not.toBeInTheDocument();
  });

  it('非 mp4 就地失败、不发上传请求', () => {
    renderPage();
    openPicker();
    openUpload();

    fireEvent.change(screen.getByLabelText('选择上传文件'), {
      target: { files: [new File(['x'], '产品图.png', { type: 'image/png' })] },
    });

    expect(screen.getByText('此入口只支持 .mp4 视频')).toBeInTheDocument();
    expect(screen.getByText('0 个待上传')).toBeInTheDocument();
    expect(h.uploadMock).not.toHaveBeenCalled();
  });
});

describe('镜头库 · 上传成功自动进入已选', () => {
  beforeEach(setup);

  it('上传成功 → 注入已选 → 确认后以该资产调用入库（真实组件链路）', async () => {
    renderPage();
    openPicker();
    openUpload();

    pickFile('新上传.mp4');
    startUpload();

    await waitFor(() => expect(h.uploadMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByText('已选 1')).toBeInTheDocument());

    expect(lastPickerProps()?.selectionAdditions).toMatchObject({
      revision: 1,
      assets: [h.UPLOADED],
    });
    // 只上传、不改资产库标签：库标签 PATCH 一次都不该发
    expect(h.patchMock).not.toHaveBeenCalled();

    confirmSelection();
    confirmAdd();

    expect(h.addMutate).toHaveBeenCalledTimes(1);
    expect(h.addMutate.mock.calls[0][0]).toMatchObject({
      libraryAssetIds: [h.UPLOADED.id],
    });
  });

  it('关闭重开选择器不残留旧注入；重开后再上传仍会注入（revision 从 1 重新计数）', async () => {
    h.uploadMock.mockResolvedValueOnce(h.UPLOADED).mockResolvedValueOnce(h.UPLOADED_2);
    renderPage();
    openPicker();
    openUpload();

    pickFile('第一段.mp4');
    startUpload();
    await waitFor(() => expect(screen.getByText('已选 1')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByText('已选 1')).not.toBeInTheDocument();

    openPicker();
    expect(screen.getByText('已选 0')).toBeInTheDocument();

    openUpload();
    pickFile('第二段.mp4');
    startUpload();
    await waitFor(() => expect(screen.getByText('已选 1')).toBeInTheDocument());

    expect(lastPickerProps()?.selectionAdditions).toMatchObject({
      revision: 1,
      assets: [h.UPLOADED_2],
    });

    confirmSelection();
    confirmAdd();
    expect(h.addMutate.mock.calls[0][0]).toMatchObject({
      libraryAssetIds: [h.UPLOADED_2.id],
    });
  });

  it('上传失败时不产生已选、不调用入库', async () => {
    h.uploadMock.mockRejectedValue(new Error('网络中断'));
    renderPage();
    openPicker();
    openUpload();

    pickFile('失败.mp4');
    startUpload();

    await waitFor(() => expect(screen.getByText('网络中断')).toBeInTheDocument());
    expect(screen.queryByText('已选 1')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认选择' })).toBeDisabled();
    expect(h.addMutate).not.toHaveBeenCalled();
  });
});

describe('镜头库 · 入库成功后只提示，不动页面', () => {
  beforeEach(setup);

  it('URL、视图、筛选、页码都不变，只弹「已加入 N 条」', async () => {
    /* 页码要真的停在第 2 页：总数不够时页面本来就会把越界页码收回第 1 页。 */
    h.listMock.mockReturnValue({
      data: { items: [REFERENCE], total: 50, page: 2, pageSize: 24 },
      isLoading: false,
      isFetching: false,
      error: null,
    });
    h.addMutate.mockImplementation(
      (_body: unknown, options: { onSuccess: (result: { added: number; skipped: number }) => void }) =>
        options.onSuccess({ added: 1, skipped: 0 }),
    );
    const initial = '/mixcut/assets?view=all&page=2&q=old&tags=t1&category=c1';
    renderPage(initial);

    // 入库前的列表请求参数
    const beforeArgs = h.listMock.mock.calls.map((call) => JSON.stringify(call[0]));

    openPicker();
    openUpload();
    pickFile('新上传.mp4');
    startUpload();
    await waitFor(() => expect(screen.getByText('已选 1')).toBeInTheDocument());

    confirmSelection();
    confirmAdd();

    expect(h.addMutate).toHaveBeenCalledTimes(1);
    expect(h.toastMock).toHaveBeenCalledWith('已加入 1 条');

    // 页面不动：URL（含筛选/页码）、列表查询参数都保持原样
    expect(screen.getByTestId('location')).toHaveTextContent(initial);
    const afterArgs = h.listMock.mock.calls.map((call) => JSON.stringify(call[0]));
    // 入库前后所有列表请求必须是同一组参数（含 page=2、q、tags、category）
    expect(new Set([...beforeArgs, ...afterArgs]).size).toBe(1);
    expect(beforeArgs[0]).toContain('"page":2');
    expect(screen.getByDisplayValue('old')).toBeInTheDocument();
  });
});