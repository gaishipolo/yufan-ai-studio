import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CreativeScriptOut, ScriptSegmentModuleOut } from '@/shared/api/schema';
import ScriptLibraryPage from './ScriptLibraryPage';

const spies = vi.hoisted(() => ({
  items: { current: [] as CreativeScriptOut[] },
  params: { current: {} as Record<string, unknown> },
  modules: { current: [] as ScriptSegmentModuleOut[] },
  moduleParams: { current: {} as Record<string, unknown> },
  copyMutateAsync: vi.fn(),
  createMutateAsync: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => spies.navigate };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useCreativeScripts: (params: Record<string, unknown>) => {
    spies.params.current = params;
    return {
      data: { items: spies.items.current, total: spies.items.current.length },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    };
  },
  useScriptModules: (params: Record<string, unknown>) => {
    spies.moduleParams.current = params;
    return {
      data: {
        items: spies.modules.current,
        total: spies.modules.current.length,
        page: 1,
        pageSize: 20,
        sort: 'cost',
        startDate: '2026-12-01',
        endDate: '2026-12-30',
      },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    };
  },
  useScriptModuleFacets: () => ({
    data: { segments: ['痛点共情'], stages: ['opening'], techniques: ['悬念'] },
  }),
  useAssembleCreativeScript: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCreateCreativeScript: () => ({ mutateAsync: spies.createMutateAsync, isPending: false }),
  useCopyCreativeScript: () => ({ mutateAsync: spies.copyMutateAsync, isPending: false }),
  // TeardownShell 的弹窗依赖
  useTemplates: () => ({ data: [] }),
  useYoumiStatus: () => ({ data: { status: 'disabled' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBackfillCreative: () => ({ mutate: vi.fn(), isPending: false }),
  useLanAddress: (path: string) => ({
    data: { url: 'http://localhost:5173' + path, candidates: [] },
  }),
}));

function script(over: Partial<CreativeScriptOut> = {}): CreativeScriptOut {
  return {
    id: 's-1',
    ownerId: 'u-1',
    ownerName: '凌静',
    title: '口播-1 · 哺乳期胸型',
    category: '口播',
    body: {
      shots: [
        {
          index: 1,
          segment: '痛点共情',
          durationSec: 6,
          speaker: '模特',
          voiceover: '喂完奶胸型回不去',
          visualPrompt: '近景',
        },
      ],
    },
    status: 'draft',
    references: [],
    videoCount: 0,
    createdAt: '2026-12-30T00:00:00Z',
    updatedAt: '2026-12-30T08:00:00Z',
    ...over,
  };
}

function renderPage() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <ScriptLibraryPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.items.current = [];
  spies.params.current = {};
  spies.modules.current = [];
  spies.moduleParams.current = {};
  spies.copyMutateAsync.mockReset();
  spies.createMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
});

