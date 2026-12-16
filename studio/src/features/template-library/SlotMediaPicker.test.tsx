import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryTagStatOut, SpecSlotOut } from '@/shared/api/schema';
import { SlotMediaPicker } from './SlotMediaPicker';
import { HOVER_PREVIEW_DELAY_MS } from '@/entities/library/ui/AssetHoverPreview';
import { referenceSecondsFor } from '@/entities/model/model/referenceLimits';

/**
 * 模板库填表页的槽位选择器：
 *
 * - 候选集是**槽位的标签**（作者圈的）—— 那圈定了素材范围；
 * - 界面上只列**这批素材身上实际有**的取值，一级维度行不显示；
 * - 候选集里的标签本身也不列 —— 它就是范围，点了等于没筛；
 * - 使用者的挑按维度**替换**候选集里那一维，不是叠加。
 *
 * 断言落在「发给后端的 tagIds」上 —— 那才是筛选语义真正发生的地方。
 */

const { selectionCalls, infiniteCalls, tagsData, itemsData, infiniteState } = vi.hoisted(() => ({
  selectionCalls: [] as { kind?: string; tagIds?: string[]; pageSize?: number; keyword?: string }[],
  infiniteCalls: [] as { pageSize?: number; enabled?: boolean; keyword?: string }[],
  tagsData: { current: [] as LibraryTagStatOut[] },
  itemsData: { current: [] as { id: string; name: string; kind: string; coverUrl?: string; durationSec?: number | null }[] },
  infiniteState: {
    current: null as null | {
      isError: boolean;
      hasNextPage: boolean;
      isFetchingNextPage: boolean;
      fetchNextPage: () => void;
    },
  },
}));

vi.mock('@/entities/library/api/library.queries', () => ({
  useLibraryTags: () => ({ data: tagsData.current, isPending: false }),
  useLibrarySelection: (params: {
    kind?: string;
    tagIds?: string[];
    pageSize?: number;
    keyword?: string;
  }) => {
    selectionCalls.push(params);
    /* 按 `pageSize` **真的截断**：不截断的话「还有 N 张」那条永远不出现，
       守卫会变成一句空话。`total` 是这一档标签下的总数。 */
    const size = params.pageSize ?? 24;
    return {
      data: { items: itemsData.current.slice(0, size), total: itemsData.current.length },
      isSuccess: true,
      isLoading: false,
    };
  },
  /* 「显示全部」按服务端单页上限翻页。mock 必须按 pageSize 真分页，
     否则「127 张点完还在不在」这条守卫测的是空气。 */
  useLibrarySelectionInfinite: (params: {
    kind?: string;
    tagIds?: string[];
    pageSize?: number;
    enabled?: boolean;
    keyword?: string;
  }) => {
    infiniteCalls.push(params);
    const size = params.pageSize ?? 100;
    const total = itemsData.current.length;
    const pages = params.enabled
      ? Array.from({length: Math.ceil(total / size)}, (_, index) => ({
          items: itemsData.current.slice(index * size, (index + 1) * size),
          page: index + 1,
          pageSize: size,
          total,
        }))
      : [];
    return {
      data: {pages},
      ...(infiniteState.current ?? {
        isError: false,
        hasNextPage: false,
        isFetchingNextPage: false,
        fetchNextPage: vi.fn(),
      }),
    };
  },
  /* 悬浮大图：这里只关心「有没有被调用」，字节由组件自己的用例验。 */
  /* 已选 chip（包槽位里选中的那张素材不在网格里，用 chip 显示）要读名字 */
  useLibraryDetail: (id: string) => ({data: {name: `素材-${id}`}}),
  useLibraryLargePreview: (assetId: string | null, enabled: boolean) => ({
    url: enabled && assetId ? `blob:${assetId}` : undefined,
    isPending: false,
  }),
}));

