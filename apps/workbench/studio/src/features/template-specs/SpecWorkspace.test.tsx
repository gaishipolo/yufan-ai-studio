import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { RouterProvider, createMemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryAssetOut, TagOut, TemplateSpecIn, TemplateSpecOut } from '@/shared/api/schema';
import type { ModelSpec } from '@/entities/model/model/types';
import { libraryApi } from '@/entities/library/api/library.api';
import { useToastStore } from '@/shared/lib/toast';
import { Toaster } from '@/shared/ui/Toaster';
import { SpecWorkspace } from './SpecWorkspace';

/**
 * 模板封装页的列表区。
 *
 * 这个页面一直**没有测试**（近千行，编辑器部分尤其重），这里只钉住列表卡片
 * 的操作集合 —— 它是「模板在哪个状态能做什么」的唯一出口。
 *
 * 起因是一个真缺陷：停用（`disabled`）的模板，卡片脚上只剩「编辑」和「删除」。
 * 按钮条件是 `status !== 'disabled'` 才画「发布」，于是下架之后想放回去
 * **没有任何入口** —— 死胡同。
 */

const { specs, trashedSpecs, listState, mutations, canState, templateTags, specFilterCalls, specListCalls, specTagCalls, modelsState } = vi.hoisted(() => ({
  modelsState: { current: [] as ModelSpec[] },
  canState: { caseWrite: true, templateTagCreate: true },
  specs: { current: [] as TemplateSpecOut[] },
  trashedSpecs: { current: [] as TemplateSpecOut[] },
  templateTags: { current: [] as TagOut[] },
  /** 每次 useSpecs 收到的 tagIds：断言标签筛选真的进了查询键。 */
  specFilterCalls: [] as string[][],
  /** 每次 useSpecs 的 (status, tagIds, options)：断言名称/状态/排序/日期筛选真进了查询。 */
  specListCalls: [] as {status: string; tagIds: string[]; options: Record<string, unknown>}[],
  /** 每次打标提交的参数。 */
  specTagCalls: [] as { key: string; tagIds: string[] }[],
  listState: { isError: false, error: null as unknown, refetch: vi.fn() },
  mutations: {
    /* 入参就是提交体（`TemplateSpecIn`）：有用例要断言「提交上去的提示词 /
       槽位 / 容器名是什么」。只声明 `{prompt}` 的话，断言别的字段会直接类型报错，
       而补一个 `as any` 又会把拼错的字段一起放过。 */
    save: vi.fn((_payload: TemplateSpecIn) =>
      Promise.resolve({ key: 'spec-1', revision: 2 }),
    ),
    refreshRevision: vi.fn(() => Promise.resolve({ key: 'spec-1', revision: 7 })),
    publish: vi.fn(() => Promise.resolve({ version: 3, spec: {} })),
    publishTest: vi.fn(() => Promise.resolve({version: 4, spec: {}})),
    withdraw: vi.fn(() => Promise.resolve({status: 'testing'})),
    disable: vi.fn(() => Promise.resolve({})),
    restore: vi.fn(() => Promise.resolve({})),
    remove: vi.fn(() => Promise.resolve({})),
  },
}));

/* 权限是输入条件之一：「设置案例」只在有 `library:case:write` 时出现。 */
vi.mock('@/shared/access/use-access', () => ({
  useCan: (permission: string) => {
    if (permission === 'library:case:write') return canState.caseWrite;
    if (permission === 'template_pack:create') return canState.templateTagCreate;
    return true;
  },
}));

vi.mock('@app/entities/template-spec/api/spec.queries', () => ({
  /* 上限来自后端：两个数说的是不同的事（存草稿 / 能不能发布）。 */
  useSpecLimits: () => ({data: {promptMax: 20000, promptExecutionLimit: 7000}}),
  useSpecs: (status = '', tagIds: string[] = [], options: Record<string, unknown> = {}) => {
    specFilterCalls.push(tagIds);
    specListCalls.push({status, tagIds, options});
    return {
      data: listState.isError ? undefined : { items: specs.current, total: specs.current.length, page: 1, pageSize: 100 },
      isLoading: false,
      isError: listState.isError,
      error: listState.error,
      isFetching: false,
      refetch: listState.refetch,
    };
  },
  useTemplateTags: () => ({ data: templateTags.current, isLoading: false }),
  useTemplateTagMutations: () => ({
    create: { mutateAsync: vi.fn(), isPending: false },
    rename: { mutateAsync: vi.fn(), isPending: false },
    move: { mutateAsync: vi.fn(), isPending: false },
    remove: { mutateAsync: vi.fn(), isPending: false },
  }),
  useSpecTagMutations: () => ({
    mutate: (args: { key: string; tagIds: string[] }) => {
      specTagCalls.push(args);
    },
    isPending: false,
  }),
  useTrashedSpecs: () => ({
    data: {
      items: trashedSpecs.current,
      total: trashedSpecs.current.length,
      page: 1,
      pageSize: 100,
    },
    isLoading: false,
    isError: false,
    error: null,
  }),
  useSpecMutations: () => ({
    validate: { mutateAsync: vi.fn(), isPending: false },
    save: { mutateAsync: mutations.save, isPending: false },
  refreshRevision: { mutateAsync: mutations.refreshRevision, isPending: false },
    publish: { mutateAsync: mutations.publish, isPending: false },
    publishTest: {mutateAsync: mutations.publishTest, isPending: false},
    withdraw: {mutateAsync: mutations.withdraw, isPending: false},
    disable: { mutateAsync: mutations.disable, isPending: false },
    remove: { mutateAsync: mutations.remove, isPending: false },
    restore: { mutateAsync: mutations.restore, isPending: false },
  }),
}));

vi.mock('@/entities/model/api/model.queries', () => ({
  useModels: (capability: string) =>
    modelsState.current.filter((item) => item.capability === capability),
}));

vi.mock('@/entities/library/api/library.queries', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    useLibraryTags: () => ({ data: [] }),
    useLibraryDetail: () => ({ data: null, isLoading: false }),
    useLibraryMedia: () => ({ url: 'blob:video', isLoading: false }),
  };
});

vi.mock('@app/entities/template-case/api/case.queries', () => ({
  /* 案例列表与写操作：页面每次渲染都会拉一次案例库（useTemplateCases），
     不 mock 就会在 jsdom 里真发请求 —— jsdom 的默认地址是
     http://localhost:3000，axios 的 baseURL 又是相对路径 /api/v1，
     连不上就抛 AggregateError（本机实测 85 次、CI 失败日志里 102 次）。
     单元测试不该打真实网络，这里补上 mock。 */
  useTemplateCases: () => ({
    data: { items: [], total: 0, page: 1, pageSize: 100, categories: [] },
  }),
  useCaseMutations: () => ({
    create: { mutateAsync: vi.fn(), isPending: false },
    update: { mutateAsync: vi.fn(), isPending: false },
    offline: { mutateAsync: vi.fn(), isPending: false },
    online: { mutateAsync: vi.fn(), isPending: false },
    remove: { mutateAsync: vi.fn(), isPending: false },
    restore: { mutateAsync: vi.fn(), isPending: false },
  }),
}));

vi.mock('@/entities/library/api/library.api', () => ({
  libraryApi: { setPurpose: vi.fn(), selection: vi.fn(), frame: vi.fn() },
}));

/* 案例封面会去取素材字节：列表区用不到，替成占位。 */
vi.mock('@/entities/library/ui/CaseCover', () => ({
  CaseCover: () => <div data-testid="case-cover" />,
}));

function specOf(overrides: Partial<TemplateSpecOut> = {}): TemplateSpecOut {
  return {
    id: 'spec-1',
    key: 'spec-1',
    name: '商品图模板',
    description: '',
    ownerId: 'u-1',
    status: 'draft',
    revision: 1,
    fingerprint: 'fp',
    currentVersion: 0,
    usageCount: 0,
    publishedAt: null,
    disabledAt: null,
    deletedAt: null,
    createdAt: '2026-11-01T00:00:00Z',
    updatedAt: '2026-11-01T00:00:00Z',
    draft: null,
    demoAssetId: null,
    latest: null,
    ...overrides,
  } as TemplateSpecOut;
}

/* toast store 是模块级单例：成功提示现在走 toast，每个用例必须从空开始 */
beforeEach(() => {
  canState.caseWrite = true;
  canState.templateTagCreate = true;
  templateTags.current = [];
  modelsState.current = [];
  vi.mocked(libraryApi.frame).mockReset();
  vi.mocked(libraryApi.frame).mockResolvedValue(new Blob(['jpeg']));
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(() => 'blob:frame-preview'),
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
  specFilterCalls.length = 0;
  specListCalls.length = 0;
  specTagCalls.length = 0;
  /* 图片插槽预设存在 localStorage；不清的话上一个用例改的预设会漏到下一个。 */
  localStorage.clear();
  for (const item of useToastStore.getState().items) {
    useToastStore.getState().dismiss(item.id);
  }
});

function renderWorkspace(rows: TemplateSpecOut[], path = '/') {
  specs.current = rows;
  /* 页面里有一个裸 `useMutation`（把素材移进案例池），它要 QueryClient。 */
  const client = createTestQueryClient();
  /* 「离开前问一声」用的是 `useBlocker`，它要求 **data router** 上下文
     （项目里是 `createBrowserRouter`）。`MemoryRouter` 不行，必须是
     `createMemoryRouter` + `RouterProvider`。 */
  const router = createMemoryRouter([
    { path: '/', element: <SpecWorkspace /> },
    { path: '/elsewhere', element: <p>别的页面</p> },
  ], { initialEntries: [path] });
  return {
    ...render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
        <Toaster />
      </QueryClientProvider>,
    ),
    /* 路由切换那一条要主动导航，所以把 router 交出去 */
    router,
  };
}

/** 取到某张模板的卡片（页面上还有其他 listitem 之类，按名字定位）。 */
function cardOf(name: string) {
  const heading = screen.getByRole('button', { name });
  const card = heading.closest('div.rounded-2xl') ?? heading.parentElement?.parentElement;
  if (!card) throw new Error(`找不到 ${name} 的卡片`);
  return within(card as HTMLElement);
}

