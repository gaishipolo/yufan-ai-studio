import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { listCreativeItems, resetMockStore } from '@app/entities/teardown/model/mockStore';
import { DEFAULT_LIBRARY_FILTER } from '@app/entities/teardown/model/selectors';
import type {
  CreativeItemView,
  CreativeLibraryParams,
  TeardownJobList,
} from '@app/entities/teardown/model/types';
import LibraryPage from './LibraryPage';

const spies = vi.hoisted(() => ({
  addRemakeMutate: vi.fn(),
  deleteMutate: vi.fn(),
  batchMutateAsync: vi.fn(),
  backfillMutate: vi.fn(),
  itemsOverride: { value: null as CreativeItemView[] | null },
  approveCaptureMutate: vi.fn(),
  rejectCaptureMutate: vi.fn(),
  revokeCaptureMutate: vi.fn(),
  createYouyouLinkMutate: vi.fn(),
  batchClassifyMutate: vi.fn(),
  itemsParams: { value: undefined as CreativeLibraryParams | undefined },
  subjectId: { value: 'u-demo' },
  jobsState: { value: null as TeardownJobList | null },
  captureRequest: {
    value: {
      requestId: 'req-1',
      name: '测试编辑器',
      browser: 'Edge 130',
      fingerprint: 'a'.repeat(64),
      status: 'pending',
      expiresAt: '2026-12-23T10:00:00Z',
      createdAt: '2026-12-23T09:50:00Z',
    },
  },
  captureDevices: {
    value: [
      {
        id: 'dev-1',
        name: '我的 Chrome',
        browser: 'Chrome 130',
        fingerprint: 'b'.repeat(64),
        status: 'approved',
        approvedAt: '2026-12-23T08:00:00Z',
        lastUsedAt: '2026-12-23T09:00:00Z',
        createdAt: '2026-12-23T08:00:00Z',
      },
    ],
  },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', async () => {
  const store = await import('@app/entities/teardown/model/mockStore');
  return {
    teardownKeys: { items: ['teardown', 'items'] },
    useCreativeLibrary: (params: CreativeLibraryParams) => {
      spies.itemsParams.value = params;
      const all = spies.itemsOverride.value ?? store.listCreativeItems();
      const data = spies.itemsOverride.value
        ? store.buildCreativeLibraryPage(all, params, spies.subjectId.value)
        : store.listCreativeLibrary(params, spies.subjectId.value);
      return {
        data,
        isLoading: false,
        isError: false,
        refetch: vi.fn(),
      };
    },
    useBatchClassifyCreative: () => ({ mutate: spies.batchClassifyMutate, isPending: false }),
    useProducts: () => ({ data: store.listProducts() }),
    useCompetitors: () => ({ data: store.listCompetitors() }),
    useTagGroups: () => ({ data: store.listTagGroups() }),
    useRemakeItems: () => ({ data: store.listRemakeItems() }),
    useAddRemake: () => ({ mutate: spies.addRemakeMutate, isPending: false }),
    useDeleteCreative: () => ({ mutate: spies.deleteMutate, isPending: false }),
    useBackfillCreative: () => ({ mutate: spies.backfillMutate, isPending: false }),
    useBatchCreateReports: () => ({ mutateAsync: spies.batchMutateAsync, isPending: false }),
    useTemplates: () => ({
      data: [{ id: 'builtin', name: '参考图式创意拆解', builtIn: true, revision: 1 }],
    }),
    // TeardownShell / 新建拆解 / 手机地址弹窗所依赖的 hooks
    useYoumiStatus: () => ({ data: { status: 'connected' } }),
    useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
    useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useJobs: () => ({ data: spies.jobsState.value, isLoading: false, isError: false, error: null, refetch: vi.fn() }),
    useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useLanAddress: (path: string) => ({ data: { url: 'http://localhost:5173' + path, candidates: [] } }),
    useCaptureRequest: () => ({ data: spies.captureRequest.value, isLoading: false, isError: false }),
    useCaptureDevices: () => ({ data: spies.captureDevices.value, isLoading: false, isError: false }),
    useApproveCaptureRequest: () => ({ mutate: spies.approveCaptureMutate, isPending: false }),
    useRejectCaptureRequest: () => ({ mutate: spies.rejectCaptureMutate, isPending: false }),
    useRevokeCaptureDevice: () => ({ mutate: spies.revokeCaptureMutate, isPending: false }),
    useCreateYouyouLink: () => ({ mutate: spies.createYouyouLinkMutate, isPending: false }),
  };
});

function renderPage(
  permissions: string[] = ['*'],
  subjectOverrides: Partial<typeof GUEST_SUBJECT> = {},
  initialEntries?: string[],
) {
  spies.subjectId.value = subjectOverrides.id ?? 'u-demo';
  return render(
    <AccessProvider
      subject={{ ...GUEST_SUBJECT, id: 'u-demo', name: '演示管理员', permissions, ...subjectOverrides }}
    >
      <MemoryRouter initialEntries={initialEntries}>
        <LibraryPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

function expectCountMeta() {
  expect(document.body.textContent ?? '').toMatch(/筛选结果\s*13\s*条\s*\/\s*当前分类范围\s*13\s*条/);
}

function compareActionButtons(): HTMLElement[] {
  return screen.getAllByRole('button', { name: '拆片对比' });
}

describe('创意库页面（mock）', () => {
  beforeEach(() => {
    resetMockStore();
    spies.addRemakeMutate.mockReset();
    spies.deleteMutate.mockReset();
    spies.batchMutateAsync.mockReset();
    spies.backfillMutate.mockReset();
    spies.approveCaptureMutate.mockReset();
    spies.rejectCaptureMutate.mockReset();
    spies.revokeCaptureMutate.mockReset();
    spies.createYouyouLinkMutate.mockReset();
    spies.batchClassifyMutate.mockReset();
    spies.itemsParams.value = undefined;
    spies.itemsOverride.value = null;
    spies.subjectId.value = 'u-demo';
    spies.jobsState.value = null;
  });

  it('渲染列表、左侧产品筛选、创意形式筛选与分面计数联动', () => {
    renderPage();
    expect(screen.getByRole('heading', { name: '创意库' })).toBeInTheDocument();
    expect(screen.getByText('夜钓头灯实测：三档亮度对比，一开就亮')).toBeInTheDocument();
    expect(screen.getByText('露营氛围灯开箱：一挂就出片')).toBeInTheDocument();
    expect(screen.getAllByText(/归属用户 演示管理员/).length).toBeGreaterThan(0);
    expectCountMeta();

    // 按产品筛选：露营氛围灯·萤火 下不应再有「主播口播」
    fireEvent.click(screen.getByRole('checkbox', { name: /露营氛围灯·萤火/ }));
    expect(screen.queryByText('主播口播：为什么我们敢卖这个价')).toBeNull();
    expect(screen.getByText('露营氛围灯开箱：一挂就出片')).toBeInTheDocument();

    // 再叠加创意形式筛选后，没有结果的组合显示空态
    fireEvent.click(screen.getByRole('checkbox', { name: /户外照明·天火/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: /露营氛围灯·萤火/ }));
    expect(screen.getByText('主播口播：为什么我们敢卖这个价')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /场景种草/ }));
    expect(screen.getByText('没有符合条件的视频')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '清空筛选' }));
    expectCountMeta();
  });

  it('归属用户筛选：默认当前用户，选项含当前用户/全部用户/已有数据的用户', () => {
    renderPage();
    const ownerSelect = screen.getByLabelText('归属用户') as HTMLSelectElement;
    expect(ownerSelect.value).toBe('me');
    const optionTexts = Array.from(ownerSelect.options).map((o) => o.textContent ?? '');
    expect(optionTexts[0]).toBe('当前用户（演示管理员）（13）');
    expect(optionTexts[1]).toBe('全部用户（13）');
    // 当前用户已有数据且由「当前用户」选项代表，不重复列出
    expect(optionTexts.some((t) => t === '演示管理员（13）')).toBe(false);
    expect(screen.getByText('夜钓头灯实测：三档亮度对比，一开就亮')).toBeInTheDocument();

    // 以其他账号登录：默认只展示自己（此处为空），可切全部用户 / 已有数据的用户
    renderPage(['*'], { id: 'u-other', name: '新同学' });
    const selects = screen.getAllByLabelText('归属用户') as HTMLSelectElement[];
    const otherSelect = selects[selects.length - 1];
    expect(otherSelect.value).toBe('me');
    const otherOptions = Array.from(otherSelect.options).map((o) => o.textContent ?? '');
    expect(otherOptions[0]).toBe('当前用户（新同学）（0）');
    expect(otherOptions[1]).toBe('全部用户（13）');
    expect(otherOptions).toContain('演示管理员（13）');
  });

  it('归属用户筛选：非当前用户数据需切到全部用户或指定用户才可见', () => {
    renderPage(['*'], { id: 'u-other', name: '新同学' });
    const ownerSelect = screen.getByLabelText('归属用户') as HTMLSelectElement;
    expect(screen.queryByText('夜钓头灯实测：三档亮度对比，一开就亮')).toBeNull();
    expect(document.body.textContent ?? '').toMatch(/筛选结果\s*0\s*条\s*\/\s*当前分类范围\s*0\s*条/);

    fireEvent.change(ownerSelect, { target: { value: 'all' } });
    expect(screen.getByText('夜钓头灯实测：三档亮度对比，一开就亮')).toBeInTheDocument();
    expect(document.body.textContent ?? '').toMatch(/筛选结果\s*13\s*条\s*\/\s*当前分类范围\s*13\s*条/);

    fireEvent.change(ownerSelect, { target: { value: 'u-demo' } });
    expect(screen.getByText('夜钓头灯实测：三档亮度对比，一开就亮')).toBeInTheDocument();

    fireEvent.change(ownerSelect, { target: { value: 'me' } });
    expect(screen.queryByText('夜钓头灯实测：三档亮度对比，一开就亮')).toBeNull();
  });

  it('勾选：恰好 2 条已完成视频才可拆片对比；不再提供加入翻拍片单', () => {
    renderPage();
    const first = screen.getByRole('checkbox', { name: '选择视频 【商城】-12.28-怡鸿-天火546--10.mp4' });
    const second = screen.getByRole('checkbox', { name: '选择视频 夜钓头灯实测：三档亮度对比，一开就亮' });
    const pending = screen.getByRole('checkbox', { name: '选择视频 主播口播：为什么我们敢卖这个价' });

    fireEvent.click(first);
    fireEvent.click(second);
    const buttons = compareActionButtons();
    expect(buttons.length).toBe(1);
    expect(buttons[0]).toBeEnabled();

    fireEvent.click(pending);
    expect(compareActionButtons()[0]).toBeDisabled();
    expect(screen.getByText('拆片对比需恰好选择 2 条已完成视频')).toBeInTheDocument();

    fireEvent.click(pending);
    expect(screen.queryByRole('button', { name: /加入翻拍片单/ })).toBeNull();
  });

  it('展示消耗/ROI 列与人工改过标记，进行中任务显示顶部横幅', () => {
    spies.itemsOverride.value = listCreativeItems().map((it) =>
      it.id === 'it-02' ? { ...it, manualEdited: true } : it,
    );
    spies.jobsState.value = {
      items: [
        {
          id: 'job-running-1',
          itemId: 'it-01',
          kind: 'analyze',
          title: '正在进行拆解的视频',
          status: 'running',
          stage: 'visual',
          progressPct: 40,
          shotsDone: 1,
          shotsTotal: 3,
          errorMessage: '',
          createdAt: '2026-12-25T09:00:00Z',
          updatedAt: '2026-12-25T09:01:00Z',
          finishedAt: null,
        },
      ],
      counts: { queued: 0, running: 1, failed: 0 },
    };
    renderPage();
    expect(screen.getByRole('columnheader', { name: '消耗' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'ROI' })).toBeInTheDocument();
    // it-02 匹配了投放快照：消耗 1280.5 / ROI 4.4（无值条目显示 —）
    expect(screen.getByText('¥1,280.5')).toBeInTheDocument();
    expect(screen.getByText('4.40')).toBeInTheDocument();
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
    expect(screen.getByText('人工改过')).toBeInTheDocument();
    expect(screen.getByText(/库内有 1 条任务正在进行/)).toBeInTheDocument();
    expect(screen.getByText(/正在进行拆解的视频/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '查看任务进度' })).toBeInTheDocument();
  });

  it('进行中任务数用 counts 全量口径，不被列表 50 条上限与失败任务挤掉', () => {
    const failedJobs = Array.from({ length: 6 }, (_, i) => ({
      id: `job-failed-${i}`,
      itemId: `it-0${i}`,
      kind: 'analyze',
      title: `失败任务 ${i}`,
      status: 'failed',
      stage: 'done',
      progressPct: 100,
      shotsDone: 0,
      shotsTotal: 0,
      errorMessage: '拆解失败',
      createdAt: '2026-12-25T09:00:00Z',
      updatedAt: '2026-12-25T09:01:00Z',
      finishedAt: '2026-12-25T09:01:00Z',
    }));
    spies.jobsState.value = {
      items: [
        {
          id: 'job-running-1',
          itemId: 'it-01',
          kind: 'analyze',
          title: '正在进行拆解的视频',
          status: 'running',
          stage: 'visual',
          progressPct: 40,
          shotsDone: 1,
          shotsTotal: 3,
          errorMessage: '',
          createdAt: '2026-12-25T09:00:00Z',
          updatedAt: '2026-12-25T09:01:00Z',
          finishedAt: null,
        },
        ...failedJobs,
      ],
      counts: { queued: 1200, running: 6, failed: 6 },
    };
    renderPage();
    expect(screen.getByText(/库内有 1206 条任务正在进行/)).toBeInTheDocument();
    expect(screen.getByText(/正在进行拆解的视频/)).toBeInTheDocument();
    expect(screen.queryByText(/失败任务/)).toBeNull();
  });

  it('只读账号只保留筛选与查看，不显示写操作入口', () => {
    renderPage(['teardown:read']);
    expect(screen.queryByRole('button', { name: '新建拆解' })).toBeNull();
    expect(screen.queryByRole('button', { name: /从创意库移除/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /加入翻拍片单/ })).toBeNull();
    fireEvent.click(screen.getByRole('checkbox', { name: '选择视频 【商城】-12.28-怡鸿-天火546--10.mp4' }));
    expect(screen.queryByRole('button', { name: /批量开始拆解/ })).toBeNull();
  });

  it('新建拆解采集面板：三入口页签、上传入口与“导入后不自动拆解”提示', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '新建拆解' }));
    expect(screen.getByRole('dialog', { name: '新建拆解' })).toBeInTheDocument();
    expect(screen.getByLabelText('同行或竞品名称')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '按关键词' }));
    expect(screen.getByLabelText('搜索关键词')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '按赛道/行业' })).toBeNull();
    expect(screen.getByText('导入后进入创意库「待拆解」，需要时在创意库或详情页手动开始拆解。')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '选择本地视频' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '管理拆解模板' })).toBeInTheDocument();
  });

  it('多选后批量开始拆解：提交已选视频并展示跳过原因', async () => {
    spies.batchMutateAsync.mockResolvedValue({
      created: [{ id: 'rep-new', itemId: 'it-01' }],
      skipped: [
        {
          itemId: 'it-02',
          title: '夜钓头灯实测：三档亮度对比，一开就亮',
          reason: '已有正在进行的拆解',
        },
      ],
    });
    renderPage();
    fireEvent.click(screen.getByRole('checkbox', { name: '选择视频 【商城】-12.28-怡鸿-天火546--10.mp4' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '选择视频 夜钓头灯实测：三档亮度对比，一开就亮' }));
    fireEvent.click(screen.getByRole('button', { name: '批量开始拆解（2）' }));

    const dialog = screen.getByRole('dialog', { name: '批量开始拆解' });
    expect(within(dialog).getByText(/已选 2 条视频/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText('拆解模板')).toHaveValue('');
    expect(within(dialog).getByText(/每条视频按所属商品匹配/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: '开始拆解' }));

    await waitFor(() => expect(spies.batchMutateAsync).toHaveBeenCalledTimes(1));
    const body = spies.batchMutateAsync.mock.calls[0][0] as {
      itemIds: string[];
      templateId: string;
    };
    expect(body.itemIds).toHaveLength(2);
    expect(body.templateId).toBe('');
    expect(await within(dialog).findByText('已开始拆解 1 条，跳过 1 条')).toBeInTheDocument();
    expect(within(dialog).getByText('已有正在进行的拆解')).toBeInTheDocument();
    // 开始成功后清空勾选，避免重复提交
    expect(screen.queryByRole('button', { name: /批量开始拆解/ })).toBeNull();
    fireEvent.click(within(dialog).getByRole('button', { name: '完成' }));
    expect(screen.queryByRole('dialog', { name: '批量开始拆解' })).toBeNull();
  });
  it('批量开始拆解选择具体模板时提交该模板', async () => {
    spies.batchMutateAsync.mockResolvedValue({ created: [], skipped: [] });
    renderPage();
    fireEvent.click(screen.getByRole('checkbox', { name: '选择视频 【商城】-12.28-怡鸿-天火546--10.mp4' }));
    fireEvent.click(screen.getByRole('button', { name: '批量开始拆解（1）' }));
    const dialog = screen.getByRole('dialog', { name: '批量开始拆解' });
    fireEvent.change(within(dialog).getByLabelText('拆解模板'), { target: { value: 'builtin' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '开始拆解' }));
    await waitFor(() => expect(spies.batchMutateAsync).toHaveBeenCalledTimes(1));
    expect((spies.batchMutateAsync.mock.calls[0][0] as { templateId: string }).templateId).toBe('builtin');
  });
  it('采集设备：打开弹窗并撤销已配对设备', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '采集设备' }));
    const dialog = screen.getByRole('dialog', { name: '采集设备' });
    expect(within(dialog).getByText('我的 Chrome')).toBeInTheDocument();
    expect(within(dialog).getByText('已授权')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: '撤销' }));
    const confirm = screen.getByRole('dialog', { name: '撤销这台采集设备？' });
    fireEvent.click(within(confirm).getByRole('button', { name: '撤销' }));
    expect(spies.revokeCaptureMutate).toHaveBeenCalledTimes(1);
    expect(spies.revokeCaptureMutate.mock.calls[0][0]).toBe('dev-1');
  });

  it('带 captureRequest 参数打开创意库：自动弹出配对申请并可允许', () => {
    renderPage(['*'], {}, ['/teardown/library?captureRequest=req-1']);
    const dialog = screen.getByRole('dialog', { name: '采集设备' });
    expect(within(dialog).getByText('测试编辑器')).toBeInTheDocument();
    expect(within(dialog).getByText('等待允许')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: '允许这台设备' }));
    expect(spies.approveCaptureMutate).toHaveBeenCalledTimes(1);
    expect(spies.approveCaptureMutate.mock.calls[0][0]).toBe('req-1');
  });

  it('链接待补片条目显示“待补片”并可上传补片', async () => {
    const store = await import('@app/entities/teardown/model/mockStore');
    const existing = store.listCreativeItems()[0];
    spies.itemsOverride.value = [
      {
        ...existing,
        id: 'it-link',
        title: '链接待补片视频',
        origin: 'link',
        sourceLabel: '链接',
        sourceUrl: 'https://v.douyin.com/abc/',
        importStatus: 'pending',
        status: 'pending',
        ownerId: 'u-demo',
        ownerName: '演示管理员',
      },
    ];
    renderPage();
    expect(screen.getByText('待补片')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '上传视频补片 链接待补片视频' }));
    const file = new File(['video'], '补片.mp4', { type: 'video/mp4' });
    fireEvent.change(screen.getByLabelText('选择补片视频文件'), { target: { files: [file] } });
    await waitFor(() => expect(spies.backfillMutate).toHaveBeenCalledTimes(1));
    expect(spies.backfillMutate.mock.calls[0][0]).toMatchObject({ itemId: 'it-link' });
  });

  it('链接自动下载中/失败显示对应状态，失败原因挂在状态提示上', async () => {
    const store = await import('@app/entities/teardown/model/mockStore');
    const existing = store.listCreativeItems()[0];
    spies.itemsOverride.value = [
      {
        ...existing,
        id: 'it-dl',
        title: '下载中视频',
        origin: 'link',
        sourceLabel: '链接',
        sourceUrl: 'https://v.douyin.com/dl1/',
        importStatus: 'pending',
        status: 'pending',
        sourceMeta: { download: 'downloading' },
        ownerId: 'u-demo',
        ownerName: '演示管理员',
      },
      {
        ...existing,
        id: 'it-dlfail',
        title: '下载失败视频',
        origin: 'link',
        sourceLabel: '链接',
        sourceUrl: 'https://v.douyin.com/dl2/',
        importStatus: 'pending',
        status: 'pending',
        importError: '链接可能已失效',
        sourceMeta: { download: 'failed' },
        ownerId: 'u-demo',
        ownerName: '演示管理员',
      },
    ];
    renderPage();
    expect(screen.getByText('下载中')).toBeInTheDocument();
    expect(screen.getByText('下载失败').getAttribute('title')).toBe('链接可能已失效');
    expect(screen.queryByText('待补片')).toBeNull();
    expect(screen.getByRole('button', { name: '上传视频补片 下载失败视频' })).toBeInTheDocument();
  });

