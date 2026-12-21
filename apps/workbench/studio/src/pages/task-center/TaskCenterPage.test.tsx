import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccessProvider } from '@/shared/access/AccessProvider';
import type { VideoTask } from '@/entities/task/model/types';
import type { TaskFeedItem, TaskFeedParams, TaskFeedResult } from '@/entities/task/model/feed.types';
import TaskCenterPage from './TaskCenterPage';

const mock = vi.hoisted(() => ({
  list: {} as Record<string, unknown>,
  tag: {} as Record<string, unknown>,
  tagScopes: [] as string[],
  params: {} as TaskFeedParams,
  deleteCalls: [] as string[][],
  deleteImageCalls: [] as string[][],
  updateCalls: [] as unknown[],
  deleted: { deleted: 1, skipped: [] as string[] },
}));

vi.mock('@/entities/task/api/task.queries', () => ({
  useTaskFeed: (params: TaskFeedParams) => {mock.params = params; return mock.list;},
  useTaskTagOptions: (scope: string) => {mock.tagScopes.push(scope); return mock.tag;},
  useTaskDetail: () => ({data: undefined}),
  useCreateTask: () => ({mutateAsync: vi.fn(), isPending: false}),
  useRetryTask: () => ({mutateAsync: vi.fn(), isPending: false}),
  useToggleFavorite: () => ({mutateAsync: vi.fn(), isPending: false}),
  // 任务卡与弹窗都会用到；返回同形状的空 mutation，避免「mock 缺导出」整页崩
  useDesubtitle: () => ({mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false}),
  useCancelTask: () => ({mutate: vi.fn(), isPending: false}),
  useDeleteTasks: () => ({
    mutateAsync: vi.fn(async (ids: string[]) => { mock.deleteCalls.push(ids); return mock.deleted; }),
    isPending: false,
  }),
  useDeleteImages: () => ({
    mutateAsync: vi.fn(async (ids: string[]) => { mock.deleteImageCalls.push(ids); return mock.deleted; }),
    isPending: false,
  }),
  useUpdateTask: () => ({
    mutateAsync: vi.fn(async (patch: unknown) => { mock.updateCalls.push(patch); return {}; }),
    isPending: false,
  }),
  taskKeys: { all: ['tasks'], feeds: () => ['tasks', 'feed'] },
}));
/* 账号额度、上游排队位次、模型目录这三处也没 mock：不拦的话 jsdom 里会真发
   请求（默认地址 http://localhost:3000，连不上就抛 AggregateError）。
   这三项对本页要验的行为都不参与，给空值即可。 */
vi.mock('@app/entities/libtv/api/libtv.queries', async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useLibtvAccount: () => ({ data: undefined, error: null, isPending: false, isError: false }),
  useLibtvQueue: () => ({ data: undefined, isPending: false, isError: false }),
}));
vi.mock('@/entities/model/api/model.queries', async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useModels: () => [],
}));

vi.mock('@/shared/lib/toast', () => ({toast: vi.fn()}));

const task: VideoTask = {
  id: 'task1', title: '测试任务', status: 'completed', model: 'Seedance 2.5',
  durationSec: 5, aspectRatio: '9:16', progress: 100, coverUrl: '/cover/task1',
  prompt: '提示词', authorId: 'u_test', authorName: '测试', favorited: false,
  downloadable: true, createdAt: '2026-11-06T02:00:00Z', updatedAt: '2026-11-06T02:05:00Z',
};

function listResult(overrides: Partial<TaskFeedResult> = {}): TaskFeedResult {
  return {
    items: [{key: 'video:task1', id: task.id, title: task.title, status: task.status, group: 'completed', source: 'video', createdAt: task.createdAt, progress: 100, sourceName: '', video: task}], total: 1, page: 1, pageSize: 48,
    stats: {all: 1, running: 0, completed: 1, failed: 0, attention: 0, cancelled: 0},
    canReadAll: false, warnings: [],
    ...overrides,
  };
}

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.search}</output>;
}

