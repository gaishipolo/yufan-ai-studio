import {QueryClientProvider} from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import {fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import type {FrameBatchOut, TagOut, TemplateSpecOut} from '@/shared/api/schema';
import {useSessionStore} from '@/shared/access/session';
import {formatDate, formatDateTime} from '@/shared/lib/format';
import {SpecLibrary} from './SpecLibrary';
import {confirmStillValid} from './submitGuard';
import {frameBatchStorageKey, frameSignature} from './frameBatches';

const {compileMock, createTaskMock, generateImageMock, modelsMock, specState, publishedState, publishedTagCalls, publishedStatusCalls, publishedQueryCalls, testingState, tagState, estimateState, rangeState, videoItems, publishMock} = vi.hoisted(() => ({
  compileMock: vi.fn(),
  publishMock: vi.fn(),
  createTaskMock: vi.fn(),
  generateImageMock: vi.fn(),
  modelsMock: vi.fn(),
  videoItems: {current: [] as Array<{id: string; name: string; kind: string; durationSec?: number | null}>},
  /* 当前发布的规格。用例可以换掉它来测另一种槽位配置。 */
  specState: {current: null as unknown},
  publishedState: {
    isError: false,
    error: null as unknown,
    refetch: vi.fn(),
    emptyWhenFiltered: false,
    /* 额外一起返回的已发布模板（多封装人筛选用例）。 */
    extra: [] as TemplateSpecOut[],
    /* 「已发布」集合一张都没有 —— 空态里的那个出口就在这个状态下验。 */
    empty: false,
    /* 模拟切档时的加载：工具栏与状态筛选必须留着，只有网格换骨架。 */
    loading: false,
  },
  /* 筛选条选中后传给 usePublishedSpecs 的 tagIds —— 守卫「真的发后端筛了」。 */
  publishedTagCalls: [] as string[][],
  /* 每次请求带的状态 —— 守卫「默认已发布、切档真的换了集合」。 */
  publishedStatusCalls: [] as ('published' | 'testing')[],
  /* 每次usePublishedSpecs 的完整入参（含第三参 options）—— 守卫排序/日期透传。 */
  publishedQueryCalls: [] as Array<{
    tagIds: string[];
    status: 'published' | 'testing';
    options: {
      sort?: string;
      dateField?: string;
      dateFrom?: string;
      dateTo?: string;
      mine?: boolean;
      keyword?: string;
      ownerKeyword?: string;
      page?: number;
      pageSize?: number;
    };
  }>,
  /* 「测试中」集合：只有它非空时，切到测试中才有卡片。extra 用于多封装人筛选。 */
  testingState: {current: null as TemplateSpecOut | null, extra: [] as TemplateSpecOut[]},
  tagState: {current: [] as TagOut[]},
  /* 右栏预估：钩子返回什么、被哪一组 (key, version, model) 调用过。 */
  estimateState: {
    current: {isPending: false, error: null as unknown, data: undefined as unknown},
    calls: [] as [string | null, number | null, string | null][],
  },
  /* 多模型区间：同上，另记 (key, version, models) 三元组。 */
  rangeState: {
    current: {isPending: false, error: null as unknown, data: undefined as unknown},
    calls: [] as [string | null, number | null, string[]][],
  },
}));

const frameMockState = vi.hoisted(() => ({
  batch: null as FrameBatchOut | null,
  batches: [] as FrameBatchOut[],
  calls: {
    create: [] as unknown[],
    select: [] as unknown[],
    retry: [] as unknown[],
    discard: [] as string[],
  },
  impl: {
    create: null as null | ((payload: unknown) => Promise<FrameBatchOut>),
    select: null as null | ((payload: unknown) => Promise<FrameBatchOut>),
    retry: null as null | ((payload: unknown) => Promise<FrameBatchOut>),
    discard: null as null | ((batchId: string) => Promise<null>),
  },
}));

vi.mock('@app/entities/template-spec/api/spec.queries', () => ({
  usePublishedSpecs: (
    tagIds: string[] = [],
    status: 'published' | 'testing' = 'published',
    options: {
      sort?: string;
      dateField?: string;
      dateFrom?: string;
      dateTo?: string;
      mine?: boolean;
      keyword?: string;
      ownerKeyword?: string;
      page?: number;
      pageSize?: number;
    } = {},
  ) => {
    publishedTagCalls.push(tagIds);
    publishedStatusCalls.push(status);
    publishedQueryCalls.push({tagIds, status, options});
    const baseItems =
      status === 'testing'
        ? [...(testingState.current ? [testingState.current] : []), ...testingState.extra]
        : publishedState.empty
          ? []
          : [specState.current, ...publishedState.extra];
    const filteredByDate = Boolean(options.dateFrom || options.dateTo);
    const items =
      publishedState.emptyWhenFiltered && (tagIds.length > 0 || filteredByDate)
        ? []
        : baseItems;
    /* mine 是服务端过滤（按当前登录账号筛 ownerId）—— 这里模拟同一口径。 */
    const visible = options.mine
      ? (items as TemplateSpecOut[]).filter(
          item => item.ownerId === useSessionStore.getState().subject.id,
        )
      : items;
    /* 关键词与封装人是服务端筛选 —— 这里按同一口径在假数据上过滤，再模拟 page/pageSize 切页。 */
    const kw = (options.keyword ?? '').trim().toLowerCase();
    const ow = (options.ownerKeyword ?? '').trim().toLowerCase();
    const matched = (visible as TemplateSpecOut[]).filter(item => {
      if (kw && !item.name.toLowerCase().includes(kw) && !item.key.toLowerCase().includes(kw)) {
        return false;
      }
      if (ow && !`${item.ownerName ?? ''} ${item.ownerId ?? ''}`.toLowerCase().includes(ow)) {
        return false;
      }
      return true;
    });
    const page = Math.max(1, options.page ?? 1);
    const pageSize = options.pageSize ?? 100;
    const start = (page - 1) * pageSize;
    return {
      data: publishedState.isError
        ? undefined
        : {items: matched.slice(start, start + pageSize), total: matched.length},
      isLoading: publishedState.loading,
      isError: publishedState.isError,
      error: publishedState.error,
      isFetching: false,
      refetch: publishedState.refetch,
    };
  },
  useTemplateTags: (_scope?: string, _status?: string) => ({
    data: tagState.current,
    isPending: false,
    isFetching: false,
  }),
  useSpecCompile: () => ({mutateAsync: compileMock, isPending: false}),
  useSpecMutations: () => ({publish: {mutateAsync: publishMock, isPending: false}}),
  useSpecEstimatedCost: (key: string | null, version: number | null, model: string | null) => {
    estimateState.calls.push([key, version, model]);
    return estimateState.current;
  },
  useSpecEstimatedCostModels: (key: string | null, version: number | null, models: string[]) => {
    rangeState.calls.push([key, version, models]);
    return rangeState.current;
  },
  useFrameBatches: (_key: string | null, _version: number | null, enabled = true) => ({
    data: enabled ? frameMockState.batches : undefined,
  }),
  useFrameBatch: (_key: string | null, batchId: string | null, enabled = true) => ({
    data: enabled && batchId ? frameMockState.batch : undefined,
    isError: false,
  }),
  useCreateFrameBatch: () => ({
    mutateAsync: async (payload: unknown) => {
      frameMockState.calls.create.push(payload);
      if (!frameMockState.impl.create) throw new Error('no create impl');
      return frameMockState.impl.create(payload);
    },
    isPending: false,
  }),
  useSelectFrameBatch: () => ({
    mutateAsync: async (payload: unknown) => {
      frameMockState.calls.select.push(payload);
      if (frameMockState.impl.select) return frameMockState.impl.select(payload);
      return frameMockState.batch as FrameBatchOut;
    },
    isPending: false,
  }),
  useRetryFrameBatch: () => ({
    mutateAsync: async (payload: unknown) => {
      frameMockState.calls.retry.push(payload);
      if (frameMockState.impl.retry) return frameMockState.impl.retry(payload);
      return frameMockState.batch as FrameBatchOut;
    },
    isPending: false,
  }),
  useDiscardFrameBatch: () => ({
    mutateAsync: async (batchId: string) => {
      frameMockState.calls.discard.push(batchId);
      if (frameMockState.impl.discard) return frameMockState.impl.discard(batchId);
      return null;
    },
    isPending: false,
  }),
  useFramePreview: () => ({url: 'blob:frame-preview'}),
  useFrameCandidateImage: () => ({url: 'blob:candidate'}),
}));

vi.mock('@/entities/task/api/task.queries', () => ({
  useCreateTask: () => ({mutateAsync: createTaskMock, isPending: false}),
}));

vi.mock('@/entities/image/api/image.api', () => ({
  useGenerateImage: () => ({mutateAsync: generateImageMock, isPending: false}),
}));

/* 模型目录用真形状（LibTV：声明了计费模式，且它是 userSelectable）。 */
vi.mock('@/entities/model/api/model.queries', () => ({
  useModels: modelsMock,
}));

/* 素材网格：给一张图，好让「填满必填槽位」这一步有东西可点。
   **按候选集（tagIds）分开返回**：可选槽位圈了 `tag-person`，
   它的候选网格与必填槽位的不一样 —— 否则按名字找素材会命中多个元素。 */
vi.mock('@/entities/library/api/library.queries', () => ({
  libraryKeys: {
    all: ['library'],
    selections: () => ['library', 'selection'],
    selection: (params: object) => ['library', 'selection', params],
  },
  useLibraryDetail: (id: string) => ({
    data: {name: id === 'p1' ? '人物图.png' : '商品图.png'},
  }),
  useLibraryTags: () => ({
    data: [
      {
        id: 'tag-person',
        name: '人物',
        assetCount: 1,
        childCount: 0,
        createdAt: '2026-11-09T10:00:00Z',
      },
    ],
    isPending: false,
  }),
  /* 槽位网格里还会列封装包；这些用例不关心，给空列表 */
  /* 包预览浮层用的详情查询（悬停才 enabled，这里不关心内容） */
  useLibraryPack: () => ({data: undefined, isError: false, error: null}),
  useLibraryPacks: () => ({data: []}),
  useLibrarySelection: (params: {tagIds?: string[]; kind?: string}) => {
    if (params.kind === 'video') {
      return {
        data: { items: videoItems.current, total: videoItems.current.length },
        isLoading: false,
        isSuccess: true,
      };
    }
    return {
      data: {
        items: params.tagIds?.includes('tag-person')
          ? [{id: 'p1', name: '人物图.png', kind: 'image'}]
          : [{id: 'a1', name: '商品图.png', kind: 'image'}],
        total: 1,
      },
      isLoading: false,
      isSuccess: true,
    };
  },
  useLibrarySelectionInfinite: () => ({data: {pages: []}, hasNextPage: false}),
  useLibraryLargePreview: () => ({url: undefined}),
}));

const SPEC: TemplateSpecOut = {
  id: 's1',
  key: 'product-replace',
  name: '商品替换',
  description: '',
  ownerId: 'u1',
  ownerName: '老大',
  status: 'published',
  revision: 1,
  fingerprint: 'fp',
  currentVersion: 3,
  usageCount: 0,
  createdAt: '2026-11-10T02:00:00Z',
  updatedAt: '2026-11-10T02:00:00Z',
  firstPublishedAt: '2026-11-20T02:00:00Z',
  latest: {
    version: 3,
    model: 'libtv-wan3-replacement',
    allowedModels: [],
    params: {durationSec: 5},
    prompt: '把原片里的商品换成 {{Mixed 1}}',
    slots: [
      {
        key: 'product',
        type: 'image',
        binding: 'user',
        minCount: 1,
        maxCount: 3,
        label: '商品图',
        tagIds: [],
      },
      /* 作者固定好的原片：它也会被编译进提示词、一起发出去，
         所以确认框里的素材数要算它 —— 只算使用者填的那几个会少报。 */
      {
        key: 'source',
        type: 'video',
        binding: 'fixed',
        minCount: 1,
        maxCount: 1,
        label: '原片',
        assetId: 'a9',
        tagIds: [],
      },
    ],
  },
};

/** 别人（`u2`）放在「测试中」的模板：非作者看得见卡片，但选中不了。 */
const OTHER_TESTING: TemplateSpecOut = {
  ...SPEC,
  id: 's2',
  key: 'product-testing',
  name: '测试中的商品替换',
  ownerId: 'u2',
  status: 'testing',
  latest: {
    ...SPEC.latest!,
    prompt: '',
    params: {},
    slots: [],
    demoAssetId: null,
  },
  demoAssetId: null,
};

/** 登录成 `u1`：`SPEC` 的作者。用例里各自改 id 来测「是不是作者」。 */
const SIGNED_IN = {id: 'u1', name: 'u1', roles: [], permissions: []};

const LIBTV = {
  id: 'libtv-wan3-replacement',
  label: 'LibTV · 720P 视频替换',
  capability: 'video',
  provider: 'libtv',
  isDefault: true,
  maxReferences: 5,
  referenceKinds: ['image', 'video', 'audio'],
  paramSchema: {
    durationSec: {type: 'int', min: 2, max: 30, step: 1, default: 5},
    aspectRatio: {type: 'enum', options: ['9:16', '16:9', '1:1'], default: '9:16'},
    billingMode: {
      type: 'enum',
      options: ['free', 'credits'],
      default: 'free',
      label: '计费模式',
      userSelectable: true,
      description: '免费队列 / 积分加速',
    },
  },
};

const SECOND_VIDEO = {
  ...LIBTV,
  id: 'grsai_video-wan-3.0',
  label: 'Grsai · Wan 3.0',
  provider: 'grsai_video',
  isDefault: false,
};

/** 模板独立的两级标签词表（与素材库词表无关）。 */
const TEMPLATE_TAGS: TagOut[] = [
  {id: 'tt-product', name: '产品', depth: 1, specCount: 2},
  {id: 'tt-style', name: '画面风格', depth: 1, specCount: 1},
  {
    id: 'tt-6036',
    name: '6036',
    parentId: 'tt-product',
    parentName: '产品',
    depth: 2,
    specCount: 1,
  },
  {
    id: 'tt-real',
    name: '写实',
    parentId: 'tt-style',
    parentName: '画面风格',
    depth: 2,
    specCount: 1,
  },
];

beforeEach(() => {
  sessionStorage.clear();
  publishMock.mockReset();
  publishMock.mockResolvedValue({version: 4, spec: {...SPEC, status: 'testing'}});
  frameMockState.batch = null;
  frameMockState.batches = [];
  frameMockState.calls = {create: [], select: [], retry: [], discard: []};
  frameMockState.impl = {create: null, select: null, retry: null, discard: null};
  specState.current = SPEC;
  testingState.current = null;
  testingState.extra = [];
  tagState.current = TEMPLATE_TAGS;
  publishedState.emptyWhenFiltered = false;
  publishedState.extra = [];
  publishedState.empty = false;
  publishedState.loading = false;
  publishedTagCalls.length = 0;
  publishedStatusCalls.length = 0;
  publishedQueryCalls.length = 0;
  /* 会话是全局 store：上一个用例登录成谁，会带进下一个用例。 */
  useSessionStore.setState({subject: SIGNED_IN});
  estimateState.calls.length = 0;
  estimateState.current = {
    isPending: false,
    error: null,
    data: {amountFen: 1234, samples: 3, scope: 'model', convertedShare: 0, windowDays: 30},
  };
  rangeState.calls.length = 0;
  rangeState.current = {isPending: false, error: null, data: undefined};
  videoItems.current = [];
  modelsMock.mockImplementation((capability: string) =>
    capability === 'video' ? [LIBTV] : [],
  );
  compileMock.mockResolvedValue({
    version: 3,
    model: 'libtv-wan3-replacement',
    prompt: '把原片里的商品换成 {{Mixed 1}}',
    params: {durationSec: 5, aspectRatio: '9:16'},
    referenceLibraryIds: [],
    textLibraryIds: [],
  });
  createTaskMock.mockResolvedValue({id: 't1', title: '商品替换'});
  generateImageMock.mockResolvedValue({id: 'i1'});
});

function renderLibrary() {
  const client = createTestQueryClient();  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/templates/library']}>
        <SpecLibrary />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** 填满必填槽位：点素材网格里的那张图。 */
async function fillRequiredSlot(user: ReturnType<typeof userEvent.setup>) {
  const item = await screen.findByTitle('商品图.png');
  await user.click(item);
}

describe('模板库：卡片信息', () => {
  it('模板卡显示作者', async () => {
    renderLibrary();
    expect((await screen.findAllByText(/作者 · 老大/)).length).toBeGreaterThan(0);
  });

  it('作者名为空时回退到 ownerId', async () => {
    specState.current = { ...SPEC, ownerName: '', ownerId: 'u-fallback' };
    renderLibrary();
    expect((await screen.findAllByText(/作者 · u-fallback/)).length).toBeGreaterThan(0);
  });

  it('作者名与 ownerId 都为空时显示未知', async () => {
    specState.current = { ...SPEC, ownerName: '', ownerId: '' };
    renderLibrary();
    expect((await screen.findAllByText(/作者 · 未知/)).length).toBeGreaterThan(0);
  });
});

describe('模板库：生成前的二次确认', () => {
  it('点「生成视频」先弹确认框，此时还没提交任何东西', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    await user.click(screen.getByRole('button', {name: /生成视频/}));

    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('确认生成视频？')).toBeInTheDocument();
    expect(compileMock).not.toHaveBeenCalled();
    expect(createTaskMock).not.toHaveBeenCalled();
  });

  it('确认框里摊开这次会提交什么：模板、模型、素材数', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    await user.click(screen.getByRole('button', {name: /生成视频/}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('商品替换 v3');
    expect(dialog).toHaveTextContent('LibTV · 720P 视频替换');
    /* 2 项 = 使用者填的 1 张商品图 + 作者固定好的 1 段原片。
       只数使用者填的那些会写成「1 项」——那与真正发出去的东西对不上。 */
    expect(dialog).toHaveTextContent('2 项');
  });

  it('取消确认框不会提交', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    await user.click(await screen.findByRole('button', {name: '取消'}));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(compileMock).not.toHaveBeenCalled();
    expect(createTaskMock).not.toHaveBeenCalled();
  });

  it('确认后才真的提交，并关掉确认框', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog');
    /* 确认框里的按钮与页面上的「生成视频」同名，按作用域取框里那个。 */
    await user.click(within(dialog).getByRole('button', {name: '生成视频'}));

    await waitFor(() => expect(compileMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(createTaskMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('确认框不陪 LLM 等：编译还在跑就已经关闭', async () => {
    const user = userEvent.setup();
    let release!: (value: unknown) => void;
    compileMock.mockImplementationOnce(
      () => new Promise(resolve => {
        release = resolve;
      }),
    );
    renderLibrary();
    await fillRequiredSlot(user);

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', {name: '生成视频'}));

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    );
    expect(createTaskMock).not.toHaveBeenCalled();

    release({
      version: 3,
      model: 'libtv-wan3-replacement',
      prompt: 'x',
      params: {},
      referenceLibraryIds: [],
      textLibraryIds: [],
    });
    await waitFor(() => expect(createTaskMock).toHaveBeenCalledTimes(1));
  });

  it('免费队列不显示「消耗积分」的提醒', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    await user.click(screen.getByRole('button', {name: /生成视频/}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).not.toHaveTextContent('消耗账号积分');
  });

  it('选了积分加速就提醒会消耗积分', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    await user.selectOptions(await screen.findByLabelText('计费模式'), 'credits');

    await user.click(screen.getByRole('button', {name: /生成视频/}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('会消耗账号积分');
  });

  it('素材还缺时按钮就是灰的，点不出确认框', async () => {
    const user = userEvent.setup();
    renderLibrary();

    const button = await screen.findByRole('button', {name: /还缺 1 项素材/});
    expect(button).toBeDisabled();
    await user.click(button);

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

/**
 * 可选槽位（`minCount === 0`）：不填也能生成，提示词里用「未选时文案」兜底。
 *
 * 这一整条链路上有三处必须一致：按钮不再显示「还缺」、
 * 确认框里摆出兜底文案、提交时这段话真的进了提示词。
 *
 * **默认是「均衡」档**：可选槽位整个不出现（也不传素材）。
 * 兜底文案那条链路要在**「自定义」档**下才看得见 ——
 * 均衡档下那个槽位压根不在这一页上。
 */
describe('模板库：可选槽位不填也能生成', () => {
  const OPTIONAL_SPEC: TemplateSpecOut = {
    ...SPEC,
    latest: {
      ...SPEC.latest!,
      prompt: '把原片里的人换成 {{slot:person}}',
      slots: [
        {
          key: 'person',
          type: 'image',
          binding: 'user',
          minCount: 0,
          maxCount: 1,
          label: '人物参考',
          tagIds: ['tag-person'],
          emptyText: '主角是穿红裙的年轻女性',
        },
        SPEC.latest!.slots[1],
      ],
    },
  };

  function renderOptionalLibrary(spec: TemplateSpecOut = OPTIONAL_SPEC) {
    specState.current = spec;
    const client = createTestQueryClient();
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/templates/library']}>
          <SpecLibrary />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it('不填素材也不显示「还缺」，按钮可点', async () => {
    renderOptionalLibrary();

    const button = await screen.findByRole('button', {name: /生成视频/});
    expect(button).toBeEnabled();
    expect(screen.queryByText(/还缺/)).not.toBeInTheDocument();
  });

  it('均衡档：可选槽位整个不出现', async () => {
    renderOptionalLibrary();

    await screen.findByRole('button', {name: /生成视频/});
    expect(screen.queryByText('人物参考')).not.toBeInTheDocument();
  });

  it('自定义档：确认框里摆出这条槽位的兜底文案', async () => {
    const user = userEvent.setup();
    renderOptionalLibrary();

    /* 切到自定义：可选槽位出现，且可以「不填」。 */
    await user.click(await screen.findByRole('radio', {name: '自定义'}));
    expect(await screen.findByText('人物参考')).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: /生成视频/}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('人物参考（未填）');
    expect(dialog).toHaveTextContent('主角是穿红裙的年轻女性');
  });

  it('自定义档：填了素材就不再摆兜底行', async () => {
    const user = userEvent.setup();
    renderOptionalLibrary();

    await user.click(await screen.findByRole('radio', {name: '自定义'}));
    await user.click(await screen.findByTitle('人物图.png'));
    await user.click(screen.getByRole('button', {name: /生成视频/}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).not.toHaveTextContent('人物参考（未填）');
  });

  /* 槽位**没被提示词引用**时，它的「未选时文案」是死数据 ——
     后端只在单张引用时用它（`compile.py::_fallback_or_raise`）。
     摆出来会让使用者以为这段话会进提示词。 */
  it('自定义档：槽位没被引用时不摆兜底行', async () => {
    const user = userEvent.setup();
    renderOptionalLibrary({
      ...OPTIONAL_SPEC,
      latest: {
        ...OPTIONAL_SPEC.latest!,
        // 一个槽位都没引用：`{{Mixed 1}}` 现在**是**引用（第 1 个视觉槽位），
        // 拿它当「没引用」的例子会站不住。
        prompt: '把原片里的人换掉',
      },
    });

    await user.click(await screen.findByRole('radio', {name: '自定义'}));
    expect(await screen.findByText('人物参考')).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: /生成视频/}));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).not.toHaveTextContent('人物参考（未填）');
    expect(dialog).not.toHaveTextContent('主角是穿红裙的年轻女性');
  });
});

/**
 * 可选槽位的第二种填法：不挑素材，直接改写提示词里那一格。
 *
 * 作者的「未选时文案」是**通用版本**，使用者往往知道得更具体（「这次不要产品，
 * 只要人物站在海边」）。改的是插入点里那一段，不是整段提示词 ——
 * 编号展开仍在后端 `compile`，前端只把这段字送上去。
 */
describe('模板库：可选槽位改成提示词', () => {
  const EDITABLE_SPEC: TemplateSpecOut = {
    ...SPEC,
    latest: {
      ...SPEC.latest!,
      prompt: '把原片里的人换成 {{slot:person}}',
      slots: [
        {
          key: 'person',
          type: 'image',
          binding: 'user',
          minCount: 0,
          maxCount: 1,
          label: '人物参考',
          tagIds: ['tag-person'],
          emptyText: '主角是穿红裙的年轻女性',
        },
        SPEC.latest!.slots[1],
      ],
    },
  };

  function renderSpec(spec: TemplateSpecOut = EDITABLE_SPEC) {
    specState.current = spec;
    const client = createTestQueryClient();
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/templates/library']}>
          <SpecLibrary />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  /** 切到自定义档：可选槽位这时才出现在右栏。 */
  async function toCustom(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('radio', {name: '自定义'}));
    await screen.findByText('人物参考');
  }

  it('有插入点的可选槽位才有「选素材 / 改提示词」两格', async () => {
    const user = userEvent.setup();
    renderSpec();
    await toCustom(user);

    const segment = screen.getByRole('radiogroup', {name: '人物参考 的填法'});
    expect(within(segment).getByRole('radio', {name: '选素材'})).toBeInTheDocument();
    expect(within(segment).getByRole('radio', {name: /改提示词/})).toBeInTheDocument();
  });

  it('切到「改提示词」：输入框预填作者的未选时文案，素材网格让位', async () => {
    const user = userEvent.setup();
    renderSpec();
    await toCustom(user);

    /* 切之前网格在（那张人物图能点到）。 */
    expect(await screen.findByTitle('人物图.png')).toBeInTheDocument();

    await user.click(screen.getByRole('radio', {name: /改提示词/}));

    const box = await screen.findByRole('textbox', {name: /改提示词/});
    expect(box).toHaveTextContent('主角是穿红裙的年轻女性');
    // 网格让位给输入框：这一刻没有「挑哪张」这回事
    expect(screen.queryByTitle('人物图.png')).not.toBeInTheDocument();
    // 「已选 0/1」也不再摆（那不是这一刻的计数）
    expect(screen.queryByText(/已选 0\/1/)).not.toBeInTheDocument();
  });

  it('提交时把改写的字送进 slotTextOverrides，且这一格不传素材', async () => {
    const user = userEvent.setup();
    renderSpec();
    await toCustom(user);
    /* 先挑一张，再改成文案 —— 切回去时那张要还在（素材留在 state，只是不提交）。 */
    await user.click(await screen.findByTitle('人物图.png'));
    await user.click(screen.getByRole('radio', {name: /改提示词/}));

    const box = await screen.findByRole('textbox', {name: /改提示词/});
    await user.click(box);
      await user.keyboard('{Control>}a{/Control}');
      await user.keyboard('{Backspace}');
    await user.type(box, '不要人物，只留原片');

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', {name: '生成视频'}));

    await waitFor(() => expect(compileMock).toHaveBeenCalledTimes(1));
    const payload = compileMock.mock.calls[0][0].payload;
    expect(payload.slotTextOverrides).toEqual({person: '不要人物，只留原片'});
    // 素材一起传上去就变成「既挑图又改文案」，后端会 400
    expect(payload.slotValues).toEqual({});
  });

  it('确认框把改写的字摆成「改写的提示词」，不写成「未填」', async () => {
    const user = userEvent.setup();
    renderSpec();
    await toCustom(user);
    await user.click(screen.getByRole('radio', {name: /改提示词/}));

    const box = await screen.findByRole('textbox', {name: /改提示词/});
    await user.click(box);
      await user.keyboard('{Control>}a{/Control}');
      await user.keyboard('{Backspace}');
    await user.type(box, '不要人物，只留原片');

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('人物参考（改写的提示词）');
    expect(dialog).toHaveTextContent('不要人物，只留原片');
    /* 「（未填）」是另一种意思：那说的是「用作者的兜底文案」。
       两个说法并存会让人以为这次用的是作者那句。 */
    expect(dialog).not.toHaveTextContent('人物参考（未填）');
    expect(dialog).not.toHaveTextContent('主角是穿红裙的年轻女性');
  });

  it('文案清空就不让生成（按钮说「还缺 1 项」，不说「素材」）', async () => {
    const user = userEvent.setup();
    renderSpec();
    await toCustom(user);
    await user.click(screen.getByRole('radio', {name: /改提示词/}));

    const box = await screen.findByRole('textbox', {name: /改提示词/});
    await user.click(box);
      await user.keyboard('{Control>}a{/Control}');
      await user.keyboard('{Backspace}');

    const button = screen.getByRole('button', {name: /还缺 1 项/});
    expect(button).toBeDisabled();
    // 空的是输入框，不是素材 —— 写成「还缺 1 项素材」会让人去网格里找
    expect(button).not.toHaveTextContent('素材');
  });

  it('切回「选素材」：刚才挑的素材还在', async () => {
    const user = userEvent.setup();
    renderSpec();
    await toCustom(user);
    await user.click(await screen.findByTitle('人物图.png'));
    expect(screen.getByText(/已选 1\/1/)).toBeInTheDocument();

    await user.click(screen.getByRole('radio', {name: /改提示词/}));
    await screen.findByRole('textbox', {name: /改提示词/});
    await user.click(screen.getByRole('radio', {name: '选素材'}));

    expect(screen.getByText(/已选 1\/1/)).toBeInTheDocument();
  });

  it('提示词里没有这一格的插入点：不给这个入口', async () => {
    const user = userEvent.setup();
    renderSpec({
      ...EDITABLE_SPEC,
      latest: {
        ...EDITABLE_SPEC.latest!,
        prompt: '把原片里的人换掉',
      },
    });
    await toCustom(user);

    /* 打了字也进不了提示词（后端 `compile` 只认单张 / 整组引用），
       摆一个不生效的输入框比不给这个能力更糟。 */
    expect(screen.queryByRole('radiogroup', {name: '人物参考 的填法'})).toBeNull();
  });
});

describe('模板库：右栏', () => {
  /**
   * 2026-11-22 用户要求去掉「改模板」：这一栏只做「填」和「生成」，
   * 跳去规格页是另一件事，改模板走左侧导航。
   */
  it('头部不出现「改模板」入口', async () => {
    renderLibrary();
    await waitFor(() => expect(screen.getByText('商品图')).toBeInTheDocument());
    expect(screen.queryByRole('link', {name: '改模板'})).toBeNull();
  });

  it('列表查询失败时展示错误态和重试按钮，而不是显示「还没有已发布的模板」', async () => {
    publishedState.isError = true;
    publishedState.error = new Error('后端不可达');
    try {
      renderLibrary();
      expect(await screen.findByText('模板加载失败')).toBeInTheDocument();
      expect(screen.queryByText('还没有已发布的模板')).toBeNull();
    } finally {
      publishedState.isError = false;
      publishedState.error = null;
    }
  });

  it('存量模板使用旧别名 libtv-wan3-replacement 时仍能按 aliases 匹配到目录模型', async () => {
    modelsMock.mockReturnValue([
      {
        ...LIBTV,
        id: 'libtv-wan3.0',
        label: 'LibTV · Wan 3.0',
        aliases: ['libtv-wan3-replacement'],
      },
    ]);
    renderLibrary();
    await waitFor(() => expect(screen.getAllByText('LibTV · Wan 3.0').length).toBeGreaterThan(0));
  });
});

/**
 * 模板独立标签：卡片展示 + 顶部两行筛选。
 *
 * 三处守卫各管一段链路，缺任何一段都会红：
 * 1. 卡片下方不再有插槽状态 chip，而是词表映射出的标签胶囊；
 * 2. 筛选条真的有两行，且一级/二级只能单选切换；
 * 3. 选中项作为 `tagIds` 交给 `usePublishedSpecs`（后端筛选），不是只在本地.hide。
 */
describe('模板库：分页与每页条数', () => {
  it('默认每页 12 条，可翻页并切换每页条数', async () => {
    const user = userEvent.setup();
    publishedState.extra = Array.from({ length: 13 }, (_, index) => ({
      ...SPEC,
      id: `page-${index + 1}`,
      key: `page-${index + 1}`,
      name: `分页模板${index + 1}`,
    }));
    renderLibrary();

    expect(await screen.findByText('分页模板11')).toBeInTheDocument();
    expect(screen.queryByText('分页模板12')).not.toBeInTheDocument();
    expect(screen.getByText('第 1 / 2 页')).toBeInTheDocument();
    /* 分页在服务端：第 1 页要 12 条，计数用后端 total（14），不是当前页条数。 */
    expect(screen.getByText('14 个模板')).toBeInTheDocument();
    expect(publishedQueryCalls.at(-1)?.options.page).toBe(1);
    expect(publishedQueryCalls.at(-1)?.options.pageSize).toBe(12);

    await user.click(screen.getByRole('button', {name: '下一页'}));
    expect(await screen.findByText('分页模板13')).toBeInTheDocument();
    expect(screen.queryByText('分页模板1')).not.toBeInTheDocument();
    expect(publishedQueryCalls.at(-1)?.options.page).toBe(2);

    await user.selectOptions(screen.getByLabelText('每页条数'), '24');
    expect(await screen.findByText('分页模板1')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '下一页'})).not.toBeInTheDocument();
  });
});

describe('模板库：标签筛选与卡片标签', () => {
  beforeEach(() => {
    specState.current = {...SPEC, tagIds: ['tt-6036']};
  });

  it('卡片下方不再摆插槽 chip，改摆模板标签胶囊', async () => {
    renderLibrary();

    const card = await screen.findByRole('button', {name: /商品替换/});
    expect(within(card).queryByText(/待填/)).toBeNull();
    expect(within(card).queryByText('纯提示词')).toBeNull();
    expect(within(card).queryByText('素材已固定')).toBeNull();
    /* 类型徽章也随插槽 chip 一起撤掉（右栏的槽位标签不在这张卡里）。 */
    expect(within(card).queryByText('图片')).toBeNull();
    expect(within(card).queryByText('成片')).toBeNull();
    /* 版本号挪到底栏右侧；「填写」入口已移除。 */
    expect(within(card).getByText('v3')).toBeInTheDocument();
    expect(within(card).queryByText(/填写/)).toBeNull();
    /* 选中的卡片用更重的描边/投影，不能只靠一层浅色 ring。 */
    expect(card.className).toContain('ring-2');
    expect(card.className).toContain('ring-primary/45');
    expect(within(card).getByTitle('产品 / 6036')).toBeInTheDocument();
  });

  it('卡片标签下方显示累计使用次数', async () => {
    specState.current = {...SPEC, tagIds: ['tt-6036'], usageCount: 12};
    renderLibrary();

    const card = await screen.findByRole('button', {name: /商品替换/});
    const usage = within(card).getByText('模板使用次数——12');
    expect(usage).toHaveClass('text-ink');
    expect(usage).toHaveAttribute('title', expect.stringContaining('含失败'));
  });

  it('筛选条两行都在，行标题说明单选替换、不再写多选组合语义', async () => {
    renderLibrary();

    const dimension = await screen.findByRole('group', {name: '模板维度标签'});
    const value = screen.getByRole('group', {name: '模板取值标签'});
    expect(within(dimension).getByText('维度').title).toContain('替换');
    expect(within(value).getByText('取值').title).toContain('单选');
    expect(within(dimension).getByText('维度').title).not.toContain('或');
    expect(within(value).getByText('取值').title).not.toContain('且');
    expect(within(dimension).getByRole('button', {name: /产品/})).toBeInTheDocument();
    expect(within(value).getByRole('button', {name: /6036/})).toBeInTheDocument();
  });

  it('选中标签后把 tagIds 交给 usePublishedSpecs 发后端筛选', async () => {
    const user = userEvent.setup();
    renderLibrary();

    const dimension = await screen.findByRole('group', {name: '模板维度标签'});
    await user.click(within(dimension).getByRole('button', {name: /产品/}));

    await waitFor(() => {
      expect(publishedTagCalls[publishedTagCalls.length - 1]).toContain('tt-product');
    });
  });

  it('点二级后父维度仍选中；请求只发最具体的二级 tagId', async () => {
    const user = userEvent.setup();
    renderLibrary();

    const dimension = await screen.findByRole('group', {name: '模板维度标签'});
    const value = screen.getByRole('group', {name: '模板取值标签'});
    await user.click(within(dimension).getByRole('button', {name: /产品/}));
    await waitFor(() =>
      expect(publishedTagCalls[publishedTagCalls.length - 1]).toEqual(['tt-product']),
    );

    await user.click(within(value).getByRole('button', {name: /6036/}));
    await waitFor(() =>
      expect(publishedTagCalls[publishedTagCalls.length - 1]).toEqual(['tt-6036']),
    );
    expect(within(dimension).getByRole('button', {name: /产品/})).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(within(value).getByRole('button', {name: /6036/})).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('再点已选二级只取消二级，一级维度保留并继续收窄取值行', async () => {
    const user = userEvent.setup();
    renderLibrary();

    const dimension = await screen.findByRole('group', {name: '模板维度标签'});
    const value = screen.getByRole('group', {name: '模板取值标签'});
    await user.click(within(dimension).getByRole('button', {name: /产品/}));
    await user.click(within(value).getByRole('button', {name: /6036/}));
    await user.click(within(value).getByRole('button', {name: /6036/}));

    await waitFor(() =>
      expect(publishedTagCalls[publishedTagCalls.length - 1]).toEqual(['tt-product']),
    );
    expect(within(dimension).getByRole('button', {name: /产品/})).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(within(value).queryByRole('button', {name: /写实/})).not.toBeInTheDocument();
  });

  it('筛选无结果时保留筛选条，只在列表区显示空态', async () => {
    publishedState.emptyWhenFiltered = true;
    const user = userEvent.setup();
    renderLibrary();

    const dimension = await screen.findByRole('group', {name: '模板维度标签'});
    await user.click(within(dimension).getByRole('button', {name: /产品/}));

    await waitFor(() =>
      expect(screen.getByText('没有符合筛选条件的模板')).toBeInTheDocument(),
    );
    // 页面骨架还在：两行筛选条都保留，可以直接换标签
    expect(screen.getByRole('group', {name: '模板维度标签'})).toBeInTheDocument();
    expect(screen.getByRole('group', {name: '模板取值标签'})).toBeInTheDocument();

    await user.click(screen.getAllByRole('button', {name: '清除筛选'})[0]);
    await waitFor(() =>
      expect(screen.queryByText('没有符合筛选条件的模板')).not.toBeInTheDocument(),
    );
    expect(await screen.findByRole('button', {name: /商品替换/})).toBeInTheDocument();
  });

  it('选了维度后取值行只留该维度下的取值，没选维度时列全部', async () => {
    const user = userEvent.setup();
    renderLibrary();

    const dimension = await screen.findByRole('group', {name: '模板维度标签'});
    const value = screen.getByRole('group', {name: '模板取值标签'});
    expect(within(value).getByRole('button', {name: /6036/})).toBeInTheDocument();

    await user.click(within(dimension).getByRole('button', {name: /画面风格/}));

    await waitFor(() =>
      expect(within(value).queryByRole('button', {name: /6036/})).toBeNull(),
    );
    expect(within(value).getByRole('button', {name: /写实/})).toBeInTheDocument();
  });
});


describe('模板库：已发布 / 测试中', () => {
  it('已发布一张都没有时，空态也给出「看测试中的模板」这个出口', async () => {
    /* 状态切换器（已发布 / 测试中）长在工具栏上，而工具栏在整页空态里
       不渲染 —— 作者刚「测试发布」完回到模板库，只剩一句空态，
       他那份测试中的模板就没人找得到。 */
    publishedState.empty = true;
    testingState.current = OTHER_TESTING;
    const user = userEvent.setup();
    renderLibrary();

    expect(screen.getByText('还没有已发布的模板')).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '看测试中的模板'}));

    expect(publishedStatusCalls.at(-1)).toBe('testing');
    expect(
      await screen.findByRole('button', {name: /测试中的商品替换/}),
    ).toBeInTheDocument();
  });

  it('默认请求已发布，切到测试中后请求 testing', async () => {
    const user = userEvent.setup();
    renderLibrary();

    expect(publishedStatusCalls.at(-1)).toBe('published');

    await user.click(screen.getByRole('radio', {name: '测试中'}));

    expect(publishedStatusCalls.at(-1)).toBe('testing');
  });

  it('非作者看到测试中卡片但不能选中/生成', async () => {
    useSessionStore.setState({
      subject: {id: 'u1', name: 'u1', roles: [], permissions: []},
    });
    testingState.current = OTHER_TESTING;
    const user = userEvent.setup();
    renderLibrary();

    await user.click(screen.getByRole('radio', {name: '测试中'}));
    await user.click(screen.getByRole('button', {name: /测试中的商品替换/}));

    expect(screen.getByText('仅作者可测试')).toBeInTheDocument();
    expect(compileMock).not.toHaveBeenCalled();
  });

  it('作者自己的测试中卡片可以选中', async () => {
    useSessionStore.setState({
      subject: {id: 'u1', name: 'u1', roles: [], permissions: []},
    });
    testingState.current = {...OTHER_TESTING, ownerId: 'u1'};
    const user = userEvent.setup();
    renderLibrary();

    await user.click(screen.getByRole('radio', {name: '测试中'}));
    await user.click(screen.getByRole('button', {name: /测试中的商品替换/}));

    expect(screen.queryByText('仅作者可测试')).not.toBeInTheDocument();
  });

  it('加载中时工具栏与状态筛选留在原地，网格换骨架而不是空态', () => {
    publishedState.loading = true;
    const {container} = renderLibrary();

    /* 切档加载是「换集合」，不是跳页：搜索框和两档状态都得还在，
       否则用户刚要换个档就没得换了。 */
    expect(screen.getByLabelText('搜索模板')).toBeInTheDocument();
    expect(screen.getByRole('radio', {name: '已发布'})).toBeInTheDocument();
    expect(screen.getByRole('radio', {name: '测试中'})).toBeInTheDocument();

    /* 网格里是骨架（6 张），不是「没有符合筛选条件的模板」或整页空态。 */
    expect(
      container.querySelectorAll('.animate-pulse').length,
    ).toBeGreaterThanOrEqual(6);
    expect(screen.queryByText('没有符合筛选条件的模板')).not.toBeInTheDocument();
    expect(screen.queryByText('还没有已发布的模板')).not.toBeInTheDocument();
  });

  it('已发布档一张能用的都没有时，右栏是中性占位而不是「正在测试中」', () => {
    /* 已发布档里只有别人的测试中模板：能用的一张都没有，但当前档不是「测试中」，
       兜底文案不能把它们说成「这些模板正在测试中」。 */
    specState.current = OTHER_TESTING;
    renderLibrary();

    expect(screen.getByText('左侧选一个模板')).toBeInTheDocument();
    expect(screen.queryByText('这些模板正在测试中')).not.toBeInTheDocument();
  });

  it('测试中档没有能用的模板时，右栏仍说明「只有作者可以填表和生成」', async () => {
    testingState.current = OTHER_TESTING;
    const user = userEvent.setup();
    renderLibrary();

    await user.click(screen.getByRole('radio', {name: '测试中'}));

    expect(screen.getByText('这些模板正在测试中')).toBeInTheDocument();
    expect(screen.getByText('只有作者可以填表和生成。')).toBeInTheDocument();
    expect(screen.queryByText('左侧选一个模板')).not.toBeInTheDocument();
  });
});


describe('模板库：提交前置条件复核', () => {
  it('缺项变化或版本更新后，已打开的确认不再有效', () => {
    expect(confirmStillValid(0, 3, 3)).toBe(true);
    expect(confirmStillValid(1, 3, 3)).toBe(false);
    expect(confirmStillValid(0, 3, 4)).toBe(false);
  });

  it('筛选隐藏当前模板时保留右栏，清空筛选后填写还在', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await fillRequiredSlot(user);

    const search = screen.getByLabelText('搜索模板');
    await user.type(search, '不存在的模板');
    expect(screen.getByText(/当前模板被筛选隐藏/)).toBeInTheDocument();

    await user.clear(search);
    expect(screen.getByRole('button', {name: /生成视频/})).toBeEnabled();
  });
});


describe('模板库：按封装人筛选', () => {
  it('输入封装人只保留对应模板，清空后恢复全部', async () => {
    const user = userEvent.setup();
    const other: TemplateSpecOut = {
      ...SPEC,
      id: 's2',
      key: 'other-template',
      name: '另一模板',
      ownerId: 'u2',
      ownerName: '小明',
    };
    publishedState.extra = [other];
    renderLibrary();
    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
    expect(screen.getAllByText('另一模板').length).toBeGreaterThan(0);

    const ownerSearch = screen.getByLabelText('搜索封装人');
    await user.type(ownerSearch, '小明');
    expect(screen.queryAllByText('商品替换')).toHaveLength(0);
    expect(screen.getAllByText('另一模板').length).toBeGreaterThan(0);

    await user.clear(ownerSearch);
    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
    expect(screen.getAllByText('另一模板').length).toBeGreaterThan(0);
  });

  it('封装人筛空时显示筛选空态，清除筛选会连封装人一起清', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await user.type(screen.getByLabelText('搜索封装人'), '不存在的人');
    expect(screen.getByText('没有符合筛选条件的模板')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '清除筛选' }));
    expect(screen.queryByText('没有符合筛选条件的模板')).not.toBeInTheDocument();
    expect(screen.getByLabelText('搜索封装人')).toHaveValue('');
  });
});

