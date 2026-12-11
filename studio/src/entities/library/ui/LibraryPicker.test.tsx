/**
 * 资产库选择器：确认时交回的**顺序**与**完整性**。
 *
 * 这两件事都不是视觉问题，而是数据问题：
 *
 * - 顺序就是提交顺序（文本引用里直接等于 `{{Text N}}` 的编号）；
 * - 翻页 / 搜索之后看不到的已选项，不能被当成「用户解绑了」。
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryAssetOut, LibraryTagStatOut } from '@/shared/api/schema';
import { LibraryPicker } from './LibraryPicker';

const { selection, tagState, selectionCalls, tagCalls, refetchMock } = vi.hoisted(() => ({
  selection: {
    items: [] as LibraryAssetOut[],
    total: 0,
    isPending: undefined as boolean | undefined,
    isPlaceholderData: false,
    isError: false,
    error: null as Error | null,
  },
  tagState: {
    data: [] as LibraryTagStatOut[],
    isPending: false,
    isError: false,
  },
  selectionCalls: [] as Record<string, unknown>[],
  tagCalls: [] as { options?: { enabled?: boolean } }[],
  refetchMock: vi.fn(),
}));

vi.mock('../api/library.queries', () => ({
  useLibrarySelection: (params: Record<string, unknown>) => {
    selectionCalls.push(params);
    return {
      data: { items: selection.items, total: selection.total },
      /* 只按用例显式给的状态返回。**不再**把 enabled=false 当 pending：
         真实 React Query 对「禁用但有缓存 data」的查询 isPending=false，
         之前的假契约掩盖了「excludeLoading 仍渲染缓存候选」的缺陷。 */
      isPending: selection.isPending ?? false,
      isPlaceholderData: selection.isPlaceholderData,
      isError: selection.isError,
      error: selection.error,
      refetch: refetchMock,
    };
  },
  useLibraryTags: (_scope: unknown, options?: { enabled?: boolean }) => {
    tagCalls.push({ options });
    return tagState;
  },
}));

const A: LibraryAssetOut = {
  id: 'a',
  name: '甲方简报.md',
  kind: 'text',
  origin: 'upload',
  ownerId: 'u1',
  visibility: 'personal',
  state: 'active',
  createdAt: '2026-11-01T00:00:00Z',
};
const B: LibraryAssetOut = { ...A, id: 'b', name: '乙方简报.md' };
const C: LibraryAssetOut = { ...A, id: 'c', name: '丙方简报.md' };

const TAG: LibraryTagStatOut = {
  id: 't1',
  name: '6036',
  parentName: '产品',
  depth: 2,
  assetCount: 3,
  createdAt: '2026-11-01T00:00:00Z',
};

function renderPicker(props: {
  value?: string[];
  valueItems?: LibraryAssetOut[];
  multiple?: boolean;
  enableTagFilter?: boolean;
  enableSelectAll?: boolean;
  maxSelection?: number;
  unavailableReason?: (asset: LibraryAssetOut) => string | null;
  excludeLibraryAssetIds?: string[];
  excludeLoading?: boolean;
  filterNote?: string;
  emptyDescription?: string;
}) {
  const onConfirm = vi.fn();
  render(
    <LibraryPicker
      open
      multiple={props.multiple}
      kinds={['text']}
      value={props.value}
      valueItems={props.valueItems}
      unavailableReason={props.unavailableReason}
      enableTagFilter={props.enableTagFilter}
      enableSelectAll={props.enableSelectAll}
      maxSelection={props.maxSelection}
      excludeLibraryAssetIds={props.excludeLibraryAssetIds}
      excludeLoading={props.excludeLoading}
      filterNote={props.filterNote}
      emptyDescription={props.emptyDescription}
      onClose={vi.fn()}
      onConfirm={onConfirm}
    />,
  );
  return onConfirm;
}

const card = (name: string) => screen.getByRole('button', { name: new RegExp(name) });

beforeEach(() => {
  selection.items = [];
  selection.total = 0;
  selection.isPending = undefined;
  selection.isPlaceholderData = false;
  selection.isError = false;
  selection.error = null;
  tagState.data = [];
  tagState.isPending = false;
  tagState.isError = false;
  selectionCalls.length = 0;
  tagCalls.length = 0;
  refetchMock.mockReset();
});