function App({
  permissions = ['task:read'],
  initialEntries = ['/tasks'],
}: {
  permissions?: string[];
  initialEntries?: string[];
}) {
  /* 任务中心不再挂 CreateTaskModal（任务只能从生成工作台 / 模板库发起），
     但页面仍要读任务列表，留着 QueryClient 以防后续接入查询 */
  const client = createTestQueryClient();
  return <QueryClientProvider client={client}>
    <MemoryRouter initialEntries={initialEntries}>
      <AccessProvider subject={{id: 'u_test', name: '测试', roles: [], permissions}}>
        <LocationProbe />
        <TaskCenterPage />
      </AccessProvider>
    </MemoryRouter>
  </QueryClientProvider>;
}

beforeEach(() => {
  mock.list = {data: listResult(), isLoading: false, isFetching: false, isError: false, error: null, refetch: vi.fn()};
  mock.deleteCalls = [];
  mock.deleteImageCalls = [];
  mock.updateCalls = [];
  mock.deleted = { deleted: 1, skipped: [] };
  mock.tagScopes = [];
  mock.tag = {
    data: {
      dimensions: [
        {
          id: 'dim_product',
          name: '产品',
          values: [{ id: 'v6030', name: '6030' }],
        },
      ],
    },
    isSuccess: true,
    isPending: false,
    isFetching: false,
    isPlaceholderData: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  };
});

describe('任务中心页面', () => {
  it('来源与待处理筛选传给聚合接口', () => {
    render(<App permissions={['task:read', 'image:read']} />);
    fireEvent.change(screen.getByRole('combobox', {name: '任务来源'}), {target: {value: 'image'}});
    expect(mock.params.source).toBe('image');
    fireEvent.click(screen.getByRole('button', {name: /待处理/}));
    expect(mock.params.status).toBe('attention');
    expect(mock.params.page).toBe(1);
  });

  it('没有 image:read 时不提供生图来源与入口', () => {
    render(<App permissions={['task:read']} />);
    expect(screen.queryByRole('option', {name: '生图'})).not.toBeInTheDocument();
    expect(screen.queryByRole('link', {name: /生图工作台/})).not.toBeInTheDocument();
    // 模板库不需要 task:read，所以「从模板生成」始终在
    expect(screen.getByRole('link', {name: /从模板生成/})).toHaveAttribute('href', '/templates/library');
  });

  it('某个来源读不出来时显示告警，但不挡住其他来源', () => {
    mock.list.data = listResult({warnings: ['生图任务暂时无法读取，稍后刷新。']});
    render(<App />);
    expect(screen.getByRole('alert')).toHaveTextContent('生图任务暂时无法读取');
    expect(screen.getByRole('button', {name: '查看任务：测试任务'})).toBeVisible();
  });

  const imageItem: TaskFeedItem = {
    key: 'image:img1', id: 'img1', source: 'image', title: '一只猫', status: 'succeeded',
    group: 'completed', createdAt: task.createdAt, progress: 100, sourceName: '',
    outputUrl: '/static/cat.png',
    image: {
      id: 'img1', title: '一只猫', status: 'succeeded', group: 'completed',
      ownerId: 'u_002', ownerName: '林设计',
      createdAt: task.createdAt, progress: 100, model: '生图模型', size: '1024x1024',
      count: 1, prompt: '一只猫', coverUrl: '/static/cat.png', outputUrl: '/static/cat.png',
      detailUrl: '/image?job=img1',
    },
  };

  it('生图作为第三类来源展示，并可按来源筛选', () => {
    mock.list.data = listResult({items: [...listResult().items, imageItem], total: 2});
    render(<App permissions={['task:read', 'image:read']} />);
    expect(screen.getByRole('button', {name: '查看生图：一只猫'})).toBeVisible();
    expect(screen.getByRole('option', {name: '生图'})).toBeInTheDocument();
    fireEvent.change(screen.getByRole('combobox', {name: '任务来源'}), {target: {value: 'image'}});
    expect(mock.params.source).toBe('image');
  });

  it('批量删除走真实接口，且必须先过二次确认', async () => {
    mock.deleted = {deleted: 1, skipped: ['task-missing']};
    render(<App permissions={['task:read', 'task:delete']} />);
    expect(screen.queryByRole('button', {name: '回收站'})).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', {name: '选择任务：测试任务'}));
    fireEvent.click(screen.getByRole('button', {name: '删除'}));

    // 硬删不可恢复：第一下只弹确认，不能直接把请求发出去
    expect(await screen.findByRole('dialog')).toHaveTextContent('删除选中的任务');
    expect(mock.deleteCalls).toEqual([]);

    fireEvent.click(screen.getByRole('button', {name: '确认删除'}));
    await waitFor(() => expect(mock.deleteCalls).toEqual([['task1']]));
  });

  it('取消确认则一条都不删', async () => {
    render(<App permissions={['task:read', 'task:delete']} />);
    fireEvent.click(screen.getByRole('button', {name: '选择任务：测试任务'}));
    fireEvent.click(screen.getByRole('button', {name: '删除'}));
    fireEvent.click(await screen.findByRole('button', {name: '取消'}));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(mock.deleteCalls).toEqual([]);
  });

  it('批量收藏用显式置位而不是切换', async () => {
    render(<App permissions={['task:read', 'task:update']} />);
    fireEvent.click(screen.getByRole('button', {name: '选择任务：测试任务'}));
    fireEvent.click(screen.getByRole('button', {name: '收藏'}));
    await waitFor(() => expect(mock.updateCalls).toEqual([{id: 'task1', favorited: true}]));
  });

  it('勾选生图记录后删除走 DELETE /images，不和视频混批', async () => {
    mock.list.data = listResult({items: [...listResult().items, imageItem], total: 2});
    render(<App permissions={['task:read', 'image:read', 'image:delete']} />);
    fireEvent.click(screen.getByRole('button', {name: '选择生图：一只猫'}));
    fireEvent.click(screen.getByRole('button', {name: '删除'}));
    fireEvent.click(await screen.findByRole('button', {name: '确认删除'}));
    await waitFor(() => expect(mock.deleteImageCalls).toEqual([['img1']]));
    // 视频那条没被选中，不该跟着发出去：两套表两个端点，混批会有一半被 skipped
    expect(mock.deleteCalls).toEqual([]);
  });
});

