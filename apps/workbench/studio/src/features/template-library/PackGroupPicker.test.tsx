import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryTagStatOut, SpecSlotOut } from '@/shared/api/schema';
import { PackGroupPicker } from './PackGroupPicker';

const { packsState, packsPending, packsTotal, packsError, tagsState, packCalls } =
  vi.hoisted(() => ({
    packsState: { current: [] as { id: string; name: string; memberCount?: number }[] },
    packsPending: { current: false },
    packsTotal: { current: undefined as number | undefined },
    packsError: { current: false },
  tagsState: { current: [] as LibraryTagStatOut[] },
  packCalls: [] as {
    tagIds?: string[];
    keyword?: string;
    mode?: 'any' | 'all';
    enabled: boolean;
  }[],
}));

vi.mock('@/entities/library/api/library.queries', () => ({
  useLibraryTags: () => ({ data: tagsState.current, isPending: false }),
  useLibraryPacks: (
    params: { tagIds?: string[]; keyword?: string; mode?: 'any' | 'all' },
    enabled = true,
  ) => {
    packCalls.push({ ...params, enabled });
    return {
      data: enabled && !packsPending.current
        ? {
            items: packsState.current,
            total: packsTotal.current ?? packsState.current.length,
          }
        : undefined,
      isPending: packsPending.current,
      isError: packsError.current,
      error: packsError.current ? new Error('boom') : null,
    };
  },
  useLibraryPack: () => ({ data: undefined }),
  useLibraryDetail: (id: string) => ({ data: { name: `素材-${id}` } }),
}));

const MEMBERS: SpecSlotOut[] = [
  {
    key: 'front',
    type: 'image',
    group: 'g1',
    tagIds: ['tag-front'],
    label: '正面图',
    minCount: 1,
    maxCount: 1,
  },
  {
    key: 'views',
    type: 'image',
    group: 'g1',
    tagIds: ['tag-views'],
    label: '三视图',
    minCount: 1,
    maxCount: 1,
  },
];

const TAGS: LibraryTagStatOut[] = [
  {
    id: 'tag-front',
    name: '正面图',
    parentId: 'tag-type',
    parentName: '产品图类型',
    assetCount: 2,
    childCount: 0,
    createdAt: '2026-11-09T10:00:00Z',
  },
  {
    id: 'tag-views',
    name: '三视图',
    parentId: 'tag-type',
    parentName: '产品图类型',
    assetCount: 2,
    childCount: 0,
    createdAt: '2026-11-09T10:00:00Z',
  },
  {
    id: 'tag-6036',
    name: '6036',
    parentId: 'tag-product',
    parentName: '产品',
    assetCount: 5,
    childCount: 0,
    createdAt: '2026-11-09T10:01:00Z',
  },
];

function props(overrides: Partial<Parameters<typeof PackGroupPicker>[0]> = {}) {
  return {
    label: '套图',
    members: MEMBERS,
    values: {},
    requiredCounts: {},
    canEditText: [],
    slotModes: {},
    textOf: () => '',
    onMode: vi.fn(),
    onText: vi.fn(),
    onPickPack: vi.fn(),
    onClear: vi.fn(),
    chips: [],
    ...overrides,
  };
}

beforeEach(() => {
  packsPending.current = false;
  packsTotal.current = undefined;
  packsError.current = false;
  packsState.current = [{ id: 'p1', name: '6036 黑', memberCount: 2 }];
  tagsState.current = TAGS;
  packCalls.length = 0;
});

async function openSearch(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: '搜索封装包' }));
  return screen.getByRole('searchbox', { name: '搜索套图的封装包' });
}