describe('LibraryPicker · 确认结果', () => {
  it('不在当前页的已选项不会丢：按 value 顺序原样带回', async () => {
    // 界面只查到 C，但用户之前绑的是 A、B（已翻页/被搜索过滤掉）
    selection.items = [C];
    selection.total = 1;
    const onConfirm = renderPicker({ value: ['a', 'b'], valueItems: [A, B] });

    await userEvent.setup().click(screen.getByRole('button', { name: '确认选择' }));

    expect(onConfirm).toHaveBeenCalledWith([A, B]);
  });

  it('新点进来的排在后面，不打乱已有编号', async () => {
    selection.items = [A, B, C];
    selection.total = 3;
    const onConfirm = renderPicker({ value: ['b'], valueItems: [B] });

    const user = userEvent.setup();
    await user.click(card('丙方简报'));
    await user.click(screen.getByRole('button', { name: '确认选择' }));

    expect(onConfirm).toHaveBeenCalledWith([B, C]);
  });

  it('取消勾选真的会移除（不能被 valueItems 的回显救回来）', async () => {
    selection.items = [A, B];
    selection.total = 2;
    const onConfirm = renderPicker({ value: ['a', 'b'], valueItems: [A, B] });

    const user = userEvent.setup();
    await user.click(card('甲方简报'));
    await user.click(screen.getByRole('button', { name: '确认选择' }));

    expect(onConfirm).toHaveBeenCalledWith([B]);
  });

  it('单选就是换一个，不把上一个一起带回去', async () => {
    selection.items = [A, B];
    selection.total = 2;
    const onConfirm = renderPicker({ multiple: false, value: ['a'], valueItems: [A] });

    const user = userEvent.setup();
    await user.click(card('乙方简报'));
    await user.click(screen.getByRole('button', { name: '确认选择' }));

    expect(onConfirm).toHaveBeenCalledWith([B]);
  });
});