describe('模板库：模型目录未就绪', () => {
  it('图片模板的模型查不到时禁用生成，不按视频提交', async () => {
    const user = userEvent.setup();
    const base = SPEC.latest!;
    specState.current = {...SPEC, latest: {...base, model: 'seedream-3'}};
    renderLibrary();
    await fillRequiredSlot(user);

    const button = screen.getByRole('button', {name: /模型目录未就绪/});
    expect(button).toBeDisabled();
    expect(createTaskMock).not.toHaveBeenCalled();
    expect(generateImageMock).not.toHaveBeenCalled();
  });
});

describe('模板库：右栏预估花费', () => {
  it('按选中的模板与版本取近 30 天预估', async () => {
    renderLibrary();

    expect(await screen.findByText('近 30 天预估 ¥12.34（3 次成功任务）')).toBeInTheDocument();
    /* 预估是「这个模板这一版这一模型」的：换任何一项都要重新问。 */
    expect(estimateState.calls.at(-1)).toEqual([
      'product-replace',
      3,
      'libtv-wan3-replacement',
    ]);
  });

  it('样本不足时说明暂无预估，不编造金额', async () => {
    estimateState.current = {
      isPending: false,
      error: null,
      data: {amountFen: null, samples: 0, scope: 'insufficient', convertedShare: 0, windowDays: 30},
    };
    renderLibrary();

    expect(await screen.findByText('近 30 天样本不足，暂无预估')).toBeInTheDocument();
    expect(screen.queryByText(/近 30 天预估/)).toBeNull();
  });

  it('回退到整个模板 / 含折算时把口径写在括号里', async () => {
    estimateState.current = {
      isPending: false,
      error: null,
      data: {amountFen: 1234, samples: 5, scope: 'key', convertedShare: 0.4, windowDays: 30},
    };
    renderLibrary();

    expect(
      await screen.findByText('近 30 天预估 ¥12.34（5 次成功任务，跨模型、跨版本，含折算）'),
    ).toBeInTheDocument();
  });

  it.each([
    ['model_key', '近 30 天预估 ¥12.34（5 次成功任务，跨版本）'],
    ['version', '近 30 天预估 ¥12.34（5 次成功任务，跨模型）'],
    ['model', '近 30 天预估 ¥12.34（5 次成功任务）'],
  ] as const)('scope=%s 时写明离当前选择有多远', async (scope, text) => {
    estimateState.current = {
      isPending: false,
      error: null,
      data: {amountFen: 1234, samples: 5, scope, convertedShare: 0, windowDays: 30},
    };
    renderLibrary();

    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it('多模型模板展示各模型区间，不随当前选中模型变', async () => {
    specState.current = {
      ...SPEC,
      latest: {
        ...SPEC.latest,
        allowedModels: [LIBTV.id, SECOND_VIDEO.id],
      },
    };
    modelsMock.mockImplementation((capability: string) =>
      capability === 'video' ? [LIBTV, SECOND_VIDEO] : [],
    );
    rangeState.current = {
      isPending: false,
      error: null,
      data: {
        models: [
          {
            model: LIBTV.id,
            amountFen: 1234,
            samples: 3,
            scope: 'model',
            convertedShare: 0,
          },
          {
            model: SECOND_VIDEO.id,
            amountFen: 2000,
            samples: 4,
            scope: 'model_key',
            convertedShare: 0.5,
          },
        ],
        windowDays: 30,
      },
    };
    renderLibrary();

    expect(
      await screen.findByText(
        '近 30 天预估 ¥12.34–¥20.00（2 个模型，7 次成功任务，含跨版本，含折算）',
      ),
    ).toBeInTheDocument();
    expect(rangeState.calls.at(-1)).toEqual([
      'product-replace',
      3,
      [LIBTV.id, SECOND_VIDEO.id],
    ]);
  });

  it('多模型里部分模型样本不足时写明覆盖范围', async () => {
    specState.current = {
      ...SPEC,
      latest: {
        ...SPEC.latest,
        allowedModels: [LIBTV.id, SECOND_VIDEO.id],
      },
    };
    modelsMock.mockImplementation((capability: string) =>
      capability === 'video' ? [LIBTV, SECOND_VIDEO] : [],
    );
    rangeState.current = {
      isPending: false,
      error: null,
      data: {
        models: [
          {model: LIBTV.id, amountFen: 1234, samples: 3, scope: 'model', convertedShare: 0},
          {
            model: SECOND_VIDEO.id,
            amountFen: null,
            samples: 1,
            scope: 'insufficient',
            convertedShare: 0,
          },
        ],
        windowDays: 30,
      },
    };
    renderLibrary();

    expect(
      await screen.findByText('近 30 天预估 ¥12.34（覆盖 1/2 个模型，3 次成功任务）'),
    ).toBeInTheDocument();
  });

  it('多模型全部样本不足时同样只说不编', async () => {
    specState.current = {
      ...SPEC,
      latest: {
        ...SPEC.latest,
        allowedModels: [LIBTV.id, SECOND_VIDEO.id],
      },
    };
    modelsMock.mockImplementation((capability: string) =>
      capability === 'video' ? [LIBTV, SECOND_VIDEO] : [],
    );
    rangeState.current = {
      isPending: false,
      error: null,
      data: {
        models: [
          {model: LIBTV.id, amountFen: null, samples: 0, scope: 'insufficient', convertedShare: 0},
          {
            model: SECOND_VIDEO.id,
            amountFen: null,
            samples: 0,
            scope: 'insufficient',
            convertedShare: 0,
          },
        ],
        windowDays: 30,
      },
    };
    renderLibrary();

    expect(await screen.findByText('近 30 天样本不足，暂无预估')).toBeInTheDocument();
  });

  it('接口不可用（mock / 端口未接）时按样本不足处理', async () => {
    estimateState.current = {isPending: false, error: new Error('端口未接'), data: undefined};
    renderLibrary();

    expect(await screen.findByText('近 30 天样本不足，暂无预估')).toBeInTheDocument();
  });

  it('还在算的时候先占住一行，不让右栏跳', async () => {
    estimateState.current = {isPending: true, error: null, data: undefined};
    renderLibrary();

    expect(await screen.findByText('预估花费计算中…')).toBeInTheDocument();
  });
});

describe('模板库：窄屏筛选收进弹层（2026-12-05 视觉重做）', () => {
  const originalMatchMedia = window.matchMedia;

  /* jsdom 里没有 matchMedia，useMediaQuery 会走 fallback。窄屏行为得显式装一个
     视口才验得到 —— 只让「窄屏」那条查询为真，桌面那条仍为假，页面按手机布局渲染。 */
  function stubNarrow() {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: (query: string) => ({
        matches: query.includes('max-width: 639px'),
        media: query,
        onchange: null,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }),
    });
  }

  afterEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: originalMatchMedia,
    });
  });

  beforeEach(() => {
    specState.current = {...SPEC, tagIds: ['tt-6036']};
  });

  it('窄屏不再平铺两行标签筛选，改由「筛选」按钮打开弹层', async () => {
    const user = userEvent.setup();
    stubNarrow();
    renderLibrary();

    /* 平铺的那两行不在页面里了 —— 390px 里它们会把作品区挤出屏幕。 */
    expect(screen.queryByRole('group', {name: '模板维度标签'})).toBeNull();

    await user.click(screen.getByRole('button', {name: /^筛选/}));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('group', {name: '模板维度标签'})).toBeInTheDocument();
  });

  it('选了标签后，筛选按钮上写得出筛了什么', async () => {
    const user = userEvent.setup();
    stubNarrow();
    renderLibrary();

    await user.click(screen.getByRole('button', {name: /^筛选/}));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', {name: /产品/}));

    /* 弹层开着时背景被 Modal 标了 inert（读屏与 getByRole 都进不去），
       所以先 Esc 关掉弹层 —— 顺带把关闭路径也验了 —— 再回头看触发按钮。 */
    await user.keyboard('{Escape}');

    /* 收起也要看得见自己筛了什么（与资产库 C4 同一口径）。 */
    await waitFor(() => {
      expect(screen.getByRole('button', {name: /^筛选/}).textContent).toContain('产品');
    });
  });
});