describe('模板封装 · 列表卡片的操作集合', () => {
  it('草稿：有「编辑」和「发布」，没有「停用」', () => {
    renderWorkspace([specOf({ status: 'draft' })]);

    const card = cardOf('商品图模板');
    expect(card.getByRole('button', { name: '编辑' })).toBeInTheDocument();
    expect(card.getByRole('button', { name: '发布' })).toBeInTheDocument();
    expect(card.queryByRole('button', { name: '停用' })).not.toBeInTheDocument();
    expect(card.queryByRole('button', { name: '启用' })).not.toBeInTheDocument();
  });

  it('已发布：有「转测试」和「停用」，没有「发布」', () => {
    renderWorkspace([specOf({status: 'published', currentVersion: 2})]);

    const card = cardOf('商品图模板');
    expect(card.getByRole('button', {name: '转测试'})).toBeInTheDocument();
    expect(card.getByRole('button', {name: '停用'})).toBeInTheDocument();
    expect(card.queryByRole('button', {name: '发布'})).not.toBeInTheDocument();
  });

  it('测试中：有「发布」和「停用」，发布按钮提示所有人可见', () => {
    renderWorkspace([specOf({status: 'testing', currentVersion: 2})]);

    const card = cardOf('商品图模板');
    const publish = card.getByRole('button', {name: '发布'});
    expect(publish).toHaveAttribute('title', '正式发布：所有模板库用户可用');
    expect(card.getByRole('button', {name: '停用'})).toBeInTheDocument();
    /* 状态徽标必须说得出「测试中」：不然作者以为这份已经对所有人上线了。 */
    expect(card.getByText('测试中')).toBeInTheDocument();
  });

  it('点「转测试」先确认，确认后调用 withdraw', async () => {
    /* 断言「没调 publish」要看调用次数，先清掉前面用例留下的记录。 */
    mutations.withdraw.mockClear();
    mutations.publish.mockClear();
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'published', currentVersion: 2})]);

    await user.click(cardOf('商品图模板').getByRole('button', {name: '转测试'}));
    expect(screen.getByRole('dialog', {name: '转为测试中？'})).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '转为测试中'}));
    expect(mutations.withdraw).toHaveBeenCalledWith('spec-1');
    /* 撤回不是发布：走错接口会额外生成一个版本，还把模板重新公开了。 */
    expect(mutations.publish).not.toHaveBeenCalled();
  });

  it('点「转测试」再取消：不发 withdraw', async () => {
    mutations.withdraw.mockClear();
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'published', currentVersion: 2})]);

    await user.click(cardOf('商品图模板').getByRole('button', {name: '转测试'}));
    await user.click(screen.getByRole('button', {name: '取消'}));

    expect(mutations.withdraw).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog', {name: '转为测试中？'})).not.toBeInTheDocument();
  });

  it('编辑页有「测试发布」按钮', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'draft'})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));

    expect(screen.getByRole('button', {name: '测试发布'})).toBeInTheDocument();
  });

  /* 已发布的模板在编辑器里**不给**「测试发布」：那颗按钮不做确认，
     点下去会无声地把模板撤成测试中。下线只能走卡片的「转测试」。 */
  it('已发布的模板：编辑页没有「测试发布」，但仍有「保存并发布」', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'published', currentVersion: 2})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));

    expect(screen.queryByRole('button', {name: '测试发布'})).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: '保存并发布'})).toBeInTheDocument();
  });

  /* 这条是这个测试文件存在的理由：停用态**必须**给一条回到上线的路。
     以前条件是 `status !== 'disabled'` 才画「发布」，于是下架的模板
     只剩「编辑」和「删除」—— 想放回去没有任何入口。 */
  it('已停用：有「启用」，没有「发布」「停用」', () => {
    renderWorkspace([specOf({ status: 'disabled', currentVersion: 2 })]);

    const card = cardOf('商品图模板');
    expect(card.getByRole('button', { name: '启用' })).toBeInTheDocument();
    expect(card.queryByRole('button', { name: '发布' })).not.toBeInTheDocument();
    expect(card.queryByRole('button', { name: '停用' })).not.toBeInTheDocument();
  });

  it('点「启用」走的是 publish 接口（同一个动作，只是说法不同）', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'disabled', currentVersion: 2 })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '启用' }));

    expect(mutations.publish).toHaveBeenCalledWith({key: 'spec-1', expectedRevision: 1});
  });

  /* 停用态走幂等分支，版本号不变。这时候说「已发布 v2」会让人以为又发了一版。 */
  it('启用成功：提示说「已启用」，且走浮层 toast 不占文档流', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'disabled', currentVersion: 2 })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '启用' }));

    const notice = await screen.findByText('已启用 商品图模板');
    /* 内联横幅出现/消失会顶动下面的卡片，这就是页面抖动的来源。
       断言它待在 toast 的 `role="status"` 容器里 —— 改回内联 Notice 会变红。 */
    expect(notice.closest('[role="status"]')).not.toBeNull();
    expect(screen.queryByText(/已发布 商品图模板 v/)).not.toBeInTheDocument();
  });

  it('草稿发布成功仍然说「已发布 vN」（别把两种说法混起来）', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '发布' }));

    expect(await screen.findByText('已发布 商品图模板 v3')).toBeInTheDocument();
  });

  /* 回收站里的人只该看到「恢复」——它连「编辑」都不给（`trashed` 会禁用标题按钮）。
     这条同时确认：卡片脚上的按钮集合是被 `trashed` **整块替换**的，
     不是叠加在草稿/已发布那套上面。 */
  it('回收站视图：给的是「恢复」，不给发布/停用/启用/删除', async () => {
    const user = userEvent.setup();
    trashedSpecs.current = [
      specOf({ status: 'disabled', deletedAt: '2026-11-10T00:00:00Z' }),
    ];
    renderWorkspace([]);

    await user.click(screen.getByRole('button', { name: /回收站/ }));

    const card = cardOf('商品图模板');
    expect(card.getByRole('button', { name: /恢复/ })).toBeInTheDocument();
    expect(card.queryByRole('button', { name: '发布' })).not.toBeInTheDocument();
    expect(card.queryByRole('button', { name: '启用' })).not.toBeInTheDocument();
    expect(card.queryByRole('button', { name: '停用' })).not.toBeInTheDocument();
    expect(card.queryByRole('button', { name: '删除' })).not.toBeInTheDocument();
  });
});

/**
 * 编辑器里「提示词」的形态。
 *
 * 它**不套板块外壳**：这一页真正在写的就是提示词，和下面「槽位速览」
 * 「展示案例」不是同级信息。给它一条「提示词」标题带子，只是把输入框
 * 自己已经说明的事再说一遍。
 *
 * 「+ 文本素材」也去掉了：左栏「槽位」板块的加号菜单本来就能加任意类型。
 */
/**
 * 模板独立的两级标签：筛选条、词表管理入口、卡片标签。
 *
 * 守卫点都在「串起来」的地方：筛选必须进 useSpecs 的 tagIds（否则点了没反应），
 * 打标只提交二级取值（维度不可打标），管理入口必须过权限码。
 */
const TEMPLATE_TAGS: TagOut[] = [
  { id: 't1', name: '产品', depth: 1, specCount: 4 },
  { id: 't11', name: '6036', parentId: 't1', parentName: '产品', depth: 2, specCount: 2 },
  { id: 't12', name: 'T35', parentId: 't1', parentName: '产品', depth: 2, specCount: 2 },
  { id: 't2', name: '风格', depth: 1, specCount: 3 },
  { id: 't21', name: '写实', parentId: 't2', parentName: '风格', depth: 2, specCount: 3 },
];

describe('模板封装 · 两级标签', () => {
  it('筛选条分维度 / 取值两行，取值随选中维度收窄', async () => {
    const user = userEvent.setup();
    templateTags.current = TEMPLATE_TAGS;
    renderWorkspace([specOf()]);

    const top = within(screen.getByRole('group', { name: '模板维度标签' }));
    const second = within(screen.getByRole('group', { name: '模板取值标签' }));
    expect(top.getByRole('button', { name: /^产品/ })).toBeInTheDocument();
    expect(second.getByRole('button', { name: /^写实/ })).toBeInTheDocument();
    /* 与模板库共用一套：两行都是单选，规则挂在行标题 title 上。 */
    expect(screen.getByText('维度')).toHaveAttribute(
      'title',
      expect.stringContaining('单选'),
    );

    await user.click(top.getByRole('button', { name: /^产品/ }));
    expect(second.queryByRole('button', { name: /^写实/ })).not.toBeInTheDocument();
    expect(second.getByRole('button', { name: /^6036/ })).toBeInTheDocument();
    /* 真的进了查询键 —— 只改视觉高亮不算筛选。 */
    expect(specFilterCalls.at(-1)).toEqual(['t1']);
  });

  it('点取值单选切换，兄弟取值仍可见；再点一次只取消取值', async () => {
    const user = userEvent.setup();
    templateTags.current = TEMPLATE_TAGS;
    renderWorkspace([specOf()]);

    const second = within(screen.getByRole('group', { name: '模板取值标签' }));
    await user.click(second.getByRole('button', { name: /^6036/ }));
    expect(specFilterCalls.at(-1)).toEqual(['t11']);
    expect(second.getByRole('button', { name: /^T35/ })).toBeInTheDocument();

    await user.click(second.getByRole('button', { name: /^T35/ }));
    expect(specFilterCalls.at(-1)).toEqual(['t12']);

    await user.click(second.getByRole('button', { name: /^T35/ }));
    /* 取消取值后父维度仍在，所以请求落到整个维度。 */
    expect(specFilterCalls.at(-1)).toEqual(['t1']);

    await user.click(screen.getByRole('button', { name: '清除筛选' }));
    expect(specFilterCalls.at(-1)).toEqual([]);
  });

  it('跨维度也单选：点另一个维度会替换当前维度与取值', async () => {
    const user = userEvent.setup();
    templateTags.current = TEMPLATE_TAGS;
    renderWorkspace([specOf()]);

    const top = within(screen.getByRole('group', { name: '模板维度标签' }));
    const second = within(screen.getByRole('group', { name: '模板取值标签' }));
    await user.click(second.getByRole('button', { name: /^6036/ }));
    expect(specFilterCalls.at(-1)).toEqual(['t11']);

    await user.click(top.getByRole('button', { name: /^风格/ }));
    expect(specFilterCalls.at(-1)).toEqual(['t2']);
    await user.click(second.getByRole('button', { name: /^写实/ }));
    expect(specFilterCalls.at(-1)).toEqual(['t21']);
  });

  it('管理标签入口受 template_pack:create 控制', async () => {
    const user = userEvent.setup();
    templateTags.current = TEMPLATE_TAGS;
    canState.templateTagCreate = false;
    renderWorkspace([specOf()]);
    expect(screen.queryByRole('button', { name: '管理标签' })).not.toBeInTheDocument();

    canState.templateTagCreate = true;
    renderWorkspace([specOf()]);
    await user.click(screen.getByRole('button', { name: '管理标签' }));
    expect(screen.getByRole('dialog', { name: '管理模板标签' })).toBeInTheDocument();
  });

  it('卡片显示标签名，最多 3 枚，其余收成 +N', () => {
    templateTags.current = TEMPLATE_TAGS;
    renderWorkspace([specOf({ tagIds: ['t11', 't12', 't21', 't1'] })]);

    const card = cardOf('商品图模板');
    expect(card.getByText('6036')).toBeInTheDocument();
    expect(card.getByText('T35')).toBeInTheDocument();
    expect(card.getByText('写实')).toBeInTheDocument();
    /* 第 4 枚不画，维度本身也不该被当成可显示的业务标签。 */
    expect(card.queryByText('产品')).not.toBeInTheDocument();
    expect(card.getByText('+1')).toBeInTheDocument();
  });

  it('打标签只提交二级取值，不把维度当可选项', async () => {
    const user = userEvent.setup();
    templateTags.current = TEMPLATE_TAGS;
    renderWorkspace([specOf({ tagIds: ['t11'] })]);

    const card = cardOf('商品图模板');
    await user.click(card.getByRole('button', { name: '打标签' }));
    await user.click(card.getByRole('button', { name: '商品图模板 的标签' }));

    expect(screen.queryByRole('checkbox', { name: '产品' })).not.toBeInTheDocument();
    await user.click(await screen.findByRole('checkbox', { name: '产品 / T35' }));
    await user.click(card.getByRole('button', { name: '保存标签' }));

    expect(specTagCalls).toEqual([{ key: 'spec-1', tagIds: ['t11', 't12'] }]);
  });

  it('没有建模板权限时卡片不给打标签入口', () => {
    canState.templateTagCreate = false;
    renderWorkspace([specOf({ tagIds: ['t11'] })]);
    expect(
      cardOf('商品图模板').queryByRole('button', { name: '打标签' }),
    ).not.toBeInTheDocument();
  });
});