describe('LibraryPicker · 不可选的项', () => {
  /* 调用方知道「为什么不能选」（已经属于别的封装），组件只负责把它说出来。
     只传一组禁用 id 的话，卡片上只能写「不可用」—— 用户看不出下一步该干什么。 */
  it('显示原因、点不动，且不会被选进去', async () => {
    const user = userEvent.setup();
    selection.items = [
      { ...A, id: 'taken', name: '已被收走的.png', kind: 'image', packName: '6036 黑' },
      { ...A, id: 'free', name: '还能选的.png', kind: 'image' },
    ];
    selection.total = 2;
    const onConfirm = vi.fn();
    render(
      <LibraryPicker
        open
        multiple
        kinds={['image']}
        unavailableReason={(asset) =>
          asset.packName ? `已在封装「${asset.packName}」里` : null
        }
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    const blocked = screen.getByRole('button', { name: /已被收走的/ });
    expect(blocked).toBeDisabled();
    // 原因就地显示在「它是什么类型」那一行：这时类型不重要，原因才是下一步
    expect(screen.getByText('已在封装「6036 黑」里')).toBeInTheDocument();

    await user.click(blocked);
    expect(onConfirm).not.toHaveBeenCalledWith(
      expect.arrayContaining([expect.objectContaining({ id: 'taken' })]),
    );

    await user.click(screen.getByRole('button', { name: /还能选的/ }));
    await user.click(screen.getByRole('button', { name: /确认/ }));
    const confirmed = onConfirm.mock.calls[0]?.[0] as LibraryAssetOut[];
    expect(confirmed.map((item) => item.id)).toEqual(['free']);
  });

  it('不传原因函数时一切照旧（可选）', async () => {
    const user = userEvent.setup();
    selection.items = [{ ...A, id: 'taken', name: '普通图.png', kind: 'image' }];
    selection.total = 1;
    const onConfirm = vi.fn();
    render(
      <LibraryPicker open multiple kinds={['image']} onClose={vi.fn()} onConfirm={onConfirm} />,
    );
    await user.click(screen.getByRole('button', { name: /普通图/ }));
    await user.click(screen.getByRole('button', { name: /确认/ }));
    expect((onConfirm.mock.calls[0]?.[0] as LibraryAssetOut[]).map((i) => i.id)).toEqual(['taken']);
  });
});

/* 上传入口是**可选能力**：只有传了 onUpload 的调用方（混剪）才看到它。
   其它 4 个调用点（封装、文本引用、生图、工作台）不传，界面必须和以前一模一样。 */
describe('LibraryPicker · 可选的本地上传入口', () => {
  it('不传 onUpload 时没有上传按钮', () => {
    render(<LibraryPicker open kinds={['video']} onClose={vi.fn()} onConfirm={vi.fn()} />);

    expect(screen.queryByRole('button', { name: /本地上传/ })).not.toBeInTheDocument();
  });

  it('传 onUpload 后出现按钮并触发回调', async () => {
    const onUpload = vi.fn();
    render(
      <LibraryPicker
        open
        kinds={['video']}
        onUpload={onUpload}
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    await userEvent.setup().click(screen.getByRole('button', { name: '本地上传' }));

    expect(onUpload).toHaveBeenCalledTimes(1);
  });

  it('给 uploadDisabledReason 时按钮禁用、title 是原因，点击不触发', () => {
    const onUpload = vi.fn();
    render(
      <LibraryPicker
        open
        kinds={['video']}
        onUpload={onUpload}
        uploadDisabledReason="需要资产库上传权限"
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    const button = screen.getByRole('button', { name: /本地上传/ });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('title', '需要资产库上传权限');

    fireEvent.click(button);
    expect(onUpload).not.toHaveBeenCalled();
  });
});

/**
 * 上传弹窗关掉后选择器还开着，`valueItems` 的播种只认 `open` —— 所以「上传成功
 * 自动进入已选」只能靠这个受控注入：按 revision 触发，按 id 合并，只增不减。
 */
describe('LibraryPicker · 受控已选注入（selectionAdditions）', () => {
  const V1: LibraryAssetOut = { ...A, id: 'v1', name: '新传视频.mp4', kind: 'video' };
  const V2: LibraryAssetOut = { ...A, id: 'v2', name: '再传视频.mp4', kind: 'video' };

  it('注入的资产出现在已选里，确认时随结果返回', async () => {
    const onConfirm = vi.fn();
    render(
      <LibraryPicker
        open
        multiple
        kinds={['video']}
        selectionAdditions={{ assets: [V1], revision: 1 }}
        onClose={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText('已选 1')).toBeInTheDocument();
    // footer 列出已选名称：不依赖列表里能不能看到这一条
    expect(screen.getByText('新传视频.mp4')).toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole('button', { name: '确认选择' }));

    expect(onConfirm).toHaveBeenCalledWith([V1]);
  });

  it('revision 增加时把新资产合并进已选，不覆盖已有项', () => {
    selection.items = [V1, V2];
    selection.total = 2;
    const onClose = vi.fn();
    const onConfirm = vi.fn();
    const view = render(
      <LibraryPicker
        open
        multiple
        kinds={['video']}
        selectionAdditions={{ assets: [V1], revision: 1 }}
        onClose={onClose}
        onConfirm={onConfirm}
      />,
    );
    expect(screen.getByText('已选 1')).toBeInTheDocument();

    view.rerender(
      <LibraryPicker
        open
        multiple
        kinds={['video']}
        selectionAdditions={{ assets: [V1, V2], revision: 2 }}
        onClose={onClose}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText('已选 2')).toBeInTheDocument();
  });

  it('同一 revision 重渲染不会把用户刚取消的已选再注入回来', async () => {
    selection.items = [V1];
    selection.total = 1;
    const onClose = vi.fn();
    const onConfirm = vi.fn();
    const view = render(
      <LibraryPicker
        open
        multiple
        kinds={['video']}
        selectionAdditions={{ assets: [V1], revision: 1 }}
        onClose={onClose}
        onConfirm={onConfirm}
      />,
    );
    expect(screen.getByText('已选 1')).toBeInTheDocument();

    // 用户在看得到的列表里取消勾选
    await userEvent.setup().click(screen.getByRole('button', { name: /新传视频/ }));
    expect(screen.getByText('已选 0')).toBeInTheDocument();

    view.rerender(
      <LibraryPicker
        open
        multiple
        kinds={['video']}
        selectionAdditions={{ assets: [V1], revision: 1 }}
        onClose={onClose}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText('已选 0')).toBeInTheDocument();
  });
});

/* 标签筛选是**可选能力**：只有传了 `enableTagFilter` 的调用方（混剪素材库）才看到，
   其它调用点不渲染、也不发标签词表请求（`useLibraryTags` 的 enabled=false）。 */
describe('LibraryPicker · 标签筛选（可选能力）', () => {
  it('默认不渲染标签下拉、不发标签词表请求，选择接口不带 tagIds', () => {
    renderPicker({});

    expect(screen.queryByLabelText('资产库标签')).not.toBeInTheDocument();
    expect(tagCalls.at(-1)?.options?.enabled).toBe(false);
    expect(selectionCalls.at(-1)).not.toHaveProperty('tagIds');
  });

  it('单词表为空时不显示空标签控件', () => {
    renderPicker({ enableTagFilter: true });

    expect(screen.queryByLabelText('资产库标签')).not.toBeInTheDocument();
  });

  it('选择标签后只带这一个 tagId 并回到第 1 页；选“全部标签”清除', async () => {
    tagState.data = [TAG];
    selection.items = [A];
    selection.total = 30; // 两页，便于验证翻页后回到第 1 页
    renderPicker({ enableTagFilter: true });
    const user = userEvent.setup();

    await user.click(screen.getByRole('button', { name: '下一页' }));
    expect(selectionCalls.at(-1)?.page).toBe(2);

    await user.selectOptions(screen.getByLabelText('资产库标签'), 't1');
    expect(selectionCalls.at(-1)).toMatchObject({ tagIds: ['t1'], page: 1 });

    await user.selectOptions(screen.getByLabelText('资产库标签'), '');
    expect(selectionCalls.at(-1)).not.toHaveProperty('tagIds');
  });

  it('与关键词、类型筛选同时下发', async () => {
    tagState.data = [TAG];
    selection.items = [A];
    selection.total = 1;
    renderPicker({ enableTagFilter: true });
    const user = userEvent.setup();

    await user.selectOptions(screen.getByLabelText('资产库标签'), 't1');
    await user.selectOptions(screen.getByLabelText('类型筛选'), 'text');
    await user.type(screen.getByLabelText('搜索素材'), '简报');

    await waitFor(() => {
      expect(selectionCalls.at(-1)).toMatchObject({
        tagIds: ['t1'],
        kind: 'text',
        keyword: '简报',
      });
    });
  });

  it('词表加载失败时下拉禁用并说明原因，不阻塞素材选择', async () => {
    tagState.isError = true;
    selection.items = [A];
    selection.total = 1;
    const onConfirm = renderPicker({ enableTagFilter: true });
    const user = userEvent.setup();

    const select = screen.getByLabelText('资产库标签');
    expect(select).toBeDisabled();
    expect(screen.getByRole('option', { name: '标签词表加载失败' })).toBeInTheDocument();

    await user.click(card('甲方简报'));
    await user.click(screen.getByRole('button', { name: '确认选择' }));
    expect(onConfirm).toHaveBeenCalledWith([A]);
  });

  it('标签筛选无结果时给出标签口径的空态', async () => {
    tagState.data = [TAG];
    renderPicker({ enableTagFilter: true });

    await userEvent.setup().selectOptions(screen.getByLabelText('资产库标签'), 't1');

    expect(screen.getByText('该标签下没有可加入的素材')).toBeInTheDocument();
  });

  it('标签下拉不显示计数', () => {
    tagState.data = [{ ...TAG, assetCount: 42 }];
    renderPicker({ enableTagFilter: true });

    expect(screen.getByRole('option', { name: '产品 / 6036' })).toBeInTheDocument();
    expect(screen.queryByText(/42/)).not.toBeInTheDocument();
  });
});

/* 全选只做**当前页**：不跨页一次全选；翻页后已选保留，可再次全选累计。 */
describe('LibraryPicker · 全选当前页（可选能力）', () => {
  it('默认不渲染全选按钮', () => {
    renderPicker({});

    expect(screen.queryByRole('button', { name: '全选本页' })).not.toBeInTheDocument();
  });

  it('只选当前页可选卡片；取消全选只移除当前页', async () => {
    selection.items = [A, B, C];
    selection.total = 3;
    renderPicker({
      enableSelectAll: true,
      unavailableReason: (asset) => (asset.id === 'b' ? '已在该位置' : null),
    });
    const user = userEvent.setup();

    await user.click(screen.getByRole('button', { name: '全选本页' }));
    expect(screen.getByText('已选 2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '取消全选本页' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '取消全选本页' }));
    expect(screen.getByText('已选 0')).toBeInTheDocument();
  });

  it('翻页后已选保留，可再次全选累计；取消只移除当前页', async () => {
    selection.items = [A, B];
    selection.total = 48;
    const onConfirm = renderPicker({ enableSelectAll: true });
    const user = userEvent.setup();

    await user.click(screen.getByRole('button', { name: '全选本页' }));
    expect(screen.getByText('已选 2')).toBeInTheDocument();

    selection.items = [C];
    await user.click(screen.getByRole('button', { name: '下一页' }));
    expect(screen.getByText('已选 2')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '全选本页' }));
    expect(screen.getByText('已选 3')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '取消全选本页' }));
    expect(screen.getByText('已选 2')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '确认选择' }));
    expect(onConfirm).toHaveBeenCalledWith([A, B]);
  });

  it('全选会超过上限时整次不生效并提示', async () => {
    selection.items = [A, B, C];
    selection.total = 3;
    renderPicker({ enableSelectAll: true, maxSelection: 2 });

    await userEvent.setup().click(screen.getByRole('button', { name: '全选本页' }));

    expect(screen.getByRole('alert')).toHaveTextContent('最多一次加入 2 条');
    expect(screen.getByText('已选 0')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认选择' })).toBeDisabled();
  });

  it('手动选择超过上限时不生效并提示', async () => {
    selection.items = [A, B, C];
    selection.total = 3;
    renderPicker({ maxSelection: 2 });
    const user = userEvent.setup();

    await user.click(card('甲方简报'));
    await user.click(card('乙方简报'));
    await user.click(card('丙方简报'));

    expect(screen.getByRole('alert')).toHaveTextContent('最多一次加入 2 条');
    expect(screen.getByText('已选 2')).toBeInTheDocument();
  });

  it('回显的已选已超上限时确认禁用并提示', () => {
    renderPicker({ valueItems: [A, B, C], maxSelection: 2 });

    expect(screen.getByRole('alert')).toHaveTextContent('最多一次加入 2 条');
    expect(screen.getByRole('button', { name: '确认选择' })).toBeDisabled();
  });
});