describe('脚本库列表', () => {
  it('渲染每行的标题、状态、首句与关联成片；点标题进入写作台', () => {
    spies.items.current = [
      script({ id: 's-1' }),
      script({
        id: 's-2',
        title: '剧情-10',
        status: 'changes_requested',
        videoCount: 2,
        effect: {
          videoCount: 2,
          matchedCount: 2,
          cost: 24000,
          pay: 0,
          roi: 1.9,
          plays: 0,
          rate3s: 36.4,
          rate5s: null,
          rate10s: null,
          passed: 1,
          passBase: 2,
          startDate: '2026-12-01',
          endDate: '2026-12-30',
        },
        body: { shots: [{ index: 1, segment: '场景钩子', voiceover: '她盯着我看了三秒' }] },
      }),
    ];
    renderPage();
    expect(screen.getByText('口播-1 · 哺乳期胸型')).toBeInTheDocument();
    // 状态页签里也有「需改」：行里的状态徽章 + 页签至少 2 处
    expect(screen.getAllByText('需改').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('喂完奶胸型回不去')).toBeInTheDocument();
    expect(screen.getByText('¥24,000 · 3s 36.4% · 达标 1/2')).toBeInTheDocument();
    expect(screen.getByText('关联 2 条 · 2026-12-01 ~ 2026-12-30')).toBeInTheDocument();
    fireEvent.click(screen.getByText('剧情-10'));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-2');
  });

  it('复制改写调用接口并把新草稿打开', async () => {
    spies.items.current = [script({ id: 's-1' })];
    spies.copyMutateAsync.mockResolvedValue(script({ id: 's-9', title: '副本' }));
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /复制改写/ }));
    await waitFor(() => expect(spies.copyMutateAsync).toHaveBeenCalledWith('s-1'));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-9');
  });

  it('没有拆解权限时禁用「复制改写」', () => {
    spies.items.current = [script({ id: 's-1' })];
    render(
      <AccessProvider
        subject={{
          ...GUEST_SUBJECT,
          permissions: ['teardown:read', 'page:teardown-scripts'],
        }}
      >
        <MemoryRouter>
          <ScriptLibraryPage />
        </MemoryRouter>
      </AccessProvider>,
    );
    const copy = screen.getByRole('button', { name: /复制改写/ }) as HTMLButtonElement;
    expect(copy.disabled).toBe(true);
  });

  it('切到段落模块页签：展示模块并把筛选传给接口', () => {
    spies.modules.current = [
      {
        id: 'm-1',
        reportId: 'r-a',
        itemId: 'i-a',
        itemTitle: '模块A',
        segmentIndex: 0,
        label: '痛点共情',
        unlabeled: false,
        stage: 'opening',
        durationSec: 4,
        shotCount: 1,
        matched: true,
        cost: 1000,
        rate3s: 50,
        techniques: ['悬念'],
        sentences: [{ sentenceIndex: 0, text: '喂完奶胸型回不去？', function: 'pain' }],
      },
    ];
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '段落模块' }));
    expect(screen.getByText('喂完奶胸型回不去？')).toBeInTheDocument();
    expect(screen.getByText('消耗 ¥1,000 · 3s 50.0%')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('模块阶段'), { target: { value: 'opening' } });
    expect(spies.moduleParams.current.stage).toBe('opening');
    fireEvent.change(screen.getByLabelText('模块排序'), { target: { value: 'rate3s' } });
    expect(spies.moduleParams.current.sort).toBe('rate3s');
    // 切回脚本页签仍显示脚本列表筛选
    fireEvent.click(screen.getByRole('button', { name: '脚本' }));
    expect(screen.getByLabelText('范围')).toBeInTheDocument();
  });

  it('点开头实验室入口跳独立视图', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '开头实验室' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/openings');
  });

  it('点状态筛选项把 status 传给列表接口', () => {
    spies.items.current = [script({ id: 's-1' })];
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '需改' }));
    expect(spies.params.current.status).toBe('changes_requested');
  });

  it('新建脚本先弹窗填标题，确认后才创建并进入写作台', async () => {
    spies.items.current = [];
    spies.createMutateAsync.mockResolvedValue({ id: 's-new' });
    renderPage();
    fireEvent.click(screen.getAllByRole('button', { name: '新建脚本' })[0]);
    expect(spies.createMutateAsync).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', { name: '新建脚本' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('脚本标题'), { target: { value: '新鲜猎奇开头脚本' } });
    fireEvent.click(screen.getByRole('button', { name: '创建草稿' }));
    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalled());
    expect(spies.createMutateAsync.mock.calls[0][0]).toMatchObject({ title: '新鲜猎奇开头脚本' });
    await waitFor(() => expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-new'));
  });

  it('筛选后无结果显示「没有符合条件的脚本」并能清除筛选', () => {
    spies.items.current = [];
    renderPage();
    expect(screen.getByText('还没有脚本')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '待审' }));
    expect(spies.params.current.status).toBe('pending_review');
    expect(screen.getByText('没有符合条件的脚本')).toBeInTheDocument();
    expect(screen.queryByText('还没有脚本')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '清除筛选' }));
    expect(spies.params.current.status).toBeUndefined();
    expect(screen.getByText('还没有脚本')).toBeInTheDocument();
  });
});