/** 两级：一级是维度（产品 / 角色），二级是取值（3030 / 菜菜）。 */
const TAGS: LibraryTagStatOut[] = [
  { id: 't1', name: '产品', assetCount: 7, childCount: 2, createdAt: '2026-11-09T10:01:00Z' },
  { id: 't2', name: '角色', assetCount: 3, childCount: 1, createdAt: '2026-11-09T10:02:00Z' },
  { id: 't11', name: '3030', parentId: 't1', parentName: '产品', depth: 2, assetCount: 5, childCount: 0, createdAt: '2026-11-09T10:04:00Z' },
  { id: 't21', name: '菜菜', parentId: 't2', parentName: '角色', depth: 2, assetCount: 3, childCount: 0, createdAt: '2026-11-09T10:06:00Z' },
];

function slotOf(extra: Partial<SpecSlotOut> = {}): SpecSlotOut {
  return {
    key: 'hero',
    type: 'image',
    binding: 'user',
    refMode: 'mixed',
    minCount: 1,
    maxCount: 1,
    label: '主图',
    position: 1,
    ...extra,
  };
}

beforeEach(() => {
  selectionCalls.length = 0;
  infiniteCalls.length = 0;
  tagsData.current = TAGS;
  itemsData.current = [];
  infiniteState.current = null;
});

/**
 * 展开标签区。
 *
 * 标签区**默认收起**（一格能列几十个取值，常驻着把素材网格顶到屏幕外），
 * 所以要看胶囊的用例都得先点开折叠头。
 */
async function expandTags(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', {name: '展开标签筛选'}));
}

describe('SlotMediaPicker · 候选集里再筛', () => {
  it('没挑标签时按槽位的候选集筛', () => {
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    expect(selectionCalls.at(-1)?.tagIds).toEqual(['t1']);
  });

  it('维度行不显示（那只是分组头，范围已由候选集定死）', () => {
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.queryByRole('group', {name: '维度标签'})).not.toBeInTheDocument();
  });

  it('只列这批素材身上实际有的取值（计数为 0 的不出现）', async () => {
    const user = userEvent.setup();
    tagsData.current = TAGS.map((tag) =>
      tag.id === 't21' ? { ...tag, assetCount: 0 } : tag,
    );
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await expandTags(user);
    const second = within(screen.getByRole('group', {name: '取值标签'}));
    expect(second.queryByRole('button', {name: '菜菜'})).not.toBeInTheDocument();
    expect(second.getByRole('button', {name: '3030'})).toBeInTheDocument();
  });

  it('候选集里的标签不列出来（它就是范围，点了等于没筛）', async () => {
    /* 候选集圈了「产品 / 3030」→ 素材已经是 3030；
       「3030」不该再是一个可点项，但同维度的兄弟值还得能挑。 */
    const user = userEvent.setup();
    tagsData.current = [
      ...TAGS,
      { id: 't12', name: 'T40', parentId: 't1', parentName: '产品', depth: 2, assetCount: 2, childCount: 0, createdAt: '2026-11-09T10:05:00Z' },
    ];
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t11']})} selected={[]} onChange={vi.fn()} />,
    );
    await expandTags(user);
    const second = within(screen.getByRole('group', {name: '取值标签'}));
    expect(second.queryByRole('button', {name: '3030'})).not.toBeInTheDocument();
    expect(second.getByRole('button', {name: 'T40'})).toBeInTheDocument();
  });

  it('同一维度：使用者的挑替换候选集里那一维', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await expandTags(user);
    const second = within(screen.getByRole('group', {name: '取值标签'}));
    await user.click(second.getByRole('button', {name: '3030'}));
    expect(selectionCalls.at(-1)?.tagIds).toEqual(['t11']);
  });

  it('跨维度：候选集那一维保留，使用者挑的加进来', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await expandTags(user);
    const second = within(screen.getByRole('group', {name: '取值标签'}));
    await user.click(second.getByRole('button', {name: '菜菜'}));
    expect(selectionCalls.at(-1)?.tagIds).toEqual(['t1', 't21']);
  });

  it('单选：再点另一个取值就是**替换**，不是追加', async () => {
    /* 回归：多选时逐个覆盖会让多个胶囊全高亮、却只筛出最后一档。
       单选下只剩后点的那一个（候选集那一维被替换掉）。 */
    const user = userEvent.setup();
    tagsData.current = [
      ...TAGS,
      { id: 't12', name: 'T40', parentId: 't1', parentName: '产品', depth: 2, assetCount: 2, childCount: 0, createdAt: '2026-11-09T10:05:00Z' },
    ];
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await expandTags(user);
    const second = within(screen.getByRole('group', {name: '取值标签'}));
    await user.click(second.getByRole('button', {name: '3030'}));
    await user.click(second.getByRole('button', {name: 'T40'}));
    expect(selectionCalls.at(-1)?.tagIds).toEqual(['t12']);
  });

  it('老模板（没圈标签）照样能挑，只是不能按标签收窄', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: []})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.getByText(/还没圈候选标签/)).toBeInTheDocument();
    expect(selectionCalls.at(-1)?.tagIds).toBeUndefined();
    // 没有范围时所有取值都能挑
    await expandTags(user);
    const second = within(screen.getByRole('group', {name: '取值标签'}));
    expect(second.getByRole('button', {name: '菜菜'})).toBeInTheDocument();
  });
});