it('单条采集：输入柚柚兔详情链接并建单条批次', async () => {
    spies.createYouyouLinkMutate.mockResolvedValue({ id: 'b-1', name: '单条批次' });
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '单条采集' }));
    const dialog = screen.getByRole('dialog', { name: '柚柚兔单条采集' });
    fireEvent.change(within(dialog).getByLabelText(/详情页链接/), {
      target: { value: 'https://demo.douyoyo.com/videoDetails?key=123456' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: '建单条批次' }));
    await waitFor(() =>
      expect(spies.createYouyouLinkMutate).toHaveBeenCalledWith('https://demo.douyoyo.com/videoDetails?key=123456', expect.anything()),
    );
  });

  it('搜索输入防抖后以 q 参数重新查询', async () => {
    renderPage();
    expect(spies.itemsParams.value?.q).toBeUndefined();
    expect(spies.itemsParams.value?.limit).toBe(20);
    expect(spies.itemsParams.value?.offset).toBe(0);
    fireEvent.change(screen.getByLabelText('搜索创意'), { target: { value: '海盐' } });
    await waitFor(() => expect(spies.itemsParams.value?.q).toBe('海盐'), { timeout: 1500 });
  });

  it('批量归类：多选后提交带 revision 的批量请求', () => {
    renderPage();
    const boxes = screen.getAllByLabelText(/^选择视频 /);
    fireEvent.click(boxes[0]);
    fireEvent.click(boxes[1]);
    fireEvent.click(screen.getByRole('button', { name: /批量归类/ }));
    const dialog = screen.getByRole('dialog', { name: /批量归类/ });
    const productSelect = within(dialog).getByLabelText('批量归类-产品');
    const productOption = (within(productSelect).getAllByRole('option') as HTMLOptionElement[]).find(
      (o) => o.value !== '',
    );
    expect(productOption).toBeTruthy();
    fireEvent.change(productSelect, { target: { value: productOption!.value } });
    fireEvent.change(within(dialog).getByLabelText('批量归类-内容归属'), { target: { value: 'competitor' } });
    const compSelect = within(dialog).getByLabelText('批量归类-竞品');
    const compOption = (within(compSelect).getAllByRole('option') as HTMLOptionElement[]).find(
      (o) => o.value !== '',
    );
    expect(compOption).toBeTruthy();
    fireEvent.change(compSelect, { target: { value: compOption!.value } });
    fireEvent.click(within(dialog).getByRole('button', { name: '应用到 2 条' }));
    expect(spies.batchClassifyMutate).toHaveBeenCalledTimes(1);
    const payload = spies.batchClassifyMutate.mock.calls[0][0] as {
      items: { itemId: string; revision: number }[];
      productId: string | null;
      ownershipKind: string;
      competitorId: string | null;
    };
    expect(payload.items).toHaveLength(2);
    expect(payload.items[0].revision).toBe(1);
    expect(payload.productId).toBe(productOption!.value);
    expect(payload.ownershipKind).toBe('competitor');
    expect(payload.competitorId).toBe(compOption!.value);
  });

  it('对比面板：展开后按当前筛选结果展示分组统计', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '展开对比' }));
    expect(screen.getByText(/当前筛选结果 13 条/)).toBeInTheDocument();
    expect(screen.getByRole('group', { name: '对比分组方式' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: '视频数' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: '常见开场（前两段）' })).toBeInTheDocument();
  });

  it('已选超过 30 条时禁用交给 AI 洞察并提示', async () => {
    const store = await import('@app/entities/teardown/model/mockStore');
    const base = store.listCreativeItems()[0];
    spies.itemsOverride.value = Array.from({ length: 31 }, (_, i) => ({
      ...base,
      id: 'many-' + i,
      title: '多选视频 ' + i,
      ownerId: 'u-demo',
      ownerName: '演示管理员',
    }));
    renderPage();
    // 每页 20 条：当前页全选 20 条 → 翻到第 2 页再全选 11 条，跨页累计 31 条
    expect(screen.getAllByLabelText(/^选择视频 /)).toHaveLength(20);
    fireEvent.click(screen.getByRole('checkbox', { name: '全选当前页' }));
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    const page2 = screen.getAllByLabelText(/^选择视频 /);
    expect(page2).toHaveLength(11);
    fireEvent.click(screen.getByRole('checkbox', { name: '全选当前页' }));
    expect(screen.getByRole('button', { name: '交给 AI 洞察（31）' })).toBeDisabled();
    expect(screen.getByText('AI 洞察最多选 30 条')).toBeInTheDocument();
  });
  it('从详情返回时恢复筛选、排序、分页与滚动位置', async () => {
    const scrollTo = vi.fn();
    const originalScrollTo = window.scrollTo;
    Object.defineProperty(window, 'scrollTo', { configurable: true, writable: true, value: scrollTo });
    Object.defineProperty(window, 'scrollY', { configurable: true, writable: true, value: 240 });
    try {
      const filter = { ...DEFAULT_LIBRARY_FILTER, owner: 'all' as const, productIds: ['prod-1'] };
      const snapshot = {
        searchInput: '头灯',
        sort: 'cost' as const,
        filter,
        page: 1,
        pageKey: JSON.stringify(['头灯', filter, 'cost']),
        scrollTop: 180,
      };
      render(
        <AccessProvider
          subject={{ ...GUEST_SUBJECT, id: 'u-demo', name: '演示管理员', permissions: ['*'] }}
        >
          <MemoryRouter
            initialEntries={[
              { pathname: '/teardown/library', search: '', hash: '', state: { librarySnapshot: snapshot } },
            ]}
          >
            <LibraryPage />
          </MemoryRouter>
        </AccessProvider>,
      );
      expect(spies.itemsParams.value).toMatchObject({
        q: '头灯',
        owner: 'all',
        productIds: ['prod-1'],
        sort: 'cost',
        offset: 20,
      });
      await waitFor(() => expect(scrollTo).toHaveBeenCalledWith(0, 180));
    } finally {
      Object.defineProperty(window, 'scrollTo', {
        configurable: true,
        writable: true,
        value: originalScrollTo,
      });
    }
  });

  it('进入拆解详情时带上当前筛选、分页与滚动位置', () => {
    Object.defineProperty(window, 'scrollY', { configurable: true, writable: true, value: 356 });
    function StateProbe() {
      const loc = useLocation();
      return <pre data-testid="detail-state">{JSON.stringify(loc.state)}</pre>;
    }
    render(
      <AccessProvider
        subject={{ ...GUEST_SUBJECT, id: 'u-demo', name: '演示管理员', permissions: ['*'] }}
      >
        <MemoryRouter initialEntries={['/teardown/library']}>
          <Routes>
            <Route path="/teardown/library" element={<LibraryPage />} />
            <Route path="/teardown/items/:itemId" element={<StateProbe />} />
          </Routes>
        </MemoryRouter>
      </AccessProvider>,
    );
    fireEvent.click(screen.getByText('夜钓头灯实测：三档亮度对比，一开就亮'));
    const probe = screen.getByTestId('detail-state');
    const state = JSON.parse(probe.textContent ?? '{}') as {
      fromLibrary?: { scrollTop: number; page: number; sort: string; filter: { owner: string }; pageKey: string };
    };
    expect(state.fromLibrary).toBeTruthy();
    expect(state.fromLibrary?.scrollTop).toBe(356);
    expect(state.fromLibrary?.page).toBe(0);
    expect(state.fromLibrary?.sort).toBe('default');
    expect(state.fromLibrary?.filter.owner).toBe('me');
    expect(typeof state.fromLibrary?.pageKey).toBe('string');
    Object.defineProperty(window, 'scrollY', { configurable: true, writable: true, value: 0 });
  });
});