describe('模板封装 · 编辑器里的提示词', () => {
  const enterEditor = async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    return user;
  };

  /* 标题加回来了（2026-11-19 用户要求），但**只是**一行字 ——
     不再套「板块外壳」那条带渐变底 + 竖条的标题带。 */
  it('有「提示词」这行标题，但不是一整个板块外壳', async () => {
    await enterEditor();

    expect(screen.getByText('提示词')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '提示词' })).not.toBeInTheDocument();
  });

  it('提示词输入框本身还在（取消的是外壳，不是框）', async () => {
    await enterEditor();

    expect(screen.getByRole('textbox', { name: '提示词' })).toBeInTheDocument();
  });

  /* 超了就是发不出去 —— 数字本身说明不了这件事，得让它变红。 */
  it('超过可发布上限时，字数计数变红', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        status: 'draft',
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: 'x'.repeat(7001),
          slots: [{key: 'image_1', type: 'image', position: 0, label: '主图'}],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    /* 两段提示词各有一个计数器（主 / 随机档），超限的是主提示词那一个。 */
    const counters = screen.getAllByText(new RegExp(`/\\s*7000`));
    expect(counters.some(node => node.className.includes('text-danger-deep'))).toBe(true);
  });

  it('不再有「+ 文本素材」这个重复入口（左栏加号菜单已覆盖）', async () => {
    await enterEditor();

    expect(screen.queryByRole('button', { name: /文本素材/ })).not.toBeInTheDocument();
  });

  it('不再有「随机档提示词」编辑框（死字段已下线）', async () => {
    await enterEditor();

    expect(screen.queryByRole('textbox', { name: '随机档提示词' })).not.toBeInTheDocument();
  });

  /* 字数是一门**约束**（超了发不出去），取消板块时不能连带删掉。 */
  it('字数上限显示的是**能不能发布**的那个数（7000），不是存草稿的 20000', async () => {
    await enterEditor();

    // 提示词框显示的是可发布上限
    expect(screen.getAllByText(new RegExp(`/\\s*7000`)).length).toBeGreaterThan(0);
    expect(screen.queryByText(new RegExp(`/\\s*20000`))).not.toBeInTheDocument();
  });

  /* 「槽位速览」整块取消：它的信息（已固定 / 用户填写）搬到了提示词框
     下面那排 chip 上，所以这里要确认板块真的不在了。 */
  it('没有「槽位速览」板块', async () => {
    await enterEditor();

    expect(screen.queryByRole('heading', { name: '槽位速览' })).not.toBeInTheDocument();
  });

  /* 用户报的那条：粘贴一个**正确**的引用，界面说「不要手写大括号」，
     而且那段字留在框里 —— 因为它既没进 `value`、也没人收拾 DOM。 */
  it('粘贴正确的槽位引用 → 直接变胶囊，不出红字', async () => {
    const user = await enterEditor();
    const box = screen.getByRole('textbox', { name: '提示词' });

    await user.click(box);
    await user.paste('参考 {{slot:image_1}}');

    const capsule = await waitFor(() => {
      const found = box.querySelector('[data-token]');
      expect(found).not.toBeNull();
      return found as HTMLElement;
    });
    expect(capsule).toHaveTextContent('图片 1');
    expect(box.textContent).not.toContain('{{slot:');
    expect(screen.queryByText(/不要手写大括号/)).not.toBeInTheDocument();
  });

  /* 结构变了就要重编号：把第 1 个图片槽位改成文本，它退出视觉编号，
     第 2 个槽位从 `{{Mixed 2}}` 前移到 `{{Mixed 1}}` —— 不动的话，正文里
     那个引用会静默指向**另一个槽位**，作者完全看不出来。 */
  it('把第一个槽位改成文本后，后面的编号前移，且不留悬空引用', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        status: 'draft',
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: 'A {{Mixed 1}} B {{Mixed 2}}',
          slots: [
            {key: 'image_1', type: 'image', position: 0, label: '主图', minCount: 1, maxCount: 1},
            {key: 'image_2', type: 'image', position: 1, label: '细节', minCount: 1, maxCount: 1},
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    await user.click(screen.getAllByRole('button', { name: '展开更多设置' })[0]);
    await user.selectOptions(screen.getAllByRole('combobox', { name: '类型' })[0], 'text');

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    const sent = mutations.save.mock.calls[0][0];
    // 第 1 个槽位不再是视觉槽位 → 它那处引用变成 key 形态；第 2 个前移到 1 号
    expect(sent.prompt).toBe('A {{slot:image_1}} B {{Mixed 1}}');
    // 一条悬空引用都不许有（key 都还在）
    expect(sent.prompt).not.toMatch(/\{\{slot:(?!image_1)/);
  });

  /* 可选槽位：正文里那处引用只能落在框选段里 —— 但**只提示、不拦写入**。
   *
   * 老模板打开时，正文里那处引用（就是它的插入点）天然落在段外；而作者要做的
   * 恰恰是把它删掉。拦写入会让人连字都改不动 —— 这次改动要「强制改正」的
   * 正是那批模板，不能在门口就把人卡住。真正的闸在保存时（后端：正文里
   * 恰好一处 + 标记来自框选段）。 */
  it('粘贴指向可选槽位的引用 → 写进去并提示（不拦写入）', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        status: 'draft',
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: '主图 {{Mixed 1}}',
          slots: [
            {key: 'image_1', type: 'image', position: 0, label: '主图', minCount: 1, maxCount: 1},
            {key: 'image_2', type: 'image', position: 1, label: '角色', minCount: 0, maxCount: 1},
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    const box = screen.getByRole('textbox', { name: '提示词' });

    await user.click(box);
    await user.paste(' {{Mixed 2}}');

    /* 写进去了：框里能看到那个引用（可选槽位不在 @ 候选里，渲染成什么样
       由编辑器决定，这里只断言「字进去了，没被弹回」）。 */
    await waitFor(() => {
      expect(box.textContent).toContain('Mixed 2');
    });
    /* 但提示了：可选槽位只能被框选。 */
    expect(await screen.findByText(/只能被框选/)).toBeInTheDocument();
  });

  /* 反过来：粘一个**不存在**的 key，必须拒，并且说清是哪个 key。
     前面那条改动要是把校验一起放松了（「只要是花括号就放」），这条会红。 */
  it('粘贴不存在的槽位引用 → 拒掉，并指名是哪个 key', async () => {
    const user = await enterEditor();
    const box = screen.getByRole('textbox', { name: '提示词' });

    await user.click(box);
    await user.paste('{{slot:image_9}}');

    expect(await screen.findByText(/没有叫「image_9」的槽位/)).toBeInTheDocument();
    // 没写进去：框里还是空的
    expect(box.textContent).toBe('');
  });

  /**
   * 这次改动的**核心守卫**：框选一段文字设为可选槽位的默认描述，
   * 保存到服务端的正文必须变成槽位引用 —— 否则填了素材描述也不会消失
   * （Q1=A）。纯函数那层的往返测试不够：这里要钉住「菜单 → 提交」整条链。
   */
  it('框选正文设为默认描述：提交时那段让位给引用，描述留在 emptyText', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: '将一只猫放入场景这个场景：一望无际的雪原',
          slots: [
            {
              key: 'image_1', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 0, maxCount: 1, label: '场景', position: 0,
            },
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    const box = screen.getByRole('textbox', { name: '提示词' });
    // jsdom 里手动建选区：对准正文节点里「一望无际的雪原」那一段。
    const textNode = Array.from(box.childNodes).find(
      node => node.nodeType === Node.TEXT_NODE && node.textContent?.includes('一望无际的雪原'),
    ) as Text;
    const at = textNode.textContent!.indexOf('一望无际的雪原');
    const range = document.createRange();
    range.setStart(textNode, at);
    range.setEnd(textNode, at + '一望无际的雪原'.length);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    document.dispatchEvent(new Event('selectionchange'));

    const menu = await screen.findByRole('menu');
    expect(menu).toHaveTextContent('设为默认描述');
    // 菜单里只列可选、用户填的槽位
    const item = within(menu).getByRole('menuitem', { name: /场景/ });
    await user.click(item);

    // 正文里那段还在、可编辑、且被高亮（不是胶囊）
    expect(box.querySelector('[data-anchor="image_1"]')?.textContent).toBe('一望无际的雪原');
    expect(box.querySelector('[data-token]')).toBeNull();

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    const sent = mutations.save.mock.calls[0][0];
    expect(sent.prompt).toBe('将一只猫放入场景这个场景：{{Mixed 1}}');
    expect(sent.slots?.[0].emptyText).toBe('一望无际的雪原');
    // 不能把锚点标记或描述原文留在提交的正文里
    expect(sent.prompt).not.toContain('⟦');
    expect(sent.prompt).not.toContain('一望无际的雪原');
  });
  /**
   * 框选到正文**最后一段**时，浏览器把选区终点表示成「编辑器根元素的第 N 个
   * 子节点之后」—— 容器就是根元素本身，不是某个文本节点。
   *
   * 曾经只遍历根的子节点去找容器，永远匹配不到 → 选区被当成空的 →
   * 框选菜单不弹。作者框最后一段就完全没反应，且看不出原因。
   */
  it('框选到正文末尾（选区边界落在编辑器根元素上）→ 菜单照常出现', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'm',
          prompt: '将一只猫放入场景这个场景：一望无际的雪原',
          slots: [
            {
              key: 'image_1', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 0, maxCount: 1, label: '场景', position: 0,
            },
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    const box = screen.getByRole('textbox', { name: '提示词' });
    const range = document.createRange();
    range.setStart(box.firstChild!, 0);
    range.setEnd(box, box.childNodes.length);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    document.dispatchEvent(new Event('selectionchange'));

    const menu = await screen.findByRole('menu');
    expect(menu).toHaveTextContent('设为默认描述');
  });
  /**
   * 用户报过的坑：默认描述里**含插槽引用**时，那段框不出来 →
   * 「取消「XX」的默认描述」永远点不到（作者想撤销只能重写一遍）。
   *
   * 根因在重绘判据：锚点段里的 token 渲染成**纯文字**、不是胶囊，
   * 判据却把它算进「期望胶囊数」→ 两边永远不等 → 每次都重绘 →
   * 鼠标拖选进行到一半时 DOM 被重建 → 选区塌缩 → 框选菜单不出现。
   *
   * 这条用例按**真实操作顺序**走：先指派一段含引用的文字，再框选它想取消。
   */
  it('默认描述里含插槽引用时，那段仍能框选 → 「取消」入口可用', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'm',
          prompt: '主图 {{Mixed 1}}，场景 {{Mixed 2}}',
          slots: [
            {
              key: 'image_1', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 1, maxCount: 1, label: '正面图', position: 0,
            },
            {
              key: 'image_2', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 0, maxCount: 1, label: '场景', position: 1,
            },
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    const box = screen.getByRole('textbox', { name: '提示词' });
    // ① 框选「主图 + 正面图胶囊」→ 设为「场景」的默认描述（这段含插槽引用）
    const chip = box.querySelector('[data-token]')!;
    const first = document.createRange();
    first.setStart(box.firstChild!, 0);
    first.setEnd(chip, 1);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(first);
    document.dispatchEvent(new Event('selectionchange'));
    const menu1 = await screen.findByRole('menu');
    await user.click(within(menu1).getByRole('menuitem', { name: /场景/ }));

    // ② 重新框选那段 → 菜单里必须出现「取消」
    const span = screen.getByRole('textbox', { name: '提示词' }).querySelector('[data-anchor]')!;
    expect(span).not.toBeNull();
    const again = document.createRange();
    again.selectNodeContents(span);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(again);
    document.dispatchEvent(new Event('selectionchange'));

    const menu2 = await screen.findByRole('menu');
    expect(menu2).toHaveTextContent('取消');
  });
  /**
   * 选区终点落在**胶囊元素**上时，选出的文字必须包含**整个 token**。
   *
   * 胶囊是一整枚（data-token = {{Mixed N}}，长度 10），显示名只有 3 个字。
   * 边界换算按显示名算的话，「主图 {{Mixed 1}}」会被切成「主图 {{M」+「ixed 1}}」——
   * 一半进默认描述、一半留在正文，作者看到的是一句莫名其妙的话。
   */
  it('框选终点落在胶囊上 → 选出的整段文字完整（含整个 token）', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'm',
          prompt: '主图 {{Mixed 1}}，场景 {{Mixed 2}}',
          slots: [
            {
              key: 'image_1', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 1, maxCount: 1, label: '正面图', position: 0,
            },
            {
              key: 'image_2', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 0, maxCount: 1, label: '场景', position: 1,
            },
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    const box = screen.getByRole('textbox', { name: '提示词' });
    const chip = box.querySelector('[data-token]')!;
    const range = document.createRange();
    range.setStart(box.firstChild!, 0);
    range.setEnd(chip, 1);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    document.dispatchEvent(new Event('selectionchange'));

    const menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', { name: /场景/ }));

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    const sent = mutations.save.mock.calls[0][0];
    expect(sent.slots?.find((item) => item.label === '场景')?.emptyText).toBe('主图 {{Mixed 1}}');
  });

  /** 端到端钉住刚修的「重新框选同一段」：组件里曾因函数同名自递归 +
      偏移整段平移，把正文切碎。纯函数测试抓不到接线错误。 */
  /** 指派可逆：取消后锚点没了、文字留在正文，槽位的 emptyText 也清空。 */
  it('取消默认描述：摘掉高亮但保留正文，emptyText 清空', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({
      draft: {
        key: 'spec-1', name: '商品图模板', model: 'm',
        prompt: '前缀 ⟦e:image_1⟧雪原⟦/e⟧ 后缀',
        slots: [{
          key: 'image_1', type: 'image', position: 0, label: '场景',
          minCount: 0, maxCount: 1, emptyText: '雪原',
        }],
      },
    })]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));
    const box = screen.getByRole('textbox', {name: '提示词'});
    const span = box.querySelector('[data-anchor="image_1"]')!;
    const range = document.createRange();
    range.selectNodeContents(span.firstChild!);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    document.dispatchEvent(new Event('selectionchange'));

    const menu = await screen.findByRole('menu');
    await user.click(within(menu).getByRole('menuitem', {name: /取消.*场景.*默认描述/}));

    expect(box.querySelector('[data-anchor]')).toBeNull();
    expect(box.textContent?.replaceAll('\u200b', '')).toBe('前缀 雪原 后缀');
    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    expect(mutations.save.mock.calls[0][0].slots?.[0].emptyText).toBe('');
  });

  it('对同一槽位重新指派：正文不碎，描述不变', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: '前缀：⟦e:image_1⟧雪原⟦/e⟧后缀',
          slots: [
            {
              key: 'image_1', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 0, maxCount: 1, label: '场景', emptyText: '雪原', position: 0,
            },
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    const box = screen.getByRole('textbox', { name: '提示词' });
    const span = box.querySelector('[data-anchor="image_1"]')!;
    expect(span.textContent).toBe('雪原');

    const range = document.createRange();
    range.selectNodeContents(span.firstChild!);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    document.dispatchEvent(new Event('selectionchange'));

    const menu = await screen.findByRole('menu');
    /* 菜单里「指派给场景」和「取消场景的默认描述」都含「场景」——
       这里要的是指派项（第一项）。 */
    await user.click(within(menu).getAllByRole('menuitem', { name: /场景/ })[0]);

    expect(box.textContent?.replaceAll('\u200b', '')).toBe('前缀：雪原后缀');
    expect(box.querySelector('[data-anchor="image_1"]')?.textContent).toBe('雪原');

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));
    expect(mutations.save.mock.calls[0][0].prompt).toBe('前缀：{{Mixed 1}}后缀');
    expect(mutations.save.mock.calls[0][0].slots?.[0].emptyText).toBe('雪原');
  });

  it('老模板的 emptyText 没有锚点：打开再保存也不会被清空', async () => {
    const user = userEvent.setup();
    renderWorkspace([
      specOf({
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: '将一只猫放入场景这个场景： {{Mixed 1}}',
          slots: [
            {
              key: 'image_1', type: 'image', binding: 'user', refMode: 'mixed',
              minCount: 0, maxCount: 1, label: '场景', emptyText: '一望无际的雪原',
              filledText: '参考场景 {{Mixed 1}}', position: 0,
            },
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    // 作者只是打开、什么都没改
    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    const sent = mutations.save.mock.calls[0][0];
    expect(sent.slots?.[0].emptyText).toBe('一望无际的雪原');
    // 载入时被还原成高亮段，提交时又变回引用 —— 正文逐字不变。
    expect(sent.prompt).toBe('将一只猫放入场景这个场景： {{Mixed 1}}');
  });
});

/**
 * 离开编辑页时的未保存保护。
 *
 * 三个出口都要挡：站内切页面（路由）、关标签（beforeunload）、
 * 点左上角「返回模板列表」。只挡一个等于没挡 —— 用户从另一个出口走掉，
 * 改的东西一样白费。
 */
describe('模板封装 · 未保存就离开', () => {
  const enterEditor = async (rows = [specOf({ status: 'draft' })]) => {
    const user = userEvent.setup();
    renderWorkspace(rows);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    return user;
  };

  it('没改过就直接走，不弹确认', async () => {
    const user = await enterEditor();

    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    expect(screen.queryByRole('dialog', { name: '还有未保存的修改' })).not.toBeInTheDocument();
    // 回到列表了
    expect(screen.getByRole('button', { name: '新建模板' })).toBeInTheDocument();
  });

  it('只改了容器名也要算「有未保存改动」', async () => {
    /* 容器名进了草稿指纹。漏进去的表现是：作者改完名字点返回，
       页面一句不问就走 —— 名字丢了，而「刚刚改过」的画面还在眼前。

       **必须打开一份已经有两个容器的草稿**：从空模板加容器的话，加槽位
       本身就把指纹改掉了，改不改名都会 dirty，这条用例谁来写都是绿的。 */
    const user = await enterEditor([
      specOf({
        status: 'draft',
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: '{{Mixed 1}} 与 {{Mixed 2}}',
          slots: [
            {key: 'image_1', type: 'image', group: 'g1', position: 0, label: '正面图'},
            {key: 'image_2', type: 'image', group: 'g1', position: 1, label: '三视图'},
          ],
          groups: [{key: 'g1', label: '封装槽位1'}],
        },
      }),
    ]);

    const name = screen.getByLabelText('封装名称');
    await user.clear(name);
    await user.type(name, '三视图套图');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    expect(screen.getByRole('dialog', { name: '还有未保存的修改' })).toBeInTheDocument();
  });

  it('改过名字再点返回：先问一声，不直接丢掉', async () => {
    const user = await enterEditor();

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    expect(screen.getByRole('dialog', { name: '还有未保存的修改' })).toBeInTheDocument();
    // 还留在编辑页 —— 确认之前一个字都不该丢
    expect(screen.getByDisplayValue('改过的名字')).toBeInTheDocument();
  });

  it('三个出口都给了：保存并发布 / 保存草稿 / 直接离开', async () => {
    const user = await enterEditor();

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    const dialog = screen.getByRole('dialog', { name: '还有未保存的修改' });
    expect(within(dialog).getByRole('button', { name: '保存并发布' })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: '保存草稿后离开' })).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: '不保存，直接离开' }),
    ).toBeInTheDocument();
  });

  it('选「留在这页」就真的留下，改动还在', async () => {
    const user = await enterEditor();

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));
    await user.click(screen.getByRole('button', { name: '留在这一页' }));

    expect(screen.queryByRole('dialog', { name: '还有未保存的修改' })).not.toBeInTheDocument();
    expect(screen.getByDisplayValue('改过的名字')).toBeInTheDocument();
  });

  it('选「不保存，直接离开」才回列表', async () => {
    const user = await enterEditor();

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));
    await user.click(screen.getByRole('button', { name: '不保存，直接离开' }));

    expect(screen.getByRole('button', { name: '新建模板' })).toBeInTheDocument();
  });

  it('「保存草稿后离开」会真的发保存请求，然后才走', async () => {
    const user = await enterEditor();

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿后离开' }));

    expect(mutations.save).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.getByRole('button', { name: '新建模板' })).toBeInTheDocument());
  });

  it('保存失败就**不走**：内容还在，错误贴在吸顶栏', async () => {
    const user = await enterEditor();

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    mutations.save.mockRejectedValueOnce(new Error('后端拒了'));
    await user.click(screen.getByRole('button', { name: '保存草稿后离开' }));

    expect(await screen.findByText('后端拒了')).toBeInTheDocument();
    // 还在编辑页，改的名字还在
    expect(screen.getByDisplayValue('改过的名字')).toBeInTheDocument();
  });

  /* 用户报的正是这条：「切换其他页面」时也没提示。
     走的是另一条路（react-router 的 `useBlocker`），只挡返回按钮挡不住它。 */
  it('改过内容后切到别的页面：拦下来并问一声', async () => {
    const user = userEvent.setup();
    const { router } = renderWorkspace([specOf({ status: 'draft' })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');

    void router.navigate('/elsewhere');

    await waitFor(() => {
      expect(screen.getByRole('dialog', { name: '还有未保存的修改' })).toBeInTheDocument();
    });
    // 没跳走
    expect(screen.queryByText('别的页面')).not.toBeInTheDocument();
  });

  /* 关标签 / 刷新只能给浏览器原生提示（文案不可自定义），
     但必须真的挂上监听 —— 否则「切页面有提示、关标签没有」，
     用户会以为已经安全了。 */
  it('有未保存改动时挂上 beforeunload，没改动时不挂', async () => {
    const user = await enterEditor();

    const beforeUnload = () => new Event('beforeunload', { cancelable: true });

    // 刚进编辑页、什么都没改：不该拦
    let event = beforeUnload();
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(false);

    const name = screen.getByDisplayValue('商品图模板');
    await user.clear(name);
    await user.type(name, '改过的名字');

    event = beforeUnload();
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
  });

  /* 「点着玩、什么都没改」的典型路径：把绑定切到「已固定」再切回来。
     `SlotCard` 切回「用户填」时会写 `assetId: null`，而 `blankSlot()` 不带
     这个键 —— 比 JSON 形状就会永远判成「有改动」，明明一个字都没改。 */
  it('切到「已固定」再切回「用户填」：内容没变，不该弹确认', async () => {
    const user = await enterEditor();

    await user.click(screen.getByRole('button', { name: '已固定' }));
    await user.click(screen.getByRole('button', { name: '用户填' }));
    await user.click(screen.getByRole('button', { name: '返回模板列表' }));

    expect(screen.queryByRole('dialog', { name: '还有未保存的修改' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '新建模板' })).toBeInTheDocument();
  });
});