describe('写操作按权限渲染', () => {
  it('只读账号看不到收藏与删除', () => {
    render(<App permissions={['task:read', 'image:read']} />);

    fireEvent.click(screen.getByRole('button', {name: '选择任务：测试任务'}));
    expect(screen.queryByRole('button', {name: '删除'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '收藏'})).not.toBeInTheDocument();
    // 下载只读也要能点：它不写库
    expect(screen.getByRole('button', {name: '下载'})).toBeVisible();
  });

  /* 任务中心**不提供**创建入口：任务只能从生成工作台 / 模板库发起。
     这里的列表页是「看结果」的，不是「发起」的 —— 在这里放个新建按钮，
     等于给出第二条绕过工作台参数的创建路径（工作台的参数面是模型声明驱动的，
     这里的表单是另一套）。 */
  it('任务中心没有创建任务入口，哪怕账号有 task:create', () => {
    render(<App permissions={['task:read', 'task:create']} />);

    expect(screen.queryByRole('button', {name: '创建任务'})).not.toBeInTheDocument();
    expect(screen.queryByText('创建视频任务')).not.toBeInTheDocument();
  });

  it('已取消页签在筛选条里可见', () => {
    render(<App />);
    expect(screen.getByRole('button', { name: /已取消/ })).toBeInTheDocument();
  });
});