describe('模板库 · 参考视频单段上限', () => {
  const FLASH_MODEL = {
    ...LIBTV,
    id: 'libtv-seedance-2.5-flash',
    label: 'LibTV · Seedance 2.5 Flash',
    referenceLimits: {
      video: { maxCount: 5, minSeconds: 1, maxSeconds: 30, maxTotalSeconds: 30 },
    },
  };
  const specWithVideoSlot = (model: string): TemplateSpecOut => ({
    ...SPEC,
    latest: {
      ...SPEC.latest!,
      model,
      prompt: '把原片里的商品换成 {{Mixed 1}} 参考 {{slot:clip}}',
      slots: [
        ...(SPEC.latest!.slots ?? []),
        {
          key: 'clip',
          type: 'video',
          binding: 'user',
          minCount: 1,
          maxCount: 1,
          label: '参考视频',
          tagIds: [],
          position: 2,
        },
      ],
    },
  });

  it('按当前模型参考时长提示并禁用超限视频候选', async () => {
    const user = userEvent.setup();
    specState.current = specWithVideoSlot(FLASH_MODEL.id);
    modelsMock.mockImplementation((capability: string) =>
      capability === 'video' ? [FLASH_MODEL] : [],
    );
    videoItems.current = [
      { id: 'v21', name: '21.55秒.mp4', kind: 'video', durationSec: 21.55 },
      { id: 'v31', name: '31秒.mp4', kind: 'video', durationSec: 31 },
    ];
    renderLibrary();

    expect(await screen.findByText(/参考视频 1–30 秒/)).toBeInTheDocument();
    expect(screen.getByTitle(/31秒\.mp4/)).toBeDisabled();
    await user.click(screen.getByTitle('21.55秒.mp4'));
    await waitFor(() =>
      expect(screen.getByTitle('21.55秒.mp4').className).toContain(
        'border-primary-line',
      ),
    );
  });

  it('模型未声明秒数时按 15 秒兜底禁用 21.55s 素材', () => {
    specState.current = specWithVideoSlot(LIBTV.id);
    videoItems.current = [
      { id: 'v21', name: '21.55秒.mp4', kind: 'video', durationSec: 21.55 },
      { id: 'v10', name: '10秒.mp4', kind: 'video', durationSec: 10 },
    ];
    renderLibrary();

    expect(screen.getByText(/参考视频 1–15 秒/)).toBeInTheDocument();
    expect(screen.getByTitle(/21\.55秒\.mp4/)).toBeDisabled();
    expect(screen.getByTitle('10秒.mp4')).toBeEnabled();
  });
});