/**
 * 案例入口按权限收敛。
 *
 * 上传 / 选图 / 选视频三个入口都会改案例池，后端一律要 `library:case:write`。
 * 界面不收敛的话，没权限的人点一次吃一次 403 —— 「有这个按钮但按了必失败」
 * 比没有按钮更糟。
 */
describe('模板封装 · 案例入口按权限收敛', () => {
  const enterEditor = async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    return user;
  };

  it('有 library:case:write 才摆「设置案例」', async () => {
    canState.caseWrite = true;
    await enterEditor();
    expect(screen.getByRole('button', { name: /设置案例/ })).toBeInTheDocument();
  });

  it('没有 library:case:write 就不出现', async () => {
    canState.caseWrite = false;
    await enterEditor();
    expect(screen.queryByRole('button', { name: /设置案例/ })).not.toBeInTheDocument();
  });
});

/**
 * 封装容器：一次选包、多格一起填。
 *
 * 作者的口径是「封装也是一种槽位，可以在它内部放别的槽位」。界面上要能看到
 * 一个框 + 里面几行；而模板库那边只有**一个**选包入口（这条在模板库的用例里守）。
 */
describe('模板封装 · 加封装容器', () => {
  it('加封装 → 一个容器 + 两个图片子槽位', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    await user.click(screen.getByRole('button', { name: /加槽位/ }));
    await user.click(screen.getByRole('menuitem', { name: /封装/ }));

    /* 容器标题现在是一个**可改名**的输入框（以前是写死的「封装槽位」），
       所以按无障碍名找，不按文本找 —— 按文本找会随默认名一起变。 */
    const header = screen.getByLabelText('封装名称');
    const box = header.closest('div.rounded-xl');
    expect(box).not.toBeNull();
    // 新建时就把默认名**写进草稿**（不是等作者改一次才显示）：按段序「封装槽位1」
    expect(header).toHaveValue('封装槽位1');
    // 默认两个子槽位（左图/右图这类一对是最常见的用法）
    expect(
      within(box as HTMLElement).getAllByRole('button', { name: '展开更多设置' }),
    ).toHaveLength(2);
  });

  /* 名字是**作者可见的数据**，要能存下来（模板库那边按它显示）。
     只改界面文案、不把它放进提交体，作者改完保存后以为生效了，回到列表还是
     原来的名字 —— 这类「改了但没存」只有靠断言提交体才抓得到。 */
  it('容器名可改，改名随草稿一起提交', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    await user.click(screen.getByRole('button', { name: /加槽位/ }));
    await user.click(screen.getByRole('menuitem', { name: /封装/ }));

    const name = screen.getByLabelText('封装名称');
    await user.clear(name);
    await user.type(name, '三视图套图');

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    const sent = mutations.save.mock.calls[0][0];
    expect(sent.groups).toEqual([{ key: 'g1', label: '三视图套图' }]);
    // 名字要挂在成员上（组内相邻），否则发布时它写不进任何一行
    expect((sent.slots ?? []).filter(slot => slot.group === 'g1')).toHaveLength(2);
  });

  it('删掉整个容器时，名字一起清掉', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));

    await user.click(screen.getByRole('button', { name: /加槽位/ }));
    await user.click(screen.getByRole('menuitem', { name: /封装/ }));
    await user.click(
      screen.getByRole('button', { name: '删除整个封装槽位（连同里面的槽位）' }),
    );

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', { name: '保存草稿' }));

    /* 容器没了，名字不能还留在 `groups` 里：发布时它写不进快照（没有成员行），
       但草稿指纹会因此与后端不一致 —— 下次保存会平白多一次修订。 */
    expect(mutations.save.mock.calls[0][0].groups).toEqual([]);
  });
});

