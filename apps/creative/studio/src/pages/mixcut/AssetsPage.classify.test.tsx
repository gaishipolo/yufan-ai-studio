import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutAssetOut,
  MixcutClassifyTaskOut,
  MixcutClassifyTaskSummaryOut,
  MixcutProductOut,
} from '@/shared/api/schema';
import MixcutAssetsPage from './AssetsPage';

const {
  listMock,
  productsMock,
  foldersMock,
  createTaskMock,
  cancelTaskMock,
  taskMock,
  historyMock,
  canMock,
  toastMock,
  classificationModelMock,
  classificationSettingsMock,
  mutationsStub,
} = vi.hoisted(() => ({
  listMock: vi.fn(),
  productsMock: vi.fn(),
  foldersMock: vi.fn(),
  createTaskMock: vi.fn(),
  cancelTaskMock: vi.fn(),
  taskMock: vi.fn(),
  historyMock: vi.fn(),
  canMock: vi.fn(),
  toastMock: vi.fn(),
  classificationModelMock: vi.fn(),
  classificationSettingsMock: vi.fn(),
  mutationsStub: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useMixcutTaxonomy: () => ({
      data: {
        categories: [{ id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 1 }],
        tags: [],
        unclassified: 2,
      },
    }),
    useMixcutAssetSummary: () => ({
      data: { allReferences: 3, unassigned: 0, unfiled: 0, unclassified: 2, invalid: 0 },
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
    useProductMutations: mutationsStub,
    useFolderMutations: mutationsStub,
    useCreateMixcutClassifyTask: () => ({ mutate: createTaskMock, isPending: false }),
    useCancelMixcutClassifyTask: () => ({ mutate: cancelTaskMock, isPending: false }),
    useApplyMixcutClassifyTask: () => ({ mutate: vi.fn(), isPending: false }),
    useRetryMixcutClassifySuggestion: () => ({ mutate: vi.fn(), isPending: false }),
    useMixcutClassifyTask: taskMock,
    useMixcutClassifyHistory: historyMock,
  };
});

vi.mock('@app/entities/mixcut/api/classification.api', () => ({
  mixcutClassificationApi: {
    // 发起确认只读模型 id（classify 权限），完整配置归 LLM 配置页。
    classificationModel: classificationModelMock,
    classificationSettings: classificationSettingsMock,
  },
}));

vi.mock('@/shared/access/use-access', () => ({ useCan: canMock }));
vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

vi.mock('@/entities/library/ui/LibraryPicker', () => ({ LibraryPicker: () => null }));
vi.mock('@app/features/mixcut/ui/AddToMixcutModal', () => ({ AddToMixcutModal: () => null }));
vi.mock('@app/features/mixcut/ui/AssetDetailModal', () => ({ AssetDetailModal: () => null }));
vi.mock('@app/features/mixcut/ui/TaxonomyManagerModal', () => ({
  TaxonomyManagerModal: () => null,
}));
vi.mock('@app/features/mixcut/ui/ProductManagerModal', () => ({
  ProductManagerModal: () => null,
}));
vi.mock('@app/features/mixcut/ui/FolderManagerModal', () => ({
  FolderManagerModal: () => null,
}));

const PRODUCT: MixcutProductOut = { id: 'prod_1', name: '春装', sortOrder: 1, assetCount: 2 };

function asset(patch: Partial<MixcutAssetOut> & Pick<MixcutAssetOut, 'id'>): MixcutAssetOut {
  return {
    libraryAssetId: `lib_${patch.id}`,
    name: `${patch.id}.mp4`,
    kind: 'video',
    categoryId: null,
    tagIds: [],
    valid: true,
    durationSec: 12,
    createdAt: '2026-12-01T00:00:00Z',
    ...patch,
  };
}

const UNCLASSIFIED_A = asset({ id: 'ref_a', name: '待整理A.mp4' });
const UNCLASSIFIED_B = asset({ id: 'ref_b', name: '待整理B.mp4' });
const CLASSIFIED = asset({ id: 'ref_c', name: '已分类.mp4', categoryId: 'cat_front' });
const LONG_VIDEO = asset({ id: 'ref_long', name: '超长.mp4', durationSec: 45 });

const TASK: MixcutClassifyTaskOut = {
  id: 'task_1',
  status: 'running',
  createdBy: 'user_1',
  model: 'video-model-x',
  promptVersion: 'v1',
  settings: {
    model: 'video-model-x',
    temperature: 0.2,
    maxTokens: 1024,
    timeoutSec: 120,
    budgetSec: 180,
  },
  totalCount: 3,
  createdAt: '2026-12-04T00:00:00Z',
  suggestions: [
    {
      id: 'sug_1',
      assetId: 'ref_a',
      position: 0,
      status: 'succeeded',
      categoryId: 'cat_front',
      tagIds: [],
      confidence: 0.9,
      reason: '前段口播',
      totalTokens: 120,
      elapsedMs: 1500,
    },
    { id: 'sug_2', assetId: 'ref_b', position: 1, status: 'running' },
    { id: 'sug_3', assetId: 'ref_c', position: 2, status: 'pending' },
  ],
};

function queryOf(items: MixcutAssetOut[]) {
  return {
    data: { items, total: items.length, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  };
}

function summary(
  patch: Partial<MixcutClassifyTaskSummaryOut> &
    Pick<MixcutClassifyTaskSummaryOut, 'id' | 'status'>,
): MixcutClassifyTaskSummaryOut {
  return {
    createdBy: 'user_1',
    createdByName: '管理员',
    model: 'video-model-x',
    promptVersion: 'v1',
    totalCount: 3,
    succeededCount: 1,
    failedCount: 0,
    skippedCount: 0,
    error: '',
    createdAt: '2026-12-04T00:00:00Z',
    ...patch,
  };
}

function historyOf(items: MixcutClassifyTaskSummaryOut[]) {
  return {
    data: { items, total: items.length, page: 1, pageSize: 10 },
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/mixcut/assets?view=all']}>
        <MixcutAssetsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('镜头库 · AI 分类入口', () => {
  beforeEach(() => {
    listMock.mockReset();
    productsMock.mockReset().mockReturnValue({ data: [PRODUCT], isLoading: false });
    foldersMock.mockReset().mockReturnValue({ data: [], isLoading: false });
    createTaskMock.mockReset();
    cancelTaskMock.mockReset();
    taskMock.mockReset().mockReturnValue({
      data: undefined,
      isError: false,
      error: null,
      isPending: false,
    });
    historyMock.mockReset().mockReturnValue(historyOf([]));
    canMock.mockReset().mockReturnValue(true);
    toastMock.mockReset();
    classificationModelMock.mockReset().mockResolvedValue({ model: 'video-model-x' });
    classificationSettingsMock.mockReset();
  });

  it('混合选择时入口禁用并说明只能选全部未分类的素材', async () => {
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A, CLASSIFIED]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));
    await user.click(screen.getByRole('checkbox', { name: '选择 已分类.mp4' }));

    const button = screen.getByRole('button', { name: /AI 分类/ });
    expect(button).toBeDisabled();
    expect(screen.getByText('只能对全部未分类的素材发起 AI 分类')).toBeInTheDocument();
  });

  it('没有分类权限时入口可见但禁用，并点名需要的权限', async () => {
    canMock.mockImplementation((permission: string) => permission !== 'mixcut:asset:classify');
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));

    const button = screen.getByRole('button', { name: /AI 分类/ });
    expect(button).toBeDisabled();
    expect(
      screen.getByText('需要「发起、取消 AI 分类任务并应用分类建议」权限'),
    ).toBeInTheDocument();
  });

  it('原片超过 30 秒时前端提前挡住', async () => {
    listMock.mockReturnValue(queryOf([LONG_VIDEO]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 超长.mp4' }));

    expect(screen.getByRole('button', { name: /AI 分类/ })).toBeDisabled();
    expect(screen.getByText('原片超过 30 秒，无法分类')).toBeInTheDocument();
  });

  it('发起前确认条数、模型与调用次数，确认后按素材 id 建任务', async () => {
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A, UNCLASSIFIED_B]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));
    await user.click(screen.getByRole('checkbox', { name: '选择 待整理B.mp4' }));
    await user.click(screen.getByRole('button', { name: /AI 分类/ }));

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('用 AI 分类所选素材？')).toBeInTheDocument();
    expect(within(dialog).getByText('2 条')).toBeInTheDocument();
    expect(within(dialog).getByText('2 次（每条 1 次）')).toBeInTheDocument();
    // 模型来自 LLM 配置页保存的生产配置
    expect(await within(dialog).findByText('video-model-x')).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: '开始分类' }));

    expect(createTaskMock).toHaveBeenCalledWith(
      { assetIds: ['ref_a', 'ref_b'] },
      expect.anything(),
    );
  });

  it('一次可选 50 条：确认框显示 50 次调用，确认后只发一次 create', async () => {
    const items = Array.from({ length: 50 }, (_, index) =>
      asset({ id: `ref_many_${index}`, name: `批量${index + 1}.mp4` }),
    );
    listMock.mockReturnValue(queryOf(items));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: '全选本页' }));
    expect(screen.getByText(/已选 50 条/)).toBeInTheDocument();
    const button = screen.getByRole('button', { name: /AI 分类/ });
    expect(button).toBeEnabled();
    await user.click(button);

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('50 条')).toBeInTheDocument();
    expect(within(dialog).getByText('50 次（每条 1 次）')).toBeInTheDocument();
    expect(
      within(dialog).getByText(/后台按每批 10 条自动分批执行/),
    ).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: '开始分类' }));

    expect(createTaskMock).toHaveBeenCalledTimes(1);
    const [variables] = createTaskMock.mock.calls[0] as [{ assetIds: string[] }];
    expect(variables.assetIds).toHaveLength(50);
    expect(variables.assetIds).toEqual(items.map((item) => item.id));
  });

  it('51 条被前端提前挡住并说明上限', async () => {
    const items = Array.from({ length: 51 }, (_, index) =>
      asset({ id: `ref_over_${index}`, name: `超量${index + 1}.mp4` }),
    );
    listMock.mockReturnValue(queryOf(items));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: '全选本页' }));

    expect(screen.getByText(/已选 51 条/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /AI 分类/ })).toBeDisabled();
    expect(screen.getByText('单次最多 50 条，请减少选择')).toBeInTheDocument();
  });

  it('只有分类权限也能看到生产模型：确认弹窗不依赖 llm_config:read', async () => {
    canMock.mockImplementation(
      (permission: string) => permission === 'mixcut:asset:classify',
    );
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));
    await user.click(screen.getByRole('button', { name: /AI 分类/ }));

    const dialog = screen.getByRole('dialog');
    expect(await within(dialog).findByText('video-model-x')).toBeInTheDocument();
    // 只读模型 id；完整配置（提示词/参数）仍归 LLM 配置页，没被顺带请求。
    expect(classificationModelMock).toHaveBeenCalledTimes(1);
    expect(classificationSettingsMock).not.toHaveBeenCalled();
  });

  it('只有分类权限时 Esc 也能撤销选择', async () => {
    canMock.mockImplementation(
      (permission: string) => permission === 'mixcut:asset:classify',
    );
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));
    expect(screen.getByText(/已选 1 条/)).toBeInTheDocument();

    await user.keyboard('{Escape}');
    expect(screen.queryByText(/已选 1 条/)).not.toBeInTheDocument();
  });

  it('只有素材读权限时：历史入口可见、能打开详情，但不能应用', async () => {
    // 读或分类任一即可回看历史（与后端同一口径）；写入仍只认 classify。
    canMock.mockImplementation((permission: string) => permission === 'mixcut:asset:read');
    taskMock.mockReturnValue({
      data: {
        ...TASK,
        status: 'completed',
        // 没有在途建议才进审核视图（否则停在进度）。
        suggestions: [
          { id: 'sug_1', assetId: 'ref_a', position: 0, status: 'succeeded', categoryId: 'cat_front', tagIds: [] },
          { id: 'sug_2', assetId: 'ref_b', position: 1, status: 'failed', error: '模型超时' },
        ],
      },
      isError: false,
      error: null,
      isPending: false,
    });
    historyMock.mockReturnValue(
      historyOf([summary({ id: 'task_1', status: 'completed' })]),
    );
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: /分类任务历史/ }));
    const history = screen.getByRole('dialog');
    expect(within(history).getByText(/共 3 条 · 成功 1/)).toBeInTheDocument();
    await user.click(within(history).getByRole('button', { name: /查看结果/ }));

    // 详情能打开（读权限足够），但应用被禁用并说明缺哪个权限。
    expect(await screen.findByText('没有应用权限')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '应用所选' })).toBeDisabled();
  });

  it('从历史点进任务详情后，返回按钮和右上角关闭都回到历史列表', async () => {
    taskMock.mockReturnValue({ data: TASK, isError: false, error: null, isPending: false });
    historyMock.mockReturnValue(
      historyOf([summary({ id: 'task_1', status: 'running', succeededCount: 1 })]),
    );
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    const user = userEvent.setup();
    renderPage();

    const openDetail = async () => {
      await user.click(screen.getByRole('button', { name: /分类任务历史/ }));
      await user.click(
        within(screen.getByRole('dialog')).getByRole('button', { name: /查看进度/ }),
      );
      expect(screen.getByRole('dialog')).toHaveTextContent('AI 分类任务');
    };

    await openDetail();
    await user.click(screen.getByRole('button', { name: '关闭' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('AI 分类任务历史');

    await openDetail();
    await user.click(screen.getByRole('button', { name: '返回历史' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('AI 分类任务历史');
  });

  it('只有管理素材权限时：不显示历史入口，批量入口仍可见禁用', async () => {
    // manage 能进页面、能勾选，但没有读/分类权限 → 看不到审计入口。
    canMock.mockImplementation((permission: string) => permission === 'mixcut:asset:manage');
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    const user = userEvent.setup();
    renderPage();

    expect(
      screen.queryByRole('button', { name: /分类任务历史/ }),
    ).not.toBeInTheDocument();

    // 批量入口仍可见但禁用，并点名需要的权限（可见即可知找谁开）。
    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));
    expect(screen.getByRole('button', { name: /AI 分类/ })).toBeDisabled();
    expect(
      screen.getByText('需要「发起、取消 AI 分类任务并应用分类建议」权限'),
    ).toBeInTheDocument();
  });

  it('读与分类权限都没有时不显示任务历史入口', () => {
    canMock.mockReturnValue(false);
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A]));
    renderPage();

    expect(
      screen.queryByRole('button', { name: /分类任务历史/ }),
    ).not.toBeInTheDocument();
  });

  it('从任务历史重新打开已取消的任务：显示跳过条数与在途说明，且不再提供取消', async () => {
    const cancelled: MixcutClassifyTaskOut = {
      ...TASK,
      status: 'cancelled',
      suggestions: [
        TASK.suggestions![0],
        TASK.suggestions![1],
        { id: 'sug_3', assetId: 'ref_c', position: 2, status: 'skipped', error: '任务已取消' },
      ],
    };
    taskMock.mockReturnValue({ data: cancelled, isError: false, error: null, isPending: false });
    historyMock.mockReturnValue(
      historyOf([summary({ id: 'task_1', status: 'cancelled', skippedCount: 1 })]),
    );
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A, UNCLASSIFIED_B]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: /分类任务历史/ }));
    const history = screen.getByRole('dialog');
    expect(within(history).getByText(/共 3 条 · 成功 1/)).toBeInTheDocument();
    await user.click(within(history).getByRole('button', { name: /查看结果/ }));

    expect((await screen.findAllByText('任务已取消')).length).toBeGreaterThan(0);
    expect(screen.getByText(/已跳过 1 条/)).toBeInTheDocument();
    expect(screen.getByText('已完成 2 / 3')).toBeInTheDocument();
    expect(screen.getByText(/正在请求的那条会跑完/)).toBeInTheDocument();
    // 取消后任务终态，但在途那条仍在跑：页面继续显示「处理中」，轮询由查询层守着。
    expect(screen.getByText('正在处理第 2 条')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '取消任务' })).not.toBeInTheDocument();
  });

  it('关闭弹窗后可从任务历史重新打开，并可取消未开始的素材', async () => {
    taskMock.mockReturnValue({ data: TASK, isError: false, error: null, isPending: false });
    historyMock.mockReturnValue(
      historyOf([summary({ id: 'task_1', status: 'running', succeededCount: 1 })]),
    );
    createTaskMock.mockImplementation(
      (_body, options: { onSuccess: (task: MixcutClassifyTaskOut) => void }) => {
        options.onSuccess(TASK);
      },
    );
    cancelTaskMock.mockImplementation(
      (_id: string, options: { onSuccess: () => void }) => options.onSuccess(),
    );
    listMock.mockReturnValue(queryOf([UNCLASSIFIED_A, UNCLASSIFIED_B]));
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('checkbox', { name: '选择 待整理A.mp4' }));
    await user.click(screen.getByRole('checkbox', { name: '选择 待整理B.mp4' }));
    await user.click(screen.getByRole('button', { name: /AI 分类/ }));
    await user.click(screen.getByRole('button', { name: '开始分类' }));

    // 进度以逐条建议为准：已完成 1 / 3，正在处理第 2 条
    expect(screen.getByText('已完成 1 / 3')).toBeInTheDocument();
    expect(screen.getByText('正在处理第 2 条')).toBeInTheDocument();
    expect(screen.getByText('前段')).toBeInTheDocument();

    // 关闭弹窗只停止观察，任务本身继续；运行中的任务可以从历史里继续看进度
    await user.click(screen.getAllByRole('button', { name: '关闭' }).at(-1) as HTMLElement);
    await user.click(screen.getByRole('button', { name: /分类任务历史/ }));
    await user.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: /查看进度/ }),
    );

    expect(screen.getByText('已完成 1 / 3')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '取消任务' }));
    const confirm = screen.getAllByRole('dialog').at(-1) as HTMLElement;
    expect(within(confirm).getByText(/未开始的素材不再发送/)).toBeInTheDocument();
    await user.click(within(confirm).getByRole('button', { name: '取消任务' }));

    await waitFor(() => expect(cancelTaskMock).toHaveBeenCalledWith('task_1', expect.anything()));
    expect(toastMock).toHaveBeenCalledWith('已取消：未开始的素材不会再发送');
  });
});