/* ---------------------------------------------------------------- T2：排除与提示 */

describe('LibraryPicker · 已添加排除与提示（可选能力）', () => {
  it('把排除集合原样下发给选择接口；不传则不带该参数', () => {
    renderPicker({ excludeLibraryAssetIds: ['a', 'b'] });

    expect(selectionCalls.at(-1)).toMatchObject({
      excludeLibraryAssetIds: ['a', 'b'],
    });
  });

  it('excludeLoading：不发选择请求，显示骨架而不是「空库」', () => {
    renderPicker({ excludeLoading: true });

    expect(selectionCalls.at(-1)?.enabled).toBe(false);
    expect(screen.queryByRole('button', { name: /甲方简报/ })).not.toBeInTheDocument();
    expect(screen.queryByText('资产库里还没有可用素材')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认选择' })).toBeDisabled();
  });

  it('excludeLoading 且有缓存候选：强制加载态、0 张卡片、全选与确认都禁用', () => {
    /* 回归：页面挂载时已预热过「无 exclude」的 selection 缓存。实时禁用查询
       不会清掉 data，React Query 的 isPending 也是 false —— 若只按 isPending
       分支，用户会在加载窗口里看到并选中已添加项。 */
    selection.items = [A, B];
    selection.total = 2;
    selection.isPending = false;

    renderPicker({ enableSelectAll: true, excludeLoading: true });

    expect(screen.queryByRole('button', { name: /甲方简报/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /乙方简报/ })).not.toBeInTheDocument();
    expect(screen.getByRole('status', { name: '正在加载候选素材' })).toBeInTheDocument();

    const selectAll = screen.getByRole('button', { name: '全选本页' });
    expect(selectAll).toBeDisabled();
    fireEvent.click(selectAll);
    expect(screen.getByText('已选 0')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认选择' })).toBeDisabled();
  });

  it('excludeLoading 结束后才按加载后的候选渲染（旧缓存不进入可选集合）', () => {
    selection.items = [A];
    selection.total = 1;
    selection.isPending = false;
    const view = render(
      <LibraryPicker
        open
        multiple
        kinds={['text']}
        enableSelectAll
        excludeLoading
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.queryByRole('button', { name: /甲方简报/ })).not.toBeInTheDocument();

    // 排除集合到位：查询恢复，候选换成排除后的结果
    selection.items = [C];
    selection.isPending = false;
    view.rerender(
      <LibraryPicker
        open
        multiple
        kinds={['text']}
        enableSelectAll
        excludeLoading={false}
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: /丙方简报/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /甲方简报/ })).not.toBeInTheDocument();
  });

  it('filterNote 渲染在列表上方（调用方始终传串则以固定行占位）', () => {
    renderPicker({ filterNote: '已隐藏 2 条已在该位置的素材' });

    expect(screen.getByText('已隐藏 2 条已在该位置的素材')).toBeInTheDocument();
  });

  it('不传 filterNote 时不渲染提示行', () => {
    renderPicker({});

    expect(screen.queryByText(/已隐藏/)).not.toBeInTheDocument();
  });

  it('emptyDescription 覆盖默认空态；标签空态优先', async () => {
    tagState.data = [TAG];
    renderPicker({ enableTagFilter: true, emptyDescription: '该位置可用的视频都已加入剪辑库' });

    // 没有标签时用调用方给的空态
    expect(screen.getByText('该位置可用的视频都已加入剪辑库')).toBeInTheDocument();

    await userEvent.setup().selectOptions(screen.getByLabelText('资产库标签'), 't1');

    expect(screen.getByText('该标签下没有可加入的素材')).toBeInTheDocument();
    expect(screen.queryByText('该位置可用的视频都已加入剪辑库')).not.toBeInTheDocument();
  });

  it('候选接口失败：显示错误与重试，不伪装成空库', async () => {
    selection.isError = true;
    selection.error = new Error('没有资产库读权限');
    renderPicker({});

    expect(screen.getByText(/没有资产库读权限/)).toBeInTheDocument();
    expect(screen.queryByText('资产库里还没有可用素材')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认选择' })).toBeDisabled();

    await userEvent.setup().click(screen.getByRole('button', { name: '重试' }));
    expect(refetchMock).toHaveBeenCalledTimes(1);
  });
});

/* T1 验收的两个收尾项：首载不因全选按钮出现而跳行高；翻页占位窗口不允许全选。 */
describe('LibraryPicker · 全选占位与翻页占位窗口', () => {
  it('无可选卡片时全选按钮仍占位但禁用（首载骨架→数据不跳行高）', () => {
    renderPicker({ enableSelectAll: true });

    expect(screen.getByRole('button', { name: '全选本页' })).toBeDisabled();
  });

  it('翻页 placeholderData 窗口内禁用全选，数据到页后才可用', async () => {
    selection.items = [A];
    selection.total = 48;
    selection.isPlaceholderData = true;
    const view = render(
      <LibraryPicker
        open
        multiple
        kinds={['text']}
        enableSelectAll
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    const stale = screen.getByRole('button', { name: '全选本页' });
    expect(stale).toBeDisabled();
    fireEvent.click(stale);
    expect(screen.getByText('已选 0')).toBeInTheDocument();

    // 请求落定：不再是占位数据
    selection.isPlaceholderData = false;
    view.rerender(
      <LibraryPicker
        open
        multiple
        kinds={['text']}
        enableSelectAll
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    const ready = screen.getByRole('button', { name: '全选本页' });
    expect(ready).toBeEnabled();
    await userEvent.setup().click(ready);
    expect(screen.getByText('已选 1')).toBeInTheDocument();
  });
});