describe('封装容器 · 按包名搜索', () => {
  it('默认收起；图标展开后自动聚焦，收起再展开 keyword 保留', async () => {
    const user = userEvent.setup();
    render(<PackGroupPicker {...props()} />);

    expect(screen.queryByRole('searchbox', { name: '搜索套图的封装包' })).not.toBeInTheDocument();
    const toggle = screen.getByRole('button', { name: '搜索封装包' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');

    await user.click(toggle);
    const search = screen.getByRole('searchbox', { name: '搜索套图的封装包' });
    expect(document.activeElement).toBe(search);
    expect(screen.getByRole('button', { name: '收起搜索' })).toHaveAttribute('aria-expanded', 'true');
    await user.type(search, '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));

    await user.click(screen.getByRole('button', { name: '收起搜索' }));
    expect(screen.queryByRole('searchbox', { name: '搜索套图的封装包' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '搜索封装包' }));
    expect(screen.getByRole('searchbox', { name: '搜索套图的封装包' })).toHaveValue('6036');
  });

  it('点击图标展开后输入 keyword，防抖传给包列表，清空恢复', async () => {
    const user = userEvent.setup();
    render(<PackGroupPicker {...props()} />);

    const search = await openSearch(user);
    await user.type(search, '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));

    await user.clear(search);
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBeUndefined());
  });

  it('搜索不命中有专属空态，不再说「这批标签下还没有封装包」', async () => {
    const user = userEvent.setup();
    packsState.current = [];
    render(<PackGroupPicker {...props()} />);

    await user.type(await openSearch(user), '不存在');
    expect(await screen.findByText('没有符合搜索「不存在」的封装包。')).toBeInTheDocument();
    expect(screen.queryByText(/这批标签下还没有封装包/)).not.toBeInTheDocument();
  });

  it('请求还在飞时不误报「没有符合搜索」', async () => {
    const user = userEvent.setup();
    packsPending.current = true;
    render(<PackGroupPicker {...props()} />);

    await user.type(await openSearch(user), '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));
    expect(screen.getByText('正在读取封装包…')).toBeInTheDocument();
    expect(screen.queryByText(/没有符合搜索/)).not.toBeInTheDocument();
  });

  it('同容器搜索 pending 时保留旧包网格并叠加更新指示', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<PackGroupPicker {...props()} />);
    expect(screen.getByTitle('6036 黑（封装 · 2 张）')).toBeInTheDocument();

    packsPending.current = true;
    await user.type(await openSearch(user), '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));

    // 结果没回来：旧网格还在，不是一行「正在读取」
    expect(screen.getByTitle('6036 黑（封装 · 2 张）')).toBeInTheDocument();
    expect(screen.getByLabelText('正在更新封装包列表')).toBeInTheDocument();
    expect(screen.queryByText('正在读取封装包…')).not.toBeInTheDocument();

    packsState.current = [{ id: 'p2', name: 'T35 白', memberCount: 2 }];
    packsPending.current = false;
    rerender(<PackGroupPicker {...props()} />);

    expect(screen.getByTitle('T35 白（封装 · 2 张）')).toBeInTheDocument();
    expect(screen.queryByTitle('6036 黑（封装 · 2 张）')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('正在更新封装包列表')).not.toBeInTheDocument();
  });

  it('清空关键词 pending 时也保留旧网格', async () => {
    const user = userEvent.setup();
    render(<PackGroupPicker {...props()} />);
    const search = await openSearch(user);

    packsPending.current = true;
    await user.type(search, '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));
    expect(screen.getByTitle('6036 黑（封装 · 2 张）')).toBeInTheDocument();

    await user.clear(search);
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBeUndefined());
    expect(screen.getByTitle('6036 黑（封装 · 2 张）')).toBeInTheDocument();
    expect(screen.queryByText('正在读取封装包…')).not.toBeInTheDocument();
  });

  it('换容器 pending 不显示上一个容器的包，只显示读取态', async () => {
    const { rerender } = render(<PackGroupPicker {...props()} />);
    expect(screen.getByTitle('6036 黑（封装 · 2 张）')).toBeInTheDocument();

    packsPending.current = true;
    rerender(
      <PackGroupPicker
        {...props({ members: MEMBERS.map(member => ({ ...member, key: `${member.key}-2` })) })}
      />,
    );

    expect(screen.queryByTitle('6036 黑（封装 · 2 张）')).not.toBeInTheDocument();
    expect(screen.getByText('正在读取封装包…')).toBeInTheDocument();

    packsState.current = [{ id: 'p3', name: '新容器包', memberCount: 2 }];
    packsPending.current = false;
    rerender(
      <PackGroupPicker
        {...props({ members: MEMBERS.map(member => ({ ...member, key: `${member.key}-2` })) })}
      />,
    );
    expect(screen.getByTitle('新容器包（封装 · 2 张）')).toBeInTheDocument();
  });

  it('error 态仍然可见，不被旧网格盖掉', () => {
    packsError.current = true;
    packsPending.current = false;
    render(<PackGroupPicker {...props()} />);

    expect(screen.getByRole('alert')).toHaveTextContent('封装包读取失败');
    expect(screen.queryByTitle('6036 黑（封装 · 2 张）')).not.toBeInTheDocument();
  });

  it('包网格有与普通槽位一致的高度上限和内部滚动', () => {
    render(<PackGroupPicker {...props()} />);
    const grid = screen.getByTestId('pack-grid');
    expect(grid).toHaveClass('max-h-[188px]', 'overflow-y-auto');
  });

  it('搜索生效时截断提示不再建议「用搜索收窄」', async () => {
    const user = userEvent.setup();
    packsTotal.current = 150;
    render(<PackGroupPicker {...props()} />);
    expect(screen.getByText(/用标签或搜索收窄/)).toBeInTheDocument();

    await user.type(await openSearch(user), '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));
    expect(screen.getByText('共 150 个包，已显示前 1 个匹配结果')).toBeInTheDocument();
    expect(screen.queryByText(/用标签或搜索收窄/)).not.toBeInTheDocument();
  });

  it('没有候选标签时不显示搜索框，也不发包请求', () => {
    render(
      <PackGroupPicker
        {...props({
          members: MEMBERS.map(member => ({ ...member, tagIds: [] })),
        })}
      />,
    );

    expect(screen.queryByRole('searchbox', { name: '搜索套图的封装包' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '搜索封装包' })).not.toBeInTheDocument();
    expect(screen.getByText('这些槽位还没圈候选标签')).toBeInTheDocument();
    expect(packCalls.at(-1)?.enabled).toBe(false);
  });

  it('换模板（结构相同的另一个容器）也清空搜索词', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<PackGroupPicker {...props({ resetKey: 's1' })} />);
    await user.type(await openSearch(user), '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));

    rerender(<PackGroupPicker {...props({ resetKey: 's2' })} />);
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBeUndefined());
    expect(screen.getByRole('searchbox', { name: '搜索套图的封装包' })).toHaveValue('');
  });

  it('同一模板重新发布（resetKey 版本变化）也清空搜索词', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<PackGroupPicker {...props({ resetKey: 's1:1' })} />);
    await user.type(await openSearch(user), '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));

    rerender(<PackGroupPicker {...props({ resetKey: 's1:2' })} />);
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBeUndefined());
  });

  it('换容器成员后清空搜索词', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<PackGroupPicker {...props()} />);
    const search = await openSearch(user);
    await user.type(search, '6036');
    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBe('6036'));

    rerender(
      <PackGroupPicker
        {...props({
          members: MEMBERS.map(member => ({ ...member, key: `${member.key}-2` })),
        })}
      />,
    );

    await waitFor(() => expect(packCalls.at(-1)?.keyword).toBeUndefined());
    expect(screen.getByRole('searchbox', { name: '搜索套图的封装包' })).toHaveValue('');
  });
});