describe('任务中心 · 搜索与已选', () => {
  /* 搜索是在同一批结果里找，不是换一批：勾选不该被静默清掉。
     以前批量条整条消失，用户会以为页面出错。 */
  it('输关键词保留已勾选，批量条不消失', async () => {
    render(<App permissions={['task:read', 'task:delete']} />);
    fireEvent.click(screen.getByRole('button', { name: '选择任务：测试任务' }));
    expect(screen.getByText('已选 1 项')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('搜索任务'), { target: { value: '测试' } });
    await waitFor(() => expect(mock.params.keyword).toBe('测试'));

    expect(screen.getByText('已选 1 项')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '删除' })).toBeInTheDocument();
  });

  it('已选项不在当前页时，批量条说清楚有几项看不见', async () => {
    render(<App permissions={['task:read']} />);
    fireEvent.click(screen.getByRole('button', { name: '选择任务：测试任务' }));

    // 搜索把这条挤出结果集，但它仍在批量范围内：说清楚，别让人以为只对眼前这些生效
    mock.list = { ...mock.list, data: listResult({ items: [], total: 0 }) };
    fireEvent.change(screen.getByLabelText('搜索任务'), { target: { value: '别的' } });

    expect(screen.getByText('已选 1 项')).toBeInTheDocument();
    expect(screen.getByText('其中 1 项不在当前页')).toBeInTheDocument();
  });

  /* 搜索把已选项挤出当前页后，来源也得解析得出来 —— 否则删除一个请求都不发，
     收藏被当成「生图记录不支持收藏」。这两条钉住「来源跟着选择一起记」。 */
  it('已选项不在当前页时，删除照样把它发出去', async () => {
    render(<App permissions={['task:read', 'task:delete']} />);
    fireEvent.click(screen.getByRole('button', { name: '选择任务：测试任务' }));

    // 搜索把这条挤出结果集，它仍在批量范围内
    mock.list = { ...mock.list, data: listResult({ items: [], total: 0 }) };
    fireEvent.change(screen.getByLabelText('搜索任务'), { target: { value: '别的' } });
    await waitFor(() => expect(mock.params.keyword).toBe('别的'));

    fireEvent.click(screen.getByRole('button', { name: '删除' }));
    const dialog = await screen.findByRole('dialog');
    // 确认框也要说得出它是视频（明细按来源分流）
    expect(dialog).toHaveTextContent('视频');
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));

    await waitFor(() => expect(mock.deleteCalls).toEqual([['task1']]));
  });

  it('已选项不在当前页时，收藏照样按视频走', async () => {
    render(<App permissions={['task:read', 'task:update']} />);
    fireEvent.click(screen.getByRole('button', { name: '选择任务：测试任务' }));

    mock.list = { ...mock.list, data: listResult({ items: [], total: 0 }) };
    fireEvent.change(screen.getByLabelText('搜索任务'), { target: { value: '别的' } });
    await waitFor(() => expect(mock.params.keyword).toBe('别的'));

    fireEvent.click(screen.getByRole('button', { name: '收藏' }));
    await waitFor(() => expect(mock.updateCalls).toEqual([{ id: 'task1', favorited: true }]));
  });

  it('换来源仍然清空已选（那是换一批，不是找一批）', async () => {
    render(<App permissions={['task:read', 'image:read']} />);
    fireEvent.click(screen.getByRole('button', { name: '选择任务：测试任务' }));
    expect(screen.getByText('已选 1 项')).toBeInTheDocument();

    fireEvent.change(screen.getByRole('combobox', { name: '任务来源' }), { target: { value: 'image' } });

    expect(screen.queryByText('已选 1 项')).not.toBeInTheDocument();
  });
});