describe('模板库：日期排序与筛选', () => {
  it('卡片显示首次发布时间与最近更新时间，未公开显示占位', async () => {
    renderLibrary();
    const card = await screen.findByRole('button', {name: /商品替换/});
    const firstPublished = SPEC.firstPublishedAt as string;
    expect(within(card).getByText(`首次发布 ${formatDate(firstPublished)}`)).toBeInTheDocument();
    expect(within(card).getByText(`更新 ${formatDate(SPEC.updatedAt)}`)).toBeInTheDocument();
    expect(
      within(card).getByTitle(`首次发布 ${formatDateTime(firstPublished)}`),
    ).toBeInTheDocument();
    expect(
      within(card).getByTitle(`最近更新 ${formatDateTime(SPEC.updatedAt)}`),
    ).toBeInTheDocument();
  });

  it('首次发布时间为空时卡片仍显示占位，不隐藏这一行', async () => {
    specState.current = {...SPEC, firstPublishedAt: null};
    renderLibrary();
    const card = await screen.findByRole('button', {name: /商品替换/});
    expect(within(card).getByText('首次发布 —')).toBeInTheDocument();
    expect(within(card).getByTitle('首次发布 —')).toBeInTheDocument();
    expect(within(card).getByText(`更新 ${formatDate(SPEC.updatedAt)}`)).toBeInTheDocument();
  });

  it('默认按 -updatedAt 查询，切换排序发 -firstPublishedAt', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await waitFor(() => expect(publishedQueryCalls.length).toBeGreaterThan(0));
    expect(publishedQueryCalls.at(-1)?.options.sort).toBe('-updatedAt');

    await user.selectOptions(screen.getByLabelText('排序'), '-firstPublishedAt');

    await waitFor(() =>
      expect(publishedQueryCalls.at(-1)?.options.sort).toBe('-firstPublishedAt'),
    );
  });

  it('选择时间口径与起止日期后按本地自然日转 UTC 半开区间查询', async () => {
    const user = userEvent.setup();
    renderLibrary();
    await waitFor(() => expect(publishedQueryCalls.length).toBeGreaterThan(0));

    await user.selectOptions(screen.getByLabelText('日期字段'), 'firstPublishedAt');
    fireEvent.change(screen.getByLabelText('起始日期'), {target: {value: '2026-12-01'}});
    fireEvent.change(screen.getByLabelText('结束日期'), {target: {value: '2026-12-15'}});

    await waitFor(() => {
      const options = publishedQueryCalls.at(-1)?.options;
      expect(options?.dateField).toBe('firstPublishedAt');
      expect(options?.dateFrom).toBe(new Date(2026, 11, 1, 0, 0, 0, 0).toISOString());
      expect(options?.dateTo).toBe(new Date(2026, 11, 16, 0, 0, 0, 0).toISOString());
    });
  });

  it('只填起始日期不发 dateTo；起始晚于结束提示且不发日期', async () => {
    renderLibrary();
    await waitFor(() => expect(publishedQueryCalls.length).toBeGreaterThan(0));

    fireEvent.change(screen.getByLabelText('起始日期'), {target: {value: '2026-12-01'}});
    await waitFor(() => {
      const options = publishedQueryCalls.at(-1)?.options;
      expect(options?.dateFrom).toBe(new Date(2026, 11, 1, 0, 0, 0, 0).toISOString());
      expect(options?.dateTo).toBeUndefined();
    });

    fireEvent.change(screen.getByLabelText('结束日期'), {target: {value: '2026-11-30'}});

    expect(await screen.findByRole('alert')).toHaveTextContent('起始日期不能晚于结束日期');
    await waitFor(() => {
      const options = publishedQueryCalls.at(-1)?.options;
      expect(options?.dateField).toBeUndefined();
      expect(options?.dateFrom).toBeUndefined();
      expect(options?.dateTo).toBeUndefined();
    });
  });

  it('清除筛选把日期也清掉，但保留排序与日期字段', async () => {
    publishedState.emptyWhenFiltered = true;
    const user = userEvent.setup();
    renderLibrary();
    await waitFor(() => expect(publishedQueryCalls.length).toBeGreaterThan(0));

    await user.selectOptions(screen.getByLabelText('排序'), '-firstPublishedAt');
    await user.selectOptions(screen.getByLabelText('日期字段'), 'firstPublishedAt');
    fireEvent.change(screen.getByLabelText('起始日期'), {target: {value: '2026-12-01'}});

    await user.click(await screen.findByRole('button', {name: '清除筛选'}));

    await waitFor(() => {
      expect(screen.getByLabelText('起始日期')).toHaveValue('');
      const options = publishedQueryCalls.at(-1)?.options;
      expect(options?.sort).toBe('-firstPublishedAt');
      expect(options?.dateField).toBe('firstPublishedAt');
      expect(options?.dateFrom).toBeUndefined();
      expect(options?.dateTo).toBeUndefined();
    });
  });
});