describe('封装容器 · 标签筛选折叠', () => {
  it('默认收起；展开后出现 TagFilter，收起仍保留已选摘要', async () => {
    const user = userEvent.setup();
    render(<PackGroupPicker {...props()} />);

    expect(screen.queryByRole('group', { name: '按标签筛选' })).not.toBeInTheDocument();
    const expand = screen.getByRole('button', { name: '展开标签筛选' });

    await user.click(expand);
    expect(screen.getByRole('group', { name: '按标签筛选' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '6036' }));
    expect(screen.getByRole('button', { name: '收起标签筛选' })).toHaveTextContent(
      '标签筛选 · 产品 / 6036',
    );

    await user.click(screen.getByRole('button', { name: '收起标签筛选' }));
    expect(screen.queryByRole('group', { name: '按标签筛选' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '展开标签筛选' })).toHaveTextContent(
      '产品 / 6036',
    );
  });

  it('折叠与展开传给后端的是同一组 tagIds/mode', async () => {
    const user = userEvent.setup();
    render(<PackGroupPicker {...props()} />);

    const before = packCalls.at(-1)!;
    await user.click(screen.getByRole('button', { name: '展开标签筛选' }));
    const expanded = packCalls.at(-1)!;
    expect(expanded.tagIds).toEqual(before.tagIds);
    expect(expanded.mode).toBe(before.mode);

    await user.click(screen.getByRole('button', { name: '6036' }));
    const filtered = packCalls.at(-1)!;
    expect(filtered.tagIds).toContain('tag-6036');
    expect(filtered.mode).toBe('all');

    await user.click(screen.getByRole('button', { name: '收起标签筛选' }));
    expect(packCalls.at(-1)?.tagIds).toEqual(filtered.tagIds);
    expect(packCalls.at(-1)?.mode).toBe('all');
  });

  it('没有可筛标签时整块折叠头都不画（搜索仍在）', () => {
    tagsState.current = TAGS.filter(tag => ['tag-front', 'tag-views'].includes(tag.id));
    render(<PackGroupPicker {...props()} />);

    expect(screen.queryByRole('button', { name: '展开标签筛选' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '搜索封装包' })).toBeInTheDocument();
    expect(screen.queryByRole('searchbox', { name: '搜索套图的封装包' })).not.toBeInTheDocument();
  });
});