/**
 * 拖动可以穿过封装的边界。
 *
 * 以前跨容器拖动是**直接 return** 的（怕破坏「成员必须相邻」这条不变量）。
 * 代价是「把外层这一格放进封装」和「把封装里这一格拿出来」都没有手势 ——
 * 只能删掉重建，而删掉会连带清掉提示词里对它的引用。
 *
 * 相邻性其实由落点规则自己保证：**插到谁旁边，就归谁的组**。所以两个方向
 * 是同一个动作的两侧，不需要两套手势。
 */
describe('模板封装 · 拖动槽位进出封装', () => {
  const imageSlot = (key: string, label: string, extra: Record<string, unknown> = {}) => ({
    key,
    type: 'image' as const,
    binding: 'user' as const,
    minCount: 1,
    maxCount: 1,
    label,
    ...extra,
  });

  const baseDraft = (): TemplateSpecIn => ({
    key: 'spec-1',
    name: '商品图模板',
    model: 'bailian-wan3-prime-replacement',
    prompt: '把{{Mixed 1}}和{{Mixed 2}}左右拼接为一张图',
    slots: [
      imageSlot('left', '左图', {group: 'g1', position: 0}),
      imageSlot('right', '右图', {group: 'g1', position: 1}),
      imageSlot('loose', '补充图', {position: 2}),
      imageSlot('extra', '第五张', {position: 3}),
    ],
  });

  /**
   * jsdom 里所有元素的 `getBoundingClientRect()` 都是 0 —— 半区判定会永远落到
   * 「后面」，`before` 那条路根本走不到。给目标行造一个 40px 高、从 0 开始的
   * 真实框，拖动才有上半 / 下半之分。
   */
  function rowOf(key: string) {
    const row = document.querySelector(`[data-slot-key="${key}"]`);
    if (!row) throw new Error(`找不到槽位 ${key} 的行`);
    vi.spyOn(row, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      bottom: 40,
      height: 40,
      left: 0,
      right: 100,
      width: 100,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    } as DOMRect);
    return row;
  }

  function handleOf(key: string) {
    const handle = document.querySelector(
      `[data-slot-key="${key}"] [draggable="true"]`,
    );
    if (!handle) throw new Error(`找不到槽位 ${key} 的拖动手柄`);
    return handle;
  }

  /**
   * jsdom 里**没有 `DragEvent`**，`fireEvent.dragOver(el, {clientY})` 会退化成
   * 一个普通 `Event`，`clientY` 是 undefined —— 半区判定于是永远落到「后面」，
   * 上半区那条路根本走不到（第一版用例就是这么假绿的）。自己造 `MouseEvent`，
   * 坐标才带得进去。
   */
  function fireDrag(el: Element, type: 'dragover' | 'drop', clientY: number) {
    fireEvent(el, new MouseEvent(type, {bubbles: true, cancelable: true, clientY}));
  }

  /** 给封装框造一个 200px 高的真实框（jsdom 里全是 0，上下半判定会失效）。 */
  function boxOf(group: string) {
    const box = document.querySelector(`[data-slot-group="${group}"]`);
    if (!box) throw new Error(`找不到封装 ${group}`);
    vi.spyOn(box, 'getBoundingClientRect').mockReturnValue({
      top: 0, bottom: 200, height: 200, left: 0, right: 300, width: 300, x: 0, y: 0,
      toJSON: () => ({}),
    } as DOMRect);
    return box;
  }

  /** 拖 `from` 到封装框的**空白处**：`top` = 标题栏，`bottom` = 底部按钮那一圈。 */
  function dragToBox(from: string, group: string, half: 'top' | 'bottom') {
    fireEvent.dragStart(handleOf(from));
    const box = boxOf(group);
    const clientY = half === 'top' ? 20 : 180;
    fireDrag(box, 'dragover', clientY);
    fireDrag(box, 'drop', clientY);
  }

  /** 拖 `from` 到 `to` 这一行的上半 / 下半区然后松手。 */
  function drag(from: string, to: string, edge: 'before' | 'after') {
    const clientY = edge === 'before' ? 5 : 35;
    fireEvent.dragStart(handleOf(from));
    const row = rowOf(to);
    fireDrag(row, 'dragover', clientY);
    fireDrag(row, 'drop', clientY);
  }

  async function enter(draft: TemplateSpecIn = baseDraft()) {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'draft', draft})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));
    mutations.save.mockClear();
    return user;
  }

  async function saveDraft(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    return mutations.save.mock.calls[0][0] as TemplateSpecIn;
  }

  it('把外层槽位拖进封装：归到那个组、来源改成封装包', async () => {
    const user = await enter();

    // 「第五张」拖到「右图」上半区 → 插到右图前面，成为容器成员
    drag('extra', 'right', 'before');
    const sent = await saveDraft(user);

    expect(sent.slots!.map(slot => slot.key)).toEqual(['left', 'extra', 'right', 'loose']);
    const moved = sent.slots!.find(slot => slot.key === 'extra')!;
    // 归属改成容器 = 模板库那一格从「列散图」变成「列包」，不需要另一个字段
    expect(moved.group).toBe('g1');
  });

  it('把封装里的槽位拖出来：组清空，来源保留', async () => {
    const user = await enter();

    // 「左图」拖到「补充图」上半区 → 落在容器外面
    drag('left', 'loose', 'before');
    const sent = await saveDraft(user);

    expect(sent.slots!.map(slot => slot.key)).toEqual(['right', 'left', 'loose', 'extra']);
    const moved = sent.slots!.find(slot => slot.key === 'left')!;
    expect(moved.group ?? '').toBe('');
    // 出容器 = 回到「从候选素材里挑」，这也是判据本身，没有第二个字段要跟着改
    expect(moved.key).toBe('left');
  });

  it('容器内换序不动归属：还是那个组（也就是还从包取）', async () => {
    const user = await enter();

    // 「左图」拖到「右图」下半区 —— 同一个容器里换个位置
    drag('left', 'right', 'after');
    const sent = await saveDraft(user);

    expect(sent.slots!.map(slot => slot.key)).toEqual(['right', 'left', 'loose', 'extra']);
    const moved = sent.slots!.find(slot => slot.key === 'left')!;
    expect(moved.group).toBe('g1');
  });

  it('拖到封装框的底部按钮那一圈 ＝ 追加到容器末尾', async () => {
    const user = await enter();

    /* 行自己会 `stopPropagation`，所以能落到框上的只有「框的空白处」——
       两头：标题栏和底部。底部这一带没有精确位置可言，语义就是「丢进这个
       封装」（落最后一个成员后面）。 */
    fireEvent.dragStart(handleOf('extra'));
    const box = boxOf('g1');
    fireDrag(box, 'dragover', 180);
    expect(box.className).toContain('ring-2');
    fireDrag(box, 'drop', 180);

    const sent = await saveDraft(user);
    expect(sent.slots!.map(slot => slot.key)).toEqual(['left', 'right', 'extra', 'loose']);
    expect(sent.slots!.find(slot => slot.key === 'extra')!.group).toBe('g1');
  });

  it('拖到封装框的标题栏 ＝ 插到这个封装**前面**（顶层，不进容器）', async () => {
    /* 回归：以前整块框都算「追加到末尾」，容器排第一时「插到它前面」没有任何
       落点 —— 它上面没有行可以让你拖到「某一行的下半区」。 */
    const user = await enter();

    fireEvent.dragStart(handleOf('extra'));
    const box = boxOf('g1');
    fireDrag(box, 'dragover', 20);
    // 拖的过程中画的是**框上方那条线**，不是整框高亮 —— 后者会被读成「放进这个封装」
    expect(document.querySelector('[data-drop-line="before"]')).not.toBeNull();
    expect(box.className).not.toContain('ring-2');
    fireDrag(box, 'drop', 20);

    const sent = await saveDraft(user);

    expect(sent.slots!.map(slot => slot.key)).toEqual(['extra', 'left', 'right', 'loose']);
    // 插在容器前面 ≠ 加入容器
    expect(sent.slots!.find(slot => slot.key === 'extra')!.group ?? '').toBe('');
  });

  it('把容器里的成员拖到标题栏 ＝ 移出到容器前面', async () => {
    const user = await enter();

    dragToBox('left', 'g1', 'top');
    const sent = await saveDraft(user);

    expect(sent.slots!.map(slot => slot.key)).toEqual(['left', 'right', 'loose', 'extra']);
    expect(sent.slots!.find(slot => slot.key === 'left')!.group ?? '').toBe('');
  });

  it('固定槽位拖不进封装（会把钉住的那张静默丢掉）', async () => {
    const draft = baseDraft();
    draft.slots!.push(
      imageSlot('pinned', '固定图', {binding: 'fixed', assetId: 'a-pinned', position: 4}),
    );
    const user = await enter(draft);

    drag('pinned', 'right', 'after');
    // 拦下来并说清出路，而不是拖完再被后端 400
    expect(
      useToastStore.getState().items.some(item => item.message.includes('先改成「用户填」')),
    ).toBe(true);

    // 结构一点没动
    expect(document.querySelector('[data-slot-key="pinned"]')).not.toBeNull();
    expect(document.querySelector('[data-slot-group="g1"]')?.textContent).not.toContain('固定图');
    void user;
  });

  it('文本槽位拖不进封装（不参与编号分发）', async () => {
    const draft = baseDraft();
    draft.slots!.push({
      key: 'copy',
      type: 'text',
      binding: 'user',
      refMode: 'attachment',
      minCount: 0,
      maxCount: 1,
      label: '文案',
      position: 4,
    });
    await enter(draft);

    drag('copy', 'right', 'after');

    expect(
      useToastStore.getState().items.some(item => item.message.includes('只能放图片或视频')),
    ).toBe(true);
    expect(document.querySelector('[data-slot-group="g1"]')?.textContent).not.toContain('文案');
  });

  it('拖动时把「将要插到的位置」画出来（上半 = 前面，下半 = 后面）', async () => {
    await enter();

    fireEvent.dragStart(handleOf('extra'));
    const row = rowOf('right');

    fireDrag(row, 'dragover', 5);
    expect(document.querySelector('[data-drop-line="before"]')).not.toBeNull();
    expect(document.querySelector('[data-drop-line="after"]')).toBeNull();
    // 行自己 stopPropagation：落在一行上不该让整块封装都亮起来
    expect(
      (document.querySelector('[data-slot-group="g1"]') as HTMLElement).className,
    ).not.toContain('ring-2');

    fireDrag(row, 'dragover', 35);
    expect(document.querySelector('[data-drop-line="after"]')).not.toBeNull();
    expect(document.querySelector('[data-drop-line="before"]')).toBeNull();

    // 拖到自己身上不画线：那里没有「插到自己前面」这回事
    fireDrag(rowOf('extra'), 'dragover', 5);
    expect(document.querySelector('[data-drop-line]')).toBeNull();
  });
});