describe('任务中心 · 标签筛选', () => {
  it('URL 里的 tag 在选项就绪后发给后端，选中值回显', async () => {
    render(<App initialEntries={['/tasks?tag=v6030']} />);

    await waitFor(() => expect(mock.params.tagId).toBe('v6030'));
    expect(mock.tagScopes).toContain('mine');
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('6030');
  });

  it('首屏带 tag 且选项还在加载：不先丢掉标签，也不把原始 id 当标签名', () => {
    mock.tag = {
      data: undefined,
      isSuccess: false,
      isPending: true,
      isFetching: true,
      isPlaceholderData: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App initialEntries={['/tasks?tag=v6030']} />);

    // pending 不是 error：兼容性门禁只挡报错，不能为了等选项把已选标签丢掉
    expect(mock.params.tagId).toBe('v6030');
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('标签筛选中…');
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveAttribute('aria-busy', 'true');
    expect(screen.queryByRole('button', { name: '标签筛选加载中…' })).not.toBeInTheDocument();
  });

  it('切 scope 时沿用上一批选项：标签选中态不出现「先掉再回来」', () => {
    mock.tag = {
      data: {
        dimensions: [
          { id: 'dim_product', name: '产品', values: [{ id: 'v6030', name: '6030' }] },
        ],
      },
      isSuccess: true,
      isPending: false,
      isFetching: true,
      isPlaceholderData: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App initialEntries={['/tasks?tag=v6030&scope=all']} />);

    expect(mock.params.tagId).toBe('v6030');
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('6030');
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveAttribute('aria-busy', 'true');
  });

  it('选项接口没成功时不发送 tagId，也不假装已筛', async () => {
    mock.tag = {
      data: undefined,
      isSuccess: false,
      isPending: false,
      isError: true,
      error: new Error('404'),
      refetch: vi.fn(),
    };
    render(<App initialEntries={['/tasks?tag=v6030']} />);

    await waitFor(() => expect(screen.getByText('标签选项加载失败')).toBeInTheDocument());
    expect('tagId' in mock.params).toBe(false);
    expect(screen.queryByText(/生图已暂时隐藏/)).not.toBeInTheDocument();
  });

  it('选项成功但 URL 里的 tag 已不在配置里：清一次 URL，不发请求', async () => {
    mock.tag = {
      data: { dimensions: [{ id: 'dim_scene', name: '场景', values: [{ id: 'v_night', name: '夜景' }] }] },
      isSuccess: true,
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
    render(<App initialEntries={['/tasks?tag=gone']} />);

    await waitFor(() => expect(screen.getByTestId('location').textContent).not.toContain('tag='));
    expect('tagId' in mock.params).toBe(false);
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('按标签筛选');
  });

  it('选标签写进 URL、回到第 1 页并清空已选；重置筛选清掉 tag', async () => {
    const user = userEvent.setup();
    render(
      <App permissions={['task:read', 'task:delete']} initialEntries={['/tasks?page=3']} />,
    );

    fireEvent.click(screen.getByRole('button', { name: '选择任务：测试任务' }));
    expect(screen.getByText('已选 1 项')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    await user.click(screen.getByRole('button', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '6030' }));

    await waitFor(() => expect(mock.params.tagId).toBe('v6030'));
    expect(screen.getByTestId('location').textContent).toContain('tag=v6030');
    expect(mock.params.page).toBe(1);
    expect(screen.getByTestId('location').textContent).not.toContain('page=');
    expect(screen.queryByText('已选 1 项')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重置筛选' }));
    await waitFor(() => expect(mock.params.tagId).toBeUndefined());
    expect(screen.getByTestId('location').textContent).not.toContain('tag=');
  });

  it('页面级不再出现两条生图说明条', () => {
    render(<App permissions={['task:read', 'image:read']} initialEntries={['/tasks?tag=v6030']} />);

    expect(screen.queryByText('标签筛选只作用于视频，生图已暂时隐藏；清除标签可恢复。')).not.toBeInTheDocument();
    expect(
      screen.queryByText('标签筛选只适用于视频；当前来源为生图，因此没有结果。切到「视频」或清除标签可查看生图。'),
    ).not.toBeInTheDocument();
  });

  it('标签 + 生图来源且无结果：空态说明原因，不改来源也不报错', async () => {
    mock.list.data = listResult({ items: [], total: 0 });
    render(
      <App
        permissions={['task:read', 'image:read']}
        initialEntries={['/tasks?tag=v6030&source=image']}
      />,
    );

    expect(
      await screen.findByText('标签筛选只适用于视频；当前来源为生图，因此没有结果。切到「视频」或清除标签可查看生图。'),
    ).toBeInTheDocument();
    // 来源不被改写，tag 也照常发给后端（过滤在后端完成）
    expect(mock.params.source).toBe('image');
    expect(mock.params.tagId).toBe('v6030');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('标签 + 全部来源：不再额外解释，空态只是普通筛选空态', async () => {
    mock.list.data = listResult({ items: [], total: 0 });
    render(<App permissions={['task:read', 'image:read']} initialEntries={['/tasks?tag=v6030']} />);

    expect(await screen.findByText('当前筛选条件下没有任务')).toBeInTheDocument();
    expect(
      screen.queryByText('标签筛选只作用于视频，生图已暂时隐藏；清除标签可恢复。'),
    ).not.toBeInTheDocument();
    expect(mock.params.source).toBe('all');
  });

  it('标签生效时，空结果说「当前筛选条件下」，不是「还没有任务」', async () => {
    mock.list.data = listResult({ items: [], total: 0 });
    render(<App initialEntries={['/tasks?tag=v6030']} />);

    expect(await screen.findByText('当前筛选条件下没有任务')).toBeInTheDocument();
    expect(screen.queryByText('还没有任务')).not.toBeInTheDocument();
  });
});