/**
 * 标签区**默认收起**（2026-12-07 生产反馈：一格能列几十个取值，
 * 常驻着把素材网格整个顶到屏幕外，而这页的主角是素材本身）。
 */
describe('SlotMediaPicker · 标签区收起', () => {
  it('默认收起：胶囊不出现，但留一行可点的折叠头', () => {
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    /* 胶囊不该在 DOM 里 —— 这是「收起」的字面意思 */
    expect(screen.queryByRole('group', {name: '取值标签'})).not.toBeInTheDocument();
    /* 折叠头在：用户得知道还有标签筛选可用 */
    expect(screen.getByRole('button', {name: '展开标签筛选'})).toBeInTheDocument();
    expect(screen.getByText('标签筛选')).toBeInTheDocument();
  });

  it('点一下展开，再点一下收起', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );

    await expandTags(user);
    expect(screen.getByRole('group', {name: '取值标签'})).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '收起标签筛选'}));
    expect(screen.queryByRole('group', {name: '取值标签'})).not.toBeInTheDocument();
  });

  it('收起时也说得清现在筛在什么上（摘要带完整路径）', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await expandTags(user);
    await user.click(screen.getByRole('button', {name: '3030'}));
    await user.click(screen.getByRole('button', {name: '收起标签筛选'}));

    /* 摘要写「产品 / 3030」而不是光「3030」：截图里「正面图」「6036」
       并排，只写短名分不清是哪个维度的取值。 */
    expect(screen.getByText(/产品 \/ 3030/)).toBeInTheDocument();
  });

  it('这批素材身上一个标签都没有时，连折叠头都不画', () => {
    /* 画一个「标签筛选 ▸」点开是空的，用户只会以为这一格漏了功能。 */
    tagsData.current = TAGS.map((tag) => ({...tag, assetCount: 0}));
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.queryByRole('button', {name: '展开标签筛选'})).not.toBeInTheDocument();
    expect(screen.queryByText('标签筛选')).not.toBeInTheDocument();
  });

  it('有素材的标签全是候选集本身时，也不画折叠头', () => {
    /* 候选集圈的就是范围：这些标签再列出来点了等于没筛。
       折叠头若在，展开会是一行空白 —— 口径必须跟着 TagFilter 走。 */
    tagsData.current = [
      { id: 't1', name: '产品', assetCount: 7, childCount: 0, createdAt: '2026-11-09T10:01:00Z' },
    ];
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.queryByRole('button', {name: '展开标签筛选'})).not.toBeInTheDocument();
  });

  it('有素材的标签全是分组维度（不是叶子）时，也不画折叠头', () => {
    /* 一级维度只做分组，不能打在素材上 —— 列出来点不动。 */
    tagsData.current = [
      { id: 't1', name: '产品', assetCount: 7, childCount: 2, createdAt: '2026-11-09T10:01:00Z' },
    ];
    render(
      <SlotMediaPicker slot={slotOf({tagIds: []})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.queryByRole('button', {name: '展开标签筛选'})).not.toBeInTheDocument();
  });
});