/**
 * 整个封装也能拖。
 *
 * 不止一个封装时，「谁在前」是作者要表达的（模板库按槽位顺序编号，
 * 封装的先后影响 `{{Mixed N}}`）。整块搬而不是逐格拖：成员必须相邻，
 * 一格一格搬中间会出现「容器断成两截」的瞬时状态。
 */
describe('模板封装 · 拖动整个封装', () => {
  const imageSlot = (key: string, label: string, extra: Record<string, unknown> = {}) => ({
    key,
    type: 'image' as const,
    binding: 'user' as const,
    minCount: 1,
    maxCount: 1,
    label,
    ...extra,
  });

  const draft = (): TemplateSpecIn => ({
    key: 'spec-1',
    name: '商品图模板',
    model: 'bailian-wan3-prime-replacement',
    prompt: '把{{Mixed 1}}和{{Mixed 2}}左右拼接为一张图',
    slots: [
      imageSlot('left', '左图', {group: 'g1', position: 0}),
      imageSlot('right', '右图', {group: 'g1', position: 1}),
      imageSlot('loose', '补充图', {position: 2}),
      imageSlot('extra', '第五张', {position: 3}),
    ],
  });

  function rowOf(key: string) {
    const row = document.querySelector(`[data-slot-key="${key}"]`);
    if (!row) throw new Error(`找不到槽位 ${key} 的行`);
    vi.spyOn(row, 'getBoundingClientRect').mockReturnValue({
      top: 0, bottom: 40, height: 40, left: 0, right: 100, width: 100, x: 0, y: 0,
      toJSON: () => ({}),
    } as DOMRect);
    return row;
  }

  function fireDrag(el: Element, type: 'dragover' | 'drop', clientY: number) {
    fireEvent(el, new MouseEvent(type, {bubbles: true, cancelable: true, clientY}));
  }

  /** 拖整个封装：抓框头那个柄。 */
  function dragGroup(group: string, toKey: string, edge: 'before' | 'after') {
    const handle = document.querySelector(`[data-group-handle="${group}"]`)!;
    fireEvent.dragStart(handle);
    const row = rowOf(toKey);
    const clientY = edge === 'before' ? 5 : 35;
    fireDrag(row, 'dragover', clientY);
    fireDrag(row, 'drop', clientY);
  }

  async function enter() {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'draft', draft: draft()})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));
    mutations.save.mockClear();
    return user;
  }

  async function saveDraft(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    return mutations.save.mock.calls[0][0] as TemplateSpecIn;
  }

  it('整段挪到某个槽位后面：成员顺序与归属都不变', async () => {
    const user = await enter();

    // 容器（左图/右图）拖到「补充图」下半区 → 落到它后面
    dragGroup('g1', 'loose', 'after');
    const sent = await saveDraft(user);

    expect(sent.slots!.map(slot => slot.key)).toEqual(['loose', 'left', 'right', 'extra']);
    expect(sent.slots!.filter(slot => slot.group === 'g1').map(slot => slot.key)).toEqual([
      'left',
      'right',
    ]);
  });

  it('拖到自己的成员行上：画的是「段」的边界，不是行内那条缝', async () => {
    /* 容器里的行不接「整个封装」这个落点 —— 它会往外冒泡，由「这一段」处理。
       否则把容器拖到自己某个成员上，高亮会画在成员之间（看起来像要插进去），
       而实际上它本来就在里面。 */
    await enter();

    const handle = document.querySelector('[data-group-handle="g1"]')!;
    fireEvent.dragStart(handle);
    const row = rowOf('right');

    fireDrag(row, 'dragover', 5);
    expect(document.querySelector('[data-drop-scope="group"]')).not.toBeNull();
    expect(document.querySelector('[data-drop-scope="row"]')).toBeNull();
  });

  it('拖动时画的是「段与段之间」那条缝，不是行内位置', async () => {
    await enter();

    const handle = document.querySelector('[data-group-handle="g1"]')!;
    fireEvent.dragStart(handle);
    const row = rowOf('loose');

    fireDrag(row, 'dragover', 5);
    expect(document.querySelector('[data-drop-line="before"]')).not.toBeNull();
    expect(document.querySelector('[data-drop-line="after"]')).toBeNull();
  });
});

describe('模板封装 · 删除前先问一句', () => {
  /* 断言「还没发请求」要看调用次数，所以每个用例从干净的 mock 开始。 */
  beforeEach(() => {
    vi.clearAllMocks();
  });

  /* 删除是**方向不可逆**的动作（虽然能恢复），所以必须有一层确认。
     确认框是页面内的 `ConfirmDialog`：原生 `window.confirm` 样式不受控，
     还会把整页卡住 —— 用户看不清这次到底会发生什么。 */
  it('点「删除」先弹确认框，还没确认就不发请求', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '删除' }));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('移进回收站？');
    expect(dialog).toHaveTextContent('商品图模板');
    expect(mutations.remove).not.toHaveBeenCalled();
  });

  it('取消：什么都不发生', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '删除' }));
    await user.click(await screen.findByRole('button', { name: '取消' }));

    expect(mutations.remove).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('确认：才发删除请求，并给一条成功提示', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft' })]);

    await user.click(cardOf('商品图模板').getByRole('button', { name: '删除' }));
    await user.click(await screen.findByRole('button', { name: '移进回收站' }));

    await waitFor(() => expect(mutations.remove).toHaveBeenCalledWith('spec-1'));
    expect(await screen.findByText('已移进回收站：商品图模板')).toBeInTheDocument();
  });

  it('列表查询失败时展示错误态，而不是显示「还没有模板」', async () => {
    listState.isError = true;
    listState.error = new Error('服务未启动');
    try {
      renderWorkspace([]);
      expect(await screen.findByText('模板列表加载失败')).toBeInTheDocument();
      expect(screen.queryByText('还没有模板')).toBeNull();
    } finally {
      listState.isError = false;
      listState.error = null;
    }
  });
});

/**
 * 固定槽位的素材会**随模板发布给所有人**。
 *
 * 别人复用时是拿**他的身份**再判一次可见性的（后端 `_fills`），而固定槽位在
 * 编译期必须等于作者钉的那一条，复用者没法自己换一张 —— 所以作者挑到一条
 * 只有自己能看的素材时，这个模板一发布对所有人就是坏的，错误还延迟到别人
 * 点「生成」才炸出来。
 *
 * 界面要给出路：把这条素材移进案例池（与「展示案例」同一条路），而不是让
 * 作者在点发布时吃一个 400 却不知道该改哪条。
 */
describe('模板封装 · 固定槽位的素材要能随模板公开', () => {
  const draft = (): TemplateSpecIn => ({
    key: 'spec-1',
    name: '商品图模板',
    model: 'bailian-wan3-prime-replacement',
    prompt: '把{{Mixed 1}}左右拼接为一张图',
    slots: [
      {
        key: 'pinned',
        type: 'image',
        binding: 'fixed',
        minCount: 1,
        maxCount: 1,
        label: '固定图',
        position: 0,
      },
    ],
  });

  beforeEach(() => {
    vi.mocked(libraryApi.setPurpose).mockClear();
    vi.mocked(libraryApi.selection).mockReset();
  });

  /** 文本槽位：正文会在发布时抄进提示词，不该走「随模板公开」那套。 */
  const textDraft = (): TemplateSpecIn => ({
    key: 'spec-text',
    name: '商品图模板',
    model: 'bailian-wan3-prime-replacement',
    prompt: '开头 {{slot:brief}} 结尾',
    slots: [
      {
        key: 'brief',
        type: 'text',
        binding: 'fixed',
        refMode: 'attachment',
        label: '文案',
        position: 0,
      },
    ],
  });

  /** 进编辑器，并把素材选择器里的内容摆好。 */
  async function enter(items: LibraryAssetOut[], specDraft: TemplateSpecIn = draft()) {
    vi.mocked(libraryApi.selection).mockResolvedValue({
      items,
      total: items.length,
      page: 1,
      pageSize: 20,
    });
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft', draft: specDraft })]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    return user;
  }

  const asset = (
    id: string,
    name: string,
    over: Partial<LibraryAssetOut> = {},
  ): LibraryAssetOut => ({
    id,
    name,
    kind: 'image',
    origin: 'upload',
    ownerId: 'u-1',
    visibility: 'personal',
    state: 'active',
    // `createdAt` 在契约里是必填（其余时间戳可以缺省）；漏掉时这里会先
    // 报一个类型错，门禁到不了真正要验的可见性行为。
    createdAt: '2026-11-01T00:00:00Z',
    ...over,
  });

  it('挑到只有自己能看的素材：先问「设为案例」，确认后才钉进槽位', async () => {
    const user = await enter([asset('a-1', '我的图')]);

    await user.click(screen.getByRole('button', { name: '选择素材' }));
    const picker = await screen.findByRole('dialog', { name: '选择固定素材' });
    await user.click(within(picker).getByRole('button', { name: /我的图/ }));

    // 先问一句 —— 这一步会改变素材的可见范围
    expect(screen.getByRole('dialog', { name: '把这条素材设为案例' })).toBeInTheDocument();
    expect(libraryApi.setPurpose).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '确认设为案例' }));
    await waitFor(() => expect(libraryApi.setPurpose).toHaveBeenCalledWith('a-1', 'case'));

    // 钉进槽位了：按钮从「选择素材」变成「更换」
    expect(await screen.findByRole('button', { name: '更换' })).toBeInTheDocument();
  });

  it('挑到案例池里的素材：直接钉进槽位，不多问一句', async () => {
    const user = await enter([asset('a-2', '案例图', { purpose: 'case' })]);

    await user.click(screen.getByRole('button', { name: '选择素材' }));
    const picker = await screen.findByRole('dialog', { name: '选择固定素材' });
    await user.click(within(picker).getByRole('button', { name: /案例图/ }));

    expect(
      screen.queryByRole('dialog', { name: '把这条素材设为案例' }),
    ).not.toBeInTheDocument();
    expect(libraryApi.setPurpose).not.toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: '更换' })).toBeInTheDocument();
  });

  it('挑到团队可见的素材：不用移进案例池，直接钉进槽位', async () => {
    const user = await enter([asset('a-3', '团队图', { visibility: 'team' })]);

    await user.click(screen.getByRole('button', { name: '选择素材' }));
    const picker = await screen.findByRole('dialog', { name: '选择固定素材' });
    await user.click(within(picker).getByRole('button', { name: /团队图/ }));

    expect(
      screen.queryByRole('dialog', { name: '把这条素材设为案例' }),
    ).not.toBeInTheDocument();
    expect(libraryApi.setPurpose).not.toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: '更换' })).toBeInTheDocument();
  });

  it('文本槽位挑私有文案：正文发布时会内联，不问「设为案例」', async () => {
    /* 文本与图/视频的根本区别：正文能抄进提示词。发布后模板里不再有这条
       素材的 id，复用者读不到也无所谓 —— 所以「设为案例」这一步是多余的，
       案例池那一档也不该出现（挑了也不会随模板公开）。 */
    const user = await enter(
      [asset('t-1', '我的文案', { kind: 'text' })],
      textDraft(),
    );

    await user.click(screen.getByRole('button', { name: '选择素材' }));
    const picker = await screen.findByRole('dialog', { name: '选择文本' });
    expect(
      within(picker).queryByRole('button', { name: '案例池' }),
    ).not.toBeInTheDocument();
    await user.click(within(picker).getByRole('button', { name: /我的文案/ }));

    expect(
      screen.queryByRole('dialog', { name: '把这条素材设为案例' }),
    ).not.toBeInTheDocument();
    expect(libraryApi.setPurpose).not.toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: '更换' })).toBeInTheDocument();
  });
});