describe('模板库 · 帧替换（候选帧面板 + compile/submit）', () => {
  const AGNES_IMAGE = {
    id: 'agnes-image-2.5-flash',
    label: 'Agnes · Image 2.5 Flash',
    capability: 'image',
    provider: 'agnes',
    isDefault: true,
    maxReferences: 4,
    referenceKinds: ['image'],
    paramSchema: {},
  };

  const FRAME_SPEC: TemplateSpecOut = {
    ...SPEC,
    id: 's-frame',
    key: 'frame-replace',
    name: '帧替换模板',
    latest: {
      version: 3,
      model: 'libtv-wan3-replacement',
      allowedModels: [],
      params: {durationSec: 5},
      prompt: '原片 {{Mixed 1}} 主图 {{Mixed 2}} 帧 {{Mixed 3}}',
      frameCandidateCount: 3,
      frameImageModel: 'agnes-image-2.5-flash',
      slots: [
        {
          key: 'source',
          type: 'video',
          binding: 'fixed',
          assetId: 'a9',
          minCount: 1,
          maxCount: 1,
          label: '原片',
          tagIds: [],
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
          tagIds: [],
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
          frame: {
            videoSlotKey: 'source',
            timeSec: 1.5,
            targetSlotKeys: ['hero'],
            prompt: '把背景换成海边',
          },
        },
      ],
    },
  };

  function frameBatch(overrides: Partial<FrameBatchOut> = {}): FrameBatchOut {
    return {
      id: 'b1',
      specKey: 'frame-replace',
      specVersion: 3,
      status: 'succeeded',
      imageModel: 'agnes-image-2.5-flash',
      candidateCount: 3,
      ownerId: 'u1',
      error: '',
      selections: {},
      frames: [
        {
          frameSlotKey: 'frame_1',
          frameIndex: 0,
          timeSec: 1.5,
          targetSlotKeys: ['hero'],
          prompt: '把背景换成海边',
          candidates: [
            {
              id: 'c1',
              frameSlotKey: 'frame_1',
              frameIndex: 0,
              candidateIndex: 0,
              status: 'succeeded',
              imageJobId: 'job-c1',
              mimeType: 'image/png',
              sizeBytes: 100,
              width: 32,
              height: 32,
              error: '',
              attempts: 0,
              createdAt: '2026-12-16T00:00:00Z',
              updatedAt: '2026-12-16T00:00:00Z',
            },
          ],
        },
      ],
      createdAt: '2026-12-16T00:00:00Z',
      expiresAt: '2099-01-01T00:00:00Z',
      ...overrides,
    };
  }

  function useFrameModels() {
    modelsMock.mockImplementation((capability: string) =>
      capability === 'video' ? [LIBTV] : [AGNES_IMAGE],
    );
  }

  beforeEach(() => {
    useFrameModels();
    compileMock.mockResolvedValue({
      version: 3,
      model: 'libtv-wan3-replacement',
      prompt: '原片 {{Mixed 1}} 主图 {{Mixed 2}} 帧 {{Mixed 3}}',
      params: {durationSec: 5, aspectRatio: '9:16'},
      referenceLibraryIds: ['a1'],
      textLibraryIds: [],
      frameReferenceIds: ['c1'],
    });
  });

  it('帧模板渲染帧槽候选面板；随机档禁用并提示；未选候选提交被拦截', async () => {
    const user = userEvent.setup();
    specState.current = FRAME_SPEC;
    renderLibrary();
    await fillRequiredSlot(user);

    expect(await screen.findByText('帧替换候选')).toBeInTheDocument();
    expect(screen.getByText('把背景换成海边')).toBeInTheDocument();
    expect(screen.getAllByText('含帧插槽的模板不支持随机档').length).toBeGreaterThan(0);
    const random = within(screen.getByRole('radiogroup', {name: '随机性'})).getByRole(
      'radio',
      {name: '随机'},
    );
    expect(random).toBeDisabled();
    expect(random).toHaveAttribute('title', '含帧插槽的模板不支持随机档');

    // 未选候选帧：点生成被拦截（不打开确认框、不调 compile）
    await user.click(screen.getByRole('button', {name: /生成视频/}));
    expect(await screen.findByText('请为每帧选择一张候选新帧')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(compileMock).not.toHaveBeenCalled();
    expect(createTaskMock).not.toHaveBeenCalled();
  });

  it('选中候选后 compile 带 frameSelections、提交 payload 带 frameReferenceIds、确认框含帧行', async () => {
    const user = userEvent.setup();
    specState.current = FRAME_SPEC;
    const version = FRAME_SPEC.latest!;
    const key = frameBatchStorageKey(
      FRAME_SPEC.key,
      version.version,
      frameSignature(version),
    );
    sessionStorage.setItem(key, 'b1');
    frameMockState.batch = frameBatch();
    renderLibrary();
    await fillRequiredSlot(user);

    const tile = await screen.findByRole('button', {name: '第 1 帧候选 1'});
    await user.click(tile);
    await waitFor(() =>
      expect(frameMockState.calls.select).toEqual([
        {batchId: 'b1', selections: {frame_1: 'c1'}},
      ]),
    );
    expect(tile).toHaveAttribute('aria-pressed', 'true');

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog', {name: '确认生成视频？'});
    expect(dialog).toHaveTextContent('帧替换 · 帧 1');
    expect(dialog).toHaveTextContent('已选候选（c1）');
    await user.click(within(dialog).getByRole('button', {name: '生成视频'}));

    await waitFor(() => expect(compileMock).toHaveBeenCalledTimes(1));
    const compilePayload = compileMock.mock.calls[0][0] as {
      key: string;
      payload: {frameSelections?: Record<string, string>; slotValues?: Record<string, string[]>};
    };
    expect(compilePayload.key).toBe('frame-replace');
    expect(compilePayload.payload.frameSelections).toEqual({frame_1: 'c1'});
    expect(compilePayload.payload.slotValues).toEqual({hero: ['a1']});

    await waitFor(() => expect(createTaskMock).toHaveBeenCalledTimes(1));
    const taskPayload = createTaskMock.mock.calls[0][0] as {
      frameReferenceIds?: string[];
      referenceLibraryIds?: string[];
    };
    expect(taskPayload.frameReferenceIds).toEqual(['c1']);
    expect(taskPayload.referenceLibraryIds).toEqual(['a1']);
  });

  it('sessionStorage 的批次 selections 恢复回填并进入 compile payload', async () => {
    const user = userEvent.setup();
    specState.current = FRAME_SPEC;
    const version = FRAME_SPEC.latest!;
    const key = frameBatchStorageKey(
      FRAME_SPEC.key,
      version.version,
      frameSignature(version),
    );
    sessionStorage.setItem(key, 'b1');
    frameMockState.batch = frameBatch({selections: {frame_1: 'c1'}});
    renderLibrary();
    await fillRequiredSlot(user);

    const tile = await screen.findByRole('button', {name: '第 1 帧候选 1'});
    await waitFor(() => expect(tile).toHaveAttribute('aria-pressed', 'true'));

    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog', {name: '确认生成视频？'});
    await user.click(within(dialog).getByRole('button', {name: '生成视频'}));
    await waitFor(() => expect(compileMock).toHaveBeenCalledTimes(1));
    const compilePayload = compileMock.mock.calls[0][0] as {
      payload: {frameSelections?: Record<string, string>};
    };
    expect(compilePayload.payload.frameSelections).toEqual({frame_1: 'c1'});
  });

  it('非帧模板不渲染帧候选面板，compile/submit 不带帧字段', async () => {
    const user = userEvent.setup();
    compileMock.mockResolvedValueOnce({
      version: 3,
      model: 'libtv-wan3-replacement',
      prompt: '把原片里的商品换成 {{Mixed 1}}',
      params: {durationSec: 5, aspectRatio: '9:16'},
      referenceLibraryIds: [],
      textLibraryIds: [],
    });
    renderLibrary();
    await fillRequiredSlot(user);
    expect(screen.queryByText('帧替换候选')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', {name: /生成视频/}));
    const dialog = await screen.findByRole('dialog', {name: '确认生成视频？'});
    await user.click(within(dialog).getByRole('button', {name: '生成视频'}));
    await waitFor(() => expect(compileMock).toHaveBeenCalledTimes(1));
    const compilePayload = compileMock.mock.calls[0][0] as {
      payload: {frameSelections?: unknown};
    };
    expect('frameSelections' in compilePayload.payload).toBe(false);
    await waitFor(() => expect(createTaskMock).toHaveBeenCalledTimes(1));
    const taskPayload = createTaskMock.mock.calls[0][0] as {
      frameReferenceIds?: unknown;
    };
    expect('frameReferenceIds' in taskPayload).toBe(false);
  });
});

describe('模板库：只看自己的', () => {
  it('已发布档勾选后只保留自己的模板，取消恢复全部', async () => {
    const user = userEvent.setup();
    publishedState.extra = [
      {...SPEC, id: 's9', key: 'other-pub', name: '别人的已发布模板', ownerId: 'u2', ownerName: '小明'},
    ];
    renderLibrary();

    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
    expect(screen.getAllByText('别人的已发布模板').length).toBeGreaterThan(0);

    const checkbox = screen.getByRole('checkbox', {name: '只看自己的'});
    expect(checkbox).not.toBeChecked();
    await user.click(checkbox);
    expect(checkbox).toBeChecked();
    /* 过滤走服务端：带着 mine 重新请求，不是只在前端藏卡片 */
    expect(publishedQueryCalls.at(-1)?.options.mine).toBe(true);

    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
    expect(screen.queryAllByText('别人的已发布模板')).toHaveLength(0);
    expect(screen.getByText('1 个模板')).toBeInTheDocument();

    await user.click(checkbox);
    expect(publishedQueryCalls.at(-1)?.options.mine).toBe(false);
    expect(screen.getAllByText('别人的已发布模板').length).toBeGreaterThan(0);
  });

  it('测试中档同样可用：只保留自己的，别人的测试中卡片被隐藏；切档保留勾选', async () => {
    const user = userEvent.setup();
    testingState.current = {...OTHER_TESTING, key: 'own-testing', name: '我的测试模板', ownerId: 'u1'};
    testingState.extra = [OTHER_TESTING];
    renderLibrary();

    await user.click(screen.getByRole('radio', {name: '测试中'}));
    const checkbox = screen.getByRole('checkbox', {name: '只看自己的'});
    expect(checkbox).toBeInTheDocument();
    expect(screen.getAllByText('我的测试模板').length).toBeGreaterThan(0);
    expect(screen.getAllByText('测试中的商品替换').length).toBeGreaterThan(0);

    await user.click(checkbox);
    expect(screen.getAllByText('我的测试模板').length).toBeGreaterThan(0);
    expect(screen.queryAllByText('测试中的商品替换')).toHaveLength(0);
    expect(screen.getByText('1 个模板')).toBeInTheDocument();

    /* 切回已发布，勾选状态保留，同样只显示自己的 */
    await user.click(screen.getByRole('radio', {name: '已发布'}));
    expect(screen.getByRole('checkbox', {name: '只看自己的'})).toBeChecked();
    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
    expect(screen.getByText('1 个模板')).toBeInTheDocument();
  });

  it('只看自己的导致筛空时显示筛选空态，清除筛选会取消勾选', async () => {
    const user = userEvent.setup();
    useSessionStore.setState({
      subject: {id: 'nobody', name: 'nobody', roles: [], permissions: []},
    });
    renderLibrary();
    await user.click(screen.getByRole('checkbox', {name: '只看自己的'}));
    expect(screen.getByText('没有符合筛选条件的模板')).toBeInTheDocument();
    expect(screen.queryByText('还没有已发布的模板')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', {name: '清除筛选'}));
    expect(screen.getByRole('checkbox', {name: '只看自己的'})).not.toBeChecked();
    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
  });
});

describe('模板库：测试中模板一键发布', () => {
  const OWN_TESTING: TemplateSpecOut = {
    ...OTHER_TESTING,
    id: 's3',
    key: 'own-testing',
    name: '我的测试模板',
    ownerId: 'u1',
    status: 'testing',
  };

  it('作者本人选中自己的测试中模板时，生成按钮下方出现一键发布，点击调用发布接口', async () => {
    const user = userEvent.setup();
    testingState.current = OWN_TESTING;
    renderLibrary();
    await user.click(screen.getByRole('radio', {name: '测试中'}));

    const generate = screen.getByRole('button', {name: '生成视频'});
    const publishBtn = screen.getByRole('button', {name: '一键发布'});
    /* 一键发布排在生成按钮之后（下方） */
    expect(
      generate.compareDocumentPosition(publishBtn) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    await user.click(publishBtn);
    await waitFor(() => expect(publishMock).toHaveBeenCalledTimes(1));
    expect(publishMock).toHaveBeenCalledWith({key: 'own-testing', expectedRevision: 1});
    expect(compileMock).not.toHaveBeenCalled();
  });

  it('不是自己的测试中模板、或已发布的模板都不显示一键发布', async () => {
    const user = userEvent.setup();
    testingState.current = OTHER_TESTING;
    renderLibrary();
    await user.click(screen.getByRole('radio', {name: '测试中'}));
    expect(screen.queryByRole('button', {name: '一键发布'})).not.toBeInTheDocument();

    await user.click(screen.getByRole('radio', {name: '已发布'}));
    expect(screen.getAllByText('商品替换').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', {name: '一键发布'})).not.toBeInTheDocument();
  });

  it('自己的测试中模板即使素材没填够也能一键发布', async () => {
    const user = userEvent.setup();
    testingState.current = {
      ...OWN_TESTING,
      latest: {...OWN_TESTING.latest!, slots: SPEC.latest!.slots},
    };
    renderLibrary();
    await user.click(screen.getByRole('radio', {name: '测试中'}));

    expect(screen.getByRole('button', {name: /还缺 1 项素材/})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: '一键发布'})).toBeEnabled();
  });

  it('一键发布失败时把后端原因显示在按钮下方', async () => {
    const user = userEvent.setup();
    publishMock.mockRejectedValueOnce(new Error('公开发布前需要设置展示案例'));
    testingState.current = OWN_TESTING;
    renderLibrary();
    await user.click(screen.getByRole('radio', {name: '测试中'}));

    await user.click(screen.getByRole('button', {name: '一键发布'}));
    expect(await screen.findByRole('alert')).toHaveTextContent('公开发布前需要设置展示案例');
  });
});