/**
 * 搜索：槽位名旁边一枚图标，点开才有输入框。
 *
 * 搜的是**当前可选的那批**（候选集之内），不是全库 —— 全库搜出来的图
 * 这一格根本不能选。
 */
describe('SlotMediaPicker · 搜索素材', () => {
  it('默认只有一枚图标，点开才出输入框', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '搜索素材'}));
    expect(screen.getByRole('searchbox')).toBeInTheDocument();
  });

  it('搜索词进请求，但不越出这一格的可选范围', async () => {
    const user = userEvent.setup();
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await user.click(screen.getByRole('button', {name: '搜索素材'}));
    await user.type(screen.getByRole('searchbox'), 'T35');

    /* 防抖 300ms：等它过去再看 */
    await new Promise(resolve => setTimeout(resolve, 400));

    const last = selectionCalls.at(-1);
    expect(last?.keyword).toBe('T35');
    /* 候选集仍然生效：搜索是在这一格里找，不是全库找 */
    expect(last?.tagIds).toEqual(['t1']);
  });

  it('搜索没命中时说的是「没匹配上」，不是「这批素材没有」', async () => {
    const user = userEvent.setup();
    itemsData.current = [];
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t1']})} selected={[]} onChange={vi.fn()} />,
    );
    await user.click(screen.getByRole('button', {name: '搜索素材'}));
    await user.type(screen.getByRole('searchbox'), 'zzz');
    await new Promise(resolve => setTimeout(resolve, 400));

    expect(screen.getByText(/没有匹配「zzz」/)).toBeInTheDocument();
  });
});

describe('SlotMediaPicker · 一屏放不下时', () => {
  const many = (count: number) =>
    Array.from({ length: count }, (_, index) => ({
      id: `a${index}`,
      name: `图${index}.png`,
      kind: 'image',
    }));

  it('先取一屏，说清还有多少张，点一下取回来', async () => {
    /* 回归：之前只取前 24 张、没有下一页，标题却写着「共 30」——
       第 25 张以后在界面上根本不存在。 */
    const user = userEvent.setup();
    itemsData.current = many(30);
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t11']})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.getAllByTitle(/^图\d+\.png$/)).toHaveLength(24);

    await user.click(screen.getByRole('button', {name: /还有 6 张/}));
    expect(screen.getAllByTitle(/^图\d+\.png$/)).toHaveLength(30);
    /* 首屏查询仍是 24；「显示全部」走翻页查询，每页按服务端上限 100 */
    expect(selectionCalls.at(-1)?.pageSize).toBe(24);
    expect(infiniteCalls.at(-1)?.pageSize).toBe(100);
    expect(infiniteCalls.at(-1)?.enabled).toBe(true);
    expect(screen.queryByRole('button', {name: /还有/})).not.toBeInTheDocument();
  });
});

/**
 * 可选槽位：**不摆**「不填会怎样」的说明。
 *
 * 模板库右栏现在有「随机性」三档：可选槽位要么不出现（均衡档），
 * 要么出现但由系统/使用者挑（随机/自定义）。「不填则用：…」是
 * **填表页的旧形态** —— 同一件事说两遍，而且它描述的状态（不填）
 * 在新形态下已经不成立了。
 */