/**
 * 图片插槽预设：作者配一次名称和「选中时文案」，以后加图片槽位点一下就带出来。
 *
 * 钉的是**整条链路**：配置弹窗写入 localStorage → 关掉后加槽位菜单的二级选项
 * 出现 → 点它建槽位 → 保存草稿的 payload 里名称与文案都在，且文案引用的是
 * 新槽位的 key（不是配置页里那个占位的 `key`）。
 */
describe('模板封装 · 图片插槽预设', () => {
  const enter = async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'draft'})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));
    return user;
  };

  it('配一个预设 → 加槽位点它 → 槽位带出名称与替换后的选中时文案', async () => {
    const user = await enter();

    await user.click(screen.getByRole('button', {name: '图片插槽配置'}));
    const dialog = await screen.findByRole('dialog');
    await user.clear(within(dialog).getAllByLabelText(/名称$/)[0]);
    await user.type(within(dialog).getAllByLabelText(/名称$/)[0], '产品场景');
    await user.clear(within(dialog).getAllByLabelText(/选择素材时文案$/)[0]);
    await user.type(within(dialog).getAllByLabelText(/选择素材时文案$/)[0], '参考产品场景图');
    await user.click(within(dialog).getByRole('button', {name: '完成'}));

    await user.click(screen.getAllByRole('button', {name: /加槽位/})[0]);
    const imageItem = screen.getByRole('menuitem', {name: /^图片/});
    await user.click(imageItem);
    const presetItem = await screen.findByRole('menuitem', {name: '产品场景'});
    await user.click(presetItem);

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    const sent = mutations.save.mock.calls[0][0];
    const slot = sent.slots?.find((item) => item.label === '产品场景');
    expect(slot).toBeDefined();
    expect(slot?.type).toBe('image');
    /* 「选中时文案」只属于可选槽位：必填带文案后端 422。
       这里必须真的设成可选，不然配置出来的预设一保存就被拒。 */
    expect(slot?.minCount).toBe(0);
    expect(slot?.maxCount).toBe(1);
    /* 默认模板没有槽位 → 新槽位是 image_1；文案里的占位符必须已换成它。 */
    expect(slot?.filledText).toBe('参考产品场景图');
  });

  it('文案里带插引用按钮写的占位符时，建出来的槽位引用自己的 key', async () => {
    const user = await enter();

    await user.click(screen.getByRole('button', {name: '图片插槽配置'}));
    const dialog = await screen.findByRole('dialog');
    await user.clear(within(dialog).getAllByLabelText(/名称$/)[0]);
    await user.type(within(dialog).getAllByLabelText(/名称$/)[0], '产品场景');
    const textArea = within(dialog).getAllByLabelText(/选择素材时文案$/)[0];
    await user.clear(textArea);
    await user.type(textArea, '参考');
    await user.click(within(dialog).getAllByRole('button', {name: '插引用（这次选中的图）'})[0]);
    /* 先等 React 把插入提交到 DOM（value 变了），再补后面的普通文字。 */
    await waitFor(() => expect(textArea).toHaveValue('参考{{slot:key}}'), { timeout: 5000 });
    /* 「中的场景」**一次性**写入，不逐字敲。
       逐字输入在慢机上会与 React 的受控更新竞态：每次提交把 DOM 的 value 回退到
       旧 state、光标拨回原处 → 字符倒序（CI 上稳定复现，得到「场景中的」；
       本地 Windows 三次都过）。那是测试环境的时序问题，不是这条用例要验的行为 ——
       它要验的是「占位符插在光标处 + 被规范化成 {{Mixed N}}」，两条断言都还在。 */
    fireEvent.change(textArea, {
      target: { value: `${(textArea as HTMLTextAreaElement).value}中的场景` },
    });
    await user.click(within(dialog).getByRole('button', {name: '完成'}));

    await user.click(screen.getAllByRole('button', {name: /加槽位/})[0]);
    await user.click(screen.getByRole('menuitem', {name: /^图片/}));
    await user.click(await screen.findByRole('menuitem', {name: '产品场景'}));

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    const sent = mutations.save.mock.calls[0][0];
    const slot = sent.slots?.find((item) => item.label === '产品场景');
    /* 提交时 renumberRefs 会把自引用 {{slot:key}} 规范成 {{Mixed N}} ——
       两种写法后端都收（normalize_refs 互转）。这里钉的是「引用到了自己」：
       空模板自带一个 image_1，预设加出来的是 image_2，所以是 Mixed 2。 */
    expect(slot?.key).toBe('image_2');
    expect(slot?.filledText).toBe('参考{{Mixed 2}}中的场景');
  }, 10_000);

  it('「默认图片（不套预设）」加出来仍是空白槽位', async () => {
    const user = await enter();
    await user.click(screen.getAllByRole('button', {name: /加槽位/})[0]);
    await user.click(screen.getByRole('menuitem', {name: /^图片/}));
    await user.click(screen.getByRole('menuitem', {name: '默认图片（不套预设）'}));

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    const slot = mutations.save.mock.calls[0][0].slots?.[0];
    expect(slot?.label).toBe('');
    expect(slot?.filledText).toBe('');
  });

  /** 同一预设插两次：两个槽位都能建出来，但名字自动区分，菜单里不再有两项一样。 */
  it('同一预设重复插入 → 第二个槽位加序号，不再重名', async () => {
    const user = await enter();
    await user.click(screen.getByRole('button', {name: '图片插槽配置'}));
    const dialog = await screen.findByRole('dialog');
    await user.clear(within(dialog).getAllByLabelText(/名称$/)[0]);
    await user.type(within(dialog).getAllByLabelText(/名称$/)[0], '角色');
    await user.click(within(dialog).getByRole('button', {name: '完成'}));

    for (let count = 0; count < 2; count += 1) {
      await user.click(screen.getAllByRole('button', {name: /加槽位/})[0]);
      await user.click(screen.getByRole('menuitem', {name: /^图片/}));
      await user.click(screen.getByRole('menuitem', {name: '角色'}));
    }

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    /* 空白模板自带一个未命名的默认槽位，只看预设加出来的那两个。 */
    const labels = mutations.save.mock.calls[0][0].slots
      ?.map((slot) => slot.label)
      .filter((label) => label);
    expect(labels).toEqual(['角色', '角色 2']);
  });
});


it('保存返回不会覆盖保存期间的新输入', async () => {
  let resolveSave!: (value: TemplateSpecOut) => void;
  mutations.save.mockClear();
  mutations.save.mockImplementationOnce(
    () =>
      new Promise<TemplateSpecOut>(resolve => {
        resolveSave = resolve;
      }),
  );
  const user = userEvent.setup();
  renderWorkspace([
    specOf({
      draft: {
        key: 'spec-1',
        name: '商品图模板',
        model: 'libtv-wan3-replacement',
        prompt: '原文',
        slots: [],
      },
    }),
  ]);
  await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
  const box = screen.getByRole('textbox', { name: '提示词' });

  await user.click(box);
  await user.paste('A');
  await user.click(screen.getByRole('button', { name: '保存草稿' }));

  // 请求在途时继续输入。
  await user.click(box);
  await user.paste('B');
  const local = box.textContent;

  resolveSave(
    specOf({
      revision: 2,
      draft: {
        key: 'spec-1',
        name: '商品图模板',
        model: 'libtv-wan3-replacement',
        prompt: '原文A',
        slots: [],
      },
    }),
  );

  await screen.findByText(/已保存（第 2 次修订）/);
  expect(box.textContent).toBe(local);
});


it('保存并发布使用提交形态判缺兜底，且不会先发保存请求', async () => {
  const user = userEvent.setup();
  mutations.save.mockClear();
  mutations.publish.mockClear();
  renderWorkspace([
    specOf({
      draft: {
        key: 'spec-1',
        name: '商品图模板',
        model: 'libtv-wan3-replacement',
        prompt: '⟦e:image_1⟧雪原⟦/e⟧',
        slots: [
          {
            key: 'image_1',
            type: 'image',
            binding: 'user',
            refMode: 'mixed',
            minCount: 0,
            maxCount: 1,
            label: '主图',
            position: 0,
            tagIds: ['tag-1'],
          },
        ],
      },
    }),
  ]);
  await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
  await user.click(screen.getByRole('button', { name: '保存并发布' }));

  expect(await screen.findByText(/未选时文案/)).toBeInTheDocument();
  expect(mutations.save).not.toHaveBeenCalled();
  expect(mutations.publish).not.toHaveBeenCalled();
});


describe('模板封装 · 保存撞上 revision 冲突', () => {
  it('拉最新 revision 后用本地内容重发一次，不丢屏幕上的修改', async () => {
    const { ApiError } = await import('@/shared/api/types');
    const user = userEvent.setup();
    mutations.save.mockReset();
    mutations.save
      .mockRejectedValueOnce(
        new ApiError('草稿已被更新', 40911, {reason: 'state_changed'}),
      )
      .mockResolvedValueOnce({key: 'spec-1', revision: 8});

    renderWorkspace([
      specOf({
        status: 'draft',
        draft: {
          key: 'spec-1',
          name: '商品图模板',
          model: 'libtv-wan3-replacement',
          prompt: 'A {{Mixed 1}}',
          slots: [
            {key: 'image_1', type: 'image', position: 0, label: '主图', minCount: 1, maxCount: 1},
          ],
        },
      }),
    ]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));
    await user.click(screen.getByRole('button', {name: '保存草稿'}));

    await waitFor(() => expect(mutations.save).toHaveBeenCalledTimes(2));
    expect(mutations.refreshRevision).toHaveBeenCalledWith('spec-1');
  });
});

describe('模板封装 · 参考视频单段上限', () => {
  const FLASH_MODEL: ModelSpec = {
    id: 'libtv-seedance-2.5-flash',
    label: 'LibTV · Seedance 2.5 Flash',
    capability: 'video',
    provider: 'libtv',
    paramSchema: {},
    isDefault: true,
    maxReferences: 5,
    referenceLimits: {
      video: { maxCount: 5, minSeconds: 1, maxSeconds: 30, maxTotalSeconds: 30 },
    },
  };
  const WAN_MODEL: ModelSpec = {
    id: 'libtv-wan3.0',
    label: 'LibTV · Wan 3.0',
    capability: 'video',
    provider: 'libtv',
    paramSchema: {},
    isDefault: false,
    maxReferences: 5,
  };

  const videoDraft = (extra: Partial<TemplateSpecIn> = {}): TemplateSpecIn => ({
    key: 'spec-video',
    name: '商品图模板',
    model: FLASH_MODEL.id,
    prompt: '原片 {{slot:source}}',
    slots: [
      {
        key: 'source',
        type: 'video',
        binding: 'fixed',
        minCount: 1,
        maxCount: 1,
        label: '参考视频',
        position: 0,
      },
    ],
    ...extra,
  });

  const videoAsset = (
    id: string,
    name: string,
    durationSec: number,
  ): LibraryAssetOut => ({
    id,
    name,
    kind: 'video',
    origin: 'upload',
    ownerId: 'u-1',
    visibility: 'team',
    state: 'active',
    createdAt: '2026-11-01T00:00:00Z',
    durationSec,
  });

  async function openPicker(
    models: ModelSpec[],
    specDraft: TemplateSpecIn,
    items: LibraryAssetOut[],
  ) {
    modelsState.current = models;
    vi.mocked(libraryApi.selection).mockReset();
    vi.mocked(libraryApi.selection).mockResolvedValue({
      items,
      total: items.length,
      page: 1,
      pageSize: 20,
    });
    const user = userEvent.setup();
    renderWorkspace([specOf({ status: 'draft', draft: specDraft })]);
    await user.click(cardOf('商品图模板').getByRole('button', { name: '编辑' }));
    await user.click(screen.getByRole('button', { name: '选择素材' }));
    const picker = await screen.findByRole('dialog', { name: '选择固定素材' });
    return { user, picker };
  }

  it('按当前模型的参考时长禁用超限视频固定素材', async () => {
    await openPicker(
      [FLASH_MODEL],
      videoDraft(),
      [
        videoAsset('v21', '21.55秒.mp4', 21.55),
        videoAsset('v31', '31秒.mp4', 31),
      ],
    );

    expect(
      screen.getByText(/参考视频单段不超过 30 秒，超出的素材不可选/),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /31秒\.mp4/ })).toBeDisabled();
    expect(
      screen.getByRole('button', { name: /21\.55秒\.mp4/ }),
    ).toBeEnabled();
  });

  it('允许模型清单取最严：Flash 30s + Wan 15s → 15s', async () => {
    await openPicker(
      [FLASH_MODEL, WAN_MODEL],
      videoDraft({ allowedModels: [WAN_MODEL.id] }),
      [videoAsset('v21', '21.55秒.mp4', 21.55)],
    );

    expect(
      screen.getByText(/参考视频单段不超过 15 秒，超出的素材不可选/),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /21\.55秒\.mp4/ })).toBeDisabled();
  });
});


describe('模板封装 · 帧替换（截帧换元素）', () => {
  const IMAGE_MODEL: ModelSpec = {
    id: 'agnes-image-2.5-flash',
    label: 'Agnes · Image 2.5 Flash',
    capability: 'image',
    provider: 'agnes',
    paramSchema: {},
    isDefault: true,
  };

  const baseDraft = (): TemplateSpecIn => ({
    key: 'spec-1',
    name: '商品图模板',
    description: '',
    model: 'libtv-wan3-replacement',
    allowedModels: [],
    params: {},
    prompt: '原片 {{Mixed 1}} 与 {{Mixed 2}}',
    slots: [
      {
        key: 'source',
        type: 'video',
        binding: 'fixed',
        assetId: 'v-1',
        label: '原片',
        position: 0,
      },
      {
        key: 'hero',
        type: 'image',
        binding: 'user',
        refMode: 'mixed',
        minCount: 0,
        maxCount: 1,
        label: '主图',
        emptyText: '默认主图',
        position: 1,
      },
    ],
    groups: [],
    attributes: {},
    frameCandidateCount: 3,
    frameImageModel: '',
  });

  const enterFrameEditor = async (specDraft: TemplateSpecIn) => {
    modelsState.current = [IMAGE_MODEL];
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'draft', draft: specDraft})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));
    return user;
  };

  it('从固定视频槽打开弹窗，保存后草稿出现帧槽、目标槽必填、模板字段与摘要', async () => {
    const user = await enterFrameEditor(baseDraft());
    await user.click(screen.getByRole('button', {name: '截帧换元素…'}));
    expect(screen.getByRole('dialog', {name: '截帧换元素'})).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '首帧'}));
    await screen.findByText('1 / 3 帧');
    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    await user.click(screen.getByRole('checkbox', {name: '主图'}));
    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    await user.type(screen.getByLabelText('第 1 帧提示词'), '换成海边');
    const candidateInput = screen.getByLabelText('候选数');
    await user.clear(candidateInput);
    await user.type(candidateInput, '4');
    await user.click(screen.getByRole('button', {name: '保存'}));

    await waitFor(() =>
      expect(screen.queryByRole('dialog', {name: '截帧换元素'})).not.toBeInTheDocument(),
    );
    // 帧槽卡片 + 摘要
    expect(screen.getAllByText('帧替换').length).toBeGreaterThan(0);
    expect(screen.getByTestId('frame-config-summary')).toHaveTextContent('1 帧');
    expect(screen.getByTestId('frame-config-summary')).toHaveTextContent('候选数 4');
    expect(screen.getByTestId('frame-config-summary')).toHaveTextContent(
      'Agnes · Image 2.5 Flash',
    );

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    expect(mutations.save).toHaveBeenCalledTimes(1);
    const sent = mutations.save.mock.calls[0][0];
    const frameSlot = sent.slots?.find(slot => slot.key === 'frame_1');
    expect(frameSlot).toMatchObject({
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
      minCount: 1,
      maxCount: 1,
      frame: {
        videoSlotKey: 'source',
        timeSec: 0,
        targetSlotKeys: ['hero'],
        prompt: '换成海边',
      },
    });
    expect(frameSlot?.tagIds ?? []).toEqual([]);
    const target = sent.slots?.find(slot => slot.key === 'hero');
    expect(target).toMatchObject({minCount: 1, maxCount: 1, emptyText: ''});
    expect(sent.frameCandidateCount).toBe(4);
    expect(sent.frameImageModel).toBe('agnes-image-2.5-flash');
  });

  it('清空帧后 prompt 引用被清理，目标槽保持必填', async () => {
    const existing: TemplateSpecIn = {
      ...baseDraft(),
      prompt: '原片 {{Mixed 1}} 与 {{Mixed 2}} 和帧 {{Mixed 3}}',
      slots: [
        {
          key: 'source',
          type: 'video',
          binding: 'fixed',
          assetId: 'v-1',
          label: '原片',
          position: 0,
        },
        {
          key: 'hero',
          type: 'image',
          binding: 'user',
          refMode: 'mixed',
          minCount: 1,
          maxCount: 1,
          label: '主图',
          position: 1,
        },
        {
          key: 'frame_1',
          type: 'image',
          binding: 'user',
          refMode: 'mixed',
          minCount: 1,
          maxCount: 1,
          label: '帧替换',
          tagIds: [],
          position: 2,
          frame: {videoSlotKey: 'source', timeSec: 1, targetSlotKeys: ['hero'], prompt: '旧帧'},
        },
      ],
      frameCandidateCount: 3,
      frameImageModel: 'agnes-image-2.5-flash',
    };
    const user = await enterFrameEditor(existing);
    await user.click(screen.getByRole('button', {name: '截帧换元素…'}));
    await user.click(screen.getByRole('button', {name: '删除第 1 帧'}));
    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(screen.getByRole('dialog', {name: '清空帧替换配置？'})).toBeInTheDocument();
    await user.click(screen.getByRole('button', {name: '清空并保存'}));

    mutations.save.mockClear();
    await user.click(screen.getByRole('button', {name: '保存草稿'}));
    const sent = mutations.save.mock.calls[0][0];
    expect(sent.slots?.some(slot => slot.frame)).toBe(false);
    const hero = sent.slots?.find(slot => slot.key === 'hero');
    expect(hero).toMatchObject({minCount: 1, maxCount: 1});
    expect(sent.prompt).not.toContain('Mixed 3');
    expect(sent.prompt).not.toContain('frame_1');
  });

  it('发布被后端 gate 拦截时展示错误文案（沿用现有错误区）', async () => {
    const clean: TemplateSpecIn = {
      ...baseDraft(),
      prompt: '原片 {{Mixed 1}}',
      slots: [baseDraft().slots![0]],
    };
    const user = await enterFrameEditor(clean);
    mutations.save.mockResolvedValueOnce({key: 'spec-1', revision: 2});
    mutations.publish.mockRejectedValueOnce(
      new Error('含帧插槽的模板只能使用视频模型：doubao-image'),
    );
    await user.click(screen.getByRole('button', {name: '保存并发布'}));

    expect(
      await screen.findByText('含帧插槽的模板只能使用视频模型：doubao-image'),
    ).toBeInTheDocument();
  });
});

describe('模板封装 · 深链自动打开（?key=）', () => {
  it('带 ?key= 进入时自动打开对应模板的编辑态，并把参数从地址栏去掉', async () => {
    const item = specOf({
      key: 'spec-deep',
      name: '拆解封装模板',
      status: 'draft',
      draft: {
        key: 'spec-deep',
        name: '拆解封装模板',
        description: '',
        model: 'libtv-wan3',
        params: {},
        prompt: '【总体描述】自动打开的提示词',
        slots: [],
      },
    });
    renderWorkspace([item], '/?key=spec-deep');

    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: '提示词' })).toHaveTextContent(
        '自动打开的提示词',
      );
    });
  });

  it('?key= 找不到对应模板时给出说明，不进入编辑态', async () => {
    renderWorkspace([specOf({ key: 'spec-1', name: '别的模板' })], '/?key=missing-key');

    expect(
      await screen.findByText(/找不到要打开的模板（missing-key）/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: '提示词' })).not.toBeInTheDocument();
  });
});

describe('模板封装 · 列表筛选（名称 / 状态 / 排序 / 时间范围）', () => {
  it('按名称筛选：输入的关键词进 useSpecs 的 keyword', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf()]);

    await user.type(screen.getByLabelText('搜索模板'), '商品');

    expect(specListCalls.at(-1)?.options.keyword).toBe('商品');
  });

  it('状态筛选：选中的状态作为 useSpecs 的 status 参数', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf()]);

    const select = screen.getByLabelText('模板状态');
    expect(select).toHaveValue('');
    await user.selectOptions(select, 'testing');
    expect(specListCalls.at(-1)?.status).toBe('testing');
    await user.selectOptions(select, 'disabled');
    expect(specListCalls.at(-1)?.status).toBe('disabled');
  });

  it('排序与日期字段：选择结果进 options（默认 -updatedAt / updatedAt）', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf()]);
    expect(specListCalls.at(-1)?.options.sort).toBe('-updatedAt');

    await user.selectOptions(screen.getByLabelText('排序'), '-firstPublishedAt');
    expect(specListCalls.at(-1)?.options.sort).toBe('-firstPublishedAt');

    await user.selectOptions(screen.getByLabelText('日期字段'), 'firstPublishedAt');
    expect(specListCalls.at(-1)?.options.dateField).toBe('firstPublishedAt');
  });

  it('时间范围：起止日期转成 UTC 半开区间进 options', async () => {
    renderWorkspace([specOf()]);

    fireEvent.change(screen.getByLabelText('起始日期'), {target: {value: '2026-12-01'}});
    fireEvent.change(screen.getByLabelText('结束日期'), {target: {value: '2026-12-15'}});

    const options = specListCalls.at(-1)?.options;
    expect(options?.dateField).toBe('updatedAt');
    expect(options?.dateFrom).toBe(new Date(2026, 11, 1, 0, 0, 0, 0).toISOString());
    expect(options?.dateTo).toBe(new Date(2026, 11, 16, 0, 0, 0, 0).toISOString());
  });

  it('起始晚于结束：页面提示且不发日期参数', async () => {
    renderWorkspace([specOf()]);

    fireEvent.change(screen.getByLabelText('起始日期'), {target: {value: '2026-12-15'}});
    fireEvent.change(screen.getByLabelText('结束日期'), {target: {value: '2026-12-01'}});

    expect(await screen.findByRole('alert')).toHaveTextContent('起始日期不能晚于结束日期');
    const options = specListCalls.at(-1)?.options ?? {};
    expect(options).not.toHaveProperty('dateFrom');
    expect(options).not.toHaveProperty('dateTo');
  });

  it('筛选后无结果显示「没有符合筛选条件的模板」，不沿用「还没有模板」', async () => {
    const user = userEvent.setup();
    renderWorkspace([]);

    expect(screen.getByText('还没有模板')).toBeInTheDocument();
    await user.type(screen.getByLabelText('搜索模板'), '不存在');
    expect(screen.getByText('没有符合筛选条件的模板')).toBeInTheDocument();
  });
});