describe('SlotMediaPicker · 可选槽位', () => {
  it('可选槽位不摆「不填则用」的说明', () => {
    render(
      <SlotMediaPicker
        slot={slotOf({minCount: 0, emptyText: '主角是穿红裙的年轻女性'})}
        selected={[]}
        onChange={vi.fn()}
      />,
    );
    expect(screen.queryByText(/不填/)).not.toBeInTheDocument();
    expect(screen.queryByText(/可选：/)).not.toBeInTheDocument();
  });

  it('必填槽位标星，可选槽位不标星', () => {
    const {unmount} = render(
      <SlotMediaPicker slot={slotOf({minCount: 1})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.getByText('*')).toBeInTheDocument();
    unmount();

    render(
      <SlotMediaPicker slot={slotOf({minCount: 0})} selected={[]} onChange={vi.fn()} />,
    );
    expect(screen.queryByText('*')).not.toBeInTheDocument();
  });
});

/**
 * 悬浮大图：网格里的缩略图只有 360×240 的封面，看不清产品细节。
 * 悬停时另浮一张大图，**点一下仍然是选中**。
 */
describe('SlotMediaPicker · 悬浮大图', () => {
  const ITEMS = [
    { id: 'a1', name: 'T35黑色三视图', kind: 'image', coverUrl: 'https://x/1.jpg' },
    { id: 'a2', name: 'T35正面图', kind: 'image', coverUrl: 'https://x/2.jpg' },
  ];

  beforeEach(() => {
    itemsData.current = ITEMS;
  });

  it('悬停缩略图会浮出大图', async () => {
    vi.useFakeTimers();
    try {
      render(
        <SlotMediaPicker slot={slotOf({tagIds: []})} selected={[]} onChange={vi.fn()} />,
      );
      const thumb = screen.getByTitle('T35黑色三视图');
      fireEvent.mouseEnter(thumb, { clientX: 200, clientY: 200 });
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      expect(screen.getByAltText('T35黑色三视图')).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('点缩略图仍然是选中（浮层不接管点击）', async () => {
    vi.useFakeTimers();
    try {
      const onChange = vi.fn();
      render(
        <SlotMediaPicker slot={slotOf({tagIds: []})} selected={[]} onChange={onChange} />,
      );
      const thumb = screen.getByTitle('T35黑色三视图');
      fireEvent.mouseEnter(thumb, { clientX: 200, clientY: 200 });
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      /* 浮层确实出现了 —— 下面这一步才是「点了还能选中」的对照 */
      expect(screen.getByAltText('T35黑色三视图')).toBeInTheDocument();
      fireEvent.click(thumb);
      expect(onChange).toHaveBeenCalledWith(['a1']);
    } finally {
      vi.useRealTimers();
    }
  });

  it('鼠标移开就撤掉大图', async () => {
    vi.useFakeTimers();
    try {
      render(
        <SlotMediaPicker slot={slotOf({tagIds: []})} selected={[]} onChange={vi.fn()} />,
      );
      const thumb = screen.getByTitle('T35黑色三视图');
      fireEvent.mouseEnter(thumb, { clientX: 200, clientY: 200 });
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      expect(screen.getByAltText('T35黑色三视图')).toBeInTheDocument();
      fireEvent.mouseLeave(thumb);
      expect(screen.queryByAltText('T35黑色三视图')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('SlotMediaPicker · 显示全部', () => {
  it('127 张候选翻页取全，不再拿 pageSize=127 去撞后端的 100 上限', async () => {
    const user = userEvent.setup();
    itemsData.current = Array.from({length: 127}, (_, index) => ({
      id: `m${index}`,
      name: `素材-${index}`,
      kind: 'image',
    }));
    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t11']})} selected={[]} onChange={vi.fn()} />,
    );

    expect(screen.getByRole('button', {name: '还有 103 张 · 显示全部'})).toBeInTheDocument();
    await user.click(screen.getByRole('button', {name: '还有 103 张 · 显示全部'}));

    /* 第 127 张原本根本不在 DOM 里；点完还在才叫「显示全部」 */
    expect(screen.getByTitle('素材-126')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: '还有 103 张 · 显示全部'})).not.toBeInTheDocument();
    /* 首屏 24 张；翻页按 100 一页，任何一次请求都不能超过服务端上限 */
    expect(selectionCalls.every(call => (call.pageSize ?? 0) <= 100)).toBe(true);
  });
});


describe('SlotMediaPicker · 显示全部失败', () => {
  it('停止自动重发，并给出重试入口', async () => {
    const user = userEvent.setup();
    itemsData.current = Array.from({length: 127}, (_, index) => ({
      id: `m${index}`,
      name: `素材-${index}`,
      kind: 'image',
    }));
    const retry = vi.fn();
    infiniteState.current = {
      isError: true,
      hasNextPage: true,
      isFetchingNextPage: false,
      fetchNextPage: retry,
    };

    render(
      <SlotMediaPicker slot={slotOf({tagIds: ['t11']})} selected={[]} onChange={vi.fn()} />,
    );
    await user.click(screen.getByRole('button', {name: '还有 103 张 · 显示全部'}));

    expect(screen.getByRole('alert')).toHaveTextContent('加载更多失败');
    expect(retry).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', {name: '重试'}));
    expect(retry).toHaveBeenCalledTimes(1);
  });
});

describe('SlotMediaPicker · 模型参考视频时长', () => {
  const FLASH_LIMIT = {
    minSeconds: 1,
    maxSeconds: 30,
    maxTotalSeconds: 30,
    declared: true,
  };
  const VIDEO_SLOT = slotOf({ key: 'clip', type: 'video', label: '参考视频' });

  it('视频槽位显示模型参考时长并在单段超限时禁用素材', async () => {
    const user = userEvent.setup();
    itemsData.current = [
      { id: 'v21', name: '21.55秒.mp4', kind: 'video', durationSec: 21.55 },
      { id: 'v31', name: '31秒.mp4', kind: 'video', durationSec: 31 },
    ];
    const onChange = vi.fn();
    render(
      <SlotMediaPicker
        slot={VIDEO_SLOT}
        selected={[]}
        onChange={onChange}
        referenceLimit={FLASH_LIMIT}
      />,
    );

    expect(screen.getByText(/参考视频 1–30 秒/)).toBeInTheDocument();
    expect(screen.getByText(/单段 1–30 秒，同类合计 ≤ 30 秒/)).toBeInTheDocument();
    await user.click(screen.getByTitle('21.55秒.mp4'));
    expect(onChange).toHaveBeenCalledWith(['v21']);

    const blocked = screen.getByTitle(/31秒\.mp4/);
    expect(blocked).toBeDisabled();
    expect(blocked).toHaveAttribute('title', expect.stringContaining('超过 30 秒'));
    fireEvent.click(blocked);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it('未声明秒数时候选按 15 秒兜底禁用', async () => {
    const user = userEvent.setup();
    itemsData.current = [
      { id: 'v21', name: '21.55秒.mp4', kind: 'video', durationSec: 21.55 },
      { id: 'v10', name: '10秒.mp4', kind: 'video', durationSec: 10 },
    ];
    const onChange = vi.fn();
    render(
      <SlotMediaPicker
        slot={VIDEO_SLOT}
        selected={[]}
        onChange={onChange}
        referenceLimit={referenceSecondsFor(undefined, 'video')}
      />,
    );

    expect(screen.getByText(/参考视频 1–15 秒/)).toBeInTheDocument();
    expect(screen.getByTitle(/21\.55秒\.mp4/)).toBeDisabled();
    await user.click(screen.getByTitle('10秒.mp4'));
    expect(onChange).toHaveBeenCalledWith(['v10']);
  });
});
