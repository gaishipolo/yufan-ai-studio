import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { LibraryTagStatOut } from '@/shared/api/schema';
import { LibraryTagBar } from './LibraryTagBar';

/** 故意乱序：每一层各自要按 createdAt 排，不能照搬接口给的顺序。
 *  树是两级的：一级是维度（产品 / 角色），二级是取值（3030 / T40 / 菜菜）。 */
const TAGS: LibraryTagStatOut[] = [
  { id: 't21', name: '菜菜', parentId: 't2', parentName: '角色', depth: 2, assetCount: 3, childCount: 0, createdAt: '2026-11-09T10:06:00Z' },
  { id: 't2', name: '角色', assetCount: 3, childCount: 1, createdAt: '2026-11-09T10:02:00Z' },
  { id: 't12', name: 'T40', parentId: 't1', parentName: '产品', depth: 2, assetCount: 2, childCount: 0, createdAt: '2026-11-09T10:05:00Z' },
  { id: 't1', name: '产品', assetCount: 7, childCount: 2, createdAt: '2026-11-09T10:01:00Z' },
  { id: 't3', name: '音乐', assetCount: 2, childCount: 0, createdAt: '2026-11-09T10:03:00Z' },
  { id: 't11', name: '3030', parentId: 't1', parentName: '产品', depth: 2, assetCount: 5, childCount: 0, createdAt: '2026-11-09T10:04:00Z' },
  /* 0 条的维度与取值：展示层必须彻底隐藏（不折叠、不弱化）。 */
  { id: 't4', name: '场景', assetCount: 0, childCount: 1, createdAt: '2026-11-09T10:07:00Z' },
  { id: 't41', name: '机场', parentId: 't4', parentName: '场景', depth: 2, assetCount: 0, childCount: 0, createdAt: '2026-11-09T10:08:00Z' },
];

const ZERO_TAGS: LibraryTagStatOut[] = [
  { id: 'z1', name: '空维度', assetCount: 0, childCount: 1, createdAt: '2026-11-09T10:01:00Z' },
  { id: 'z11', name: '空取值', parentId: 'z1', parentName: '空维度', depth: 2, assetCount: 0, childCount: 0, createdAt: '2026-11-09T10:02:00Z' },
];

const rows = () => ({
  top: within(screen.getByRole('group', {name: '维度标签'})),
  second: within(screen.getByRole('group', {name: '取值标签'})),
});

function renderBar(selected: string[], onChange = vi.fn(), onClear = vi.fn()) {
  render(
    <LibraryTagBar tags={TAGS} selected={selected} onChange={onChange} onClear={onClear} />,
  );
  return { onChange, onClear };
}

describe('LibraryTagBar · 两级标签单选切换', () => {
  it('两行分别是维度 / 取值，各自按添加时间排序并带素材数', () => {
    renderBar([]);
    const { top, second } = rows();
    expect(top.getAllByRole('button').map((b) => b.textContent)).toEqual([
      '全部',
      '产品7',
      '角色3',
      '音乐2',
    ]);
    // 二级只显示短名，完整路径在 title 里（用户 2026-11-17 拍板）
    expect(second.getAllByRole('button').map((b) => b.textContent)).toEqual([
      '全部',
      '30305',
      'T402',
      '菜菜3',
    ]);
    expect(second.getByRole('button', {name: /^3030/})).toHaveAttribute(
      'title',
      expect.stringContaining('产品 / 3030'),
    );
  });

  it('取值行随选中的维度收窄：点了「产品」就只剩产品的取值', () => {
    renderBar(['t1']);
    const { second } = rows();
    expect(second.getAllByRole('button').map((b) => b.textContent)).toEqual([
      '全部',
      '30305',
      'T402',
    ]);
  });

  it('选了一个取值，父维度仍高亮，取值行只列该维度的取值', () => {
    renderBar(['t1', 't11']);
    const { top, second } = rows();
    expect(top.getByRole('button', {name: /^产品/})).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(second.getAllByRole('button').map((b) => b.textContent)).toEqual([
      '全部',
      '30305',
      'T402',
    ]);
  });

  it('点维度只选中它（URL 里存的是维度 id）', async () => {
    const user = userEvent.setup();
    const { onChange } = renderBar([]);
    await user.click(rows().top.getByRole('button', {name: /^产品/}));
    expect(onChange).toHaveBeenCalledWith(['t1']);
  });

  it('点取值会保留父维度（一级仍选中）', async () => {
    const user = userEvent.setup();
    const { onChange } = renderBar(['t1']);
    await user.click(rows().second.getByRole('button', {name: /3030/}));
    expect(onChange).toHaveBeenCalledWith(['t1', 't11']);
  });

it('直接点取值也会自动选中它的父维度', async () => {
    const user = userEvent.setup();
    const { onChange } = renderBar([]);
    await user.click(rows().second.getByRole('button', {name: /3030/}));
    expect(onChange).toHaveBeenCalledWith(['t1', 't11']);
  });

  it('再点已选取值只取消取值，父维度保留', async () => {
    const user = userEvent.setup();
    const { onChange } = renderBar(['t1', 't11']);
    await user.click(rows().second.getByRole('button', {name: /3030/}));
    expect(onChange).toHaveBeenCalledWith(['t1']);
  });

  it('点另一个一级维度会替换当前维度并清掉取值', async () => {
    const user = userEvent.setup();
    const { onChange } = renderBar(['t1', 't11']);
    await user.click(rows().top.getByRole('button', {name: /^角色/}));
    expect(onChange).toHaveBeenCalledWith(['t2']);
  });

  it('两行都是「行标题 → 搜索框 → 全部」，输入框上下对齐', () => {
    renderBar([]);
    for (const [rowName, searchName] of [
      ['维度标签', '搜索维度标签'],
      ['取值标签', '搜索取值标签'],
    ] as const) {
      const row = within(screen.getByRole('group', {name: rowName}));
      const input = row.getByRole('searchbox', {name: searchName});
      expect(input.previousElementSibling?.tagName).toBe('SPAN');
      // 搜索框后面紧跟「全部」按钮
      expect(input.nextElementSibling?.textContent).toBe('全部');
    }
  });

  it('每行各自搜索，只过滤本行', async () => {
    const user = userEvent.setup();
    renderBar([]);
    const { top, second } = rows();
    await user.type(top.getByRole('searchbox', {name: '搜索维度标签'}), '音');
    expect(top.queryByRole('button', {name: /^产品/})).not.toBeInTheDocument();
    expect(top.getByRole('button', {name: /^音乐/})).toBeInTheDocument();
    expect(second.getByRole('button', {name: /3030/})).toBeInTheDocument();
  });

  it('每一行的「全部」都清空所有层级（不再只清自己那一层）', async () => {
    const user = userEvent.setup();
    const { onClear } = renderBar(['t1']);
    const { top, second } = rows();
    await user.click(top.getByRole('button', {name: '全部标签'}));
    await user.click(second.getByRole('button', {name: '全部标签（取值行）'}));
    expect(onClear).toHaveBeenCalledTimes(2);
  });

  it('没有任何选中时，「全部」是按下的', () => {
    renderBar([]);
    expect(rows().top.getByRole('button', {name: '全部标签'})).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('没有标签时给一句说明，而不是留一块空白', () => {
    render(<LibraryTagBar tags={[]} selected={[]} onChange={vi.fn()} onClear={vi.fn()} />);
    expect(screen.getByText(/还没有标签/)).toBeInTheDocument();
  });
});

describe('LibraryTagBar · 收起态（2026-12-05 UX 评审 C4）', () => {
  it('收起时两行都不画，但已选标签的摘要要留着', async () => {
    const user = userEvent.setup();
    render(
      <LibraryTagBar
        tags={TAGS}
        selected={['t1', 't11']}
        onChange={vi.fn()}
        onClear={vi.fn()}
        defaultOpen={false}
      />,
    );

    // 收起时维度/取值两行都不占版面
    expect(screen.queryByRole('group', { name: '维度标签' })).toBeNull();
    expect(screen.queryByRole('group', { name: '取值标签' })).toBeNull();

    // 收起也要看得见筛了什么，否则用户以为筛选没生效
    expect(screen.getByText('产品 · 产品 / 3030')).toBeInTheDocument();

    const toggle = screen.getByRole('button', { name: '标签筛选' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');

    await user.click(toggle);

    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('group', { name: '维度标签' })).toBeInTheDocument();
  });
});

describe('LibraryTagBar · 0 条标签彻底隐藏', () => {
  it('0 条维度与取值都不渲染（「全部」类别同样），也没有「N 个 0 条」入口', () => {
    renderBar([]);
    const { top, second } = rows();

    expect(top.queryByRole('button', { name: /^场景/ })).not.toBeInTheDocument();
    expect(second.queryByRole('button', { name: /机场/ })).not.toBeInTheDocument();
    // 有素材的照常显示
    expect(top.getByRole('button', { name: /^产品/ })).toBeInTheDocument();
    expect(screen.queryByText(/0 条/)).not.toBeInTheDocument();
  });

  it('全部为 0 时显示「暂无可筛选标签」中性空态', () => {
    render(
      <LibraryTagBar tags={ZERO_TAGS} selected={[]} onChange={vi.fn()} onClear={vi.fn()} />,
    );

    expect(screen.getByText('暂无可筛选标签')).toBeInTheDocument();
    expect(
      rows().top.queryByRole('button', { name: /空维度/ }),
    ).not.toBeInTheDocument();
    expect(
      rows().second.queryByRole('button', { name: /空取值/ }),
    ).not.toBeInTheDocument();
  });

  it('加载时两行固定高度骨架，且外层是固定高度内部滚动容器', () => {
    render(
      <LibraryTagBar tags={[]} selected={[]} busy onChange={vi.fn()} onClear={vi.fn()} />,
    );

    const box = screen.getByTestId('tag-bar-scroll');
    expect(box.className).toContain('h-60');
    expect(box.className).toContain('sm:h-32');
    expect(box.className).toContain('overflow-y-auto');

    const skeleton = within(box).getAllByTestId('tag-skeleton-row');
    expect(skeleton).toHaveLength(2);
    for (const row of skeleton) {
      expect(row.className).toContain('min-h-[30px]');
    }
    expect(screen.queryByText('标签加载中…')).not.toBeInTheDocument();
    expect(screen.queryByText(/还没有标签/)).not.toBeInTheDocument();
  });

  it('错误态与空态也画在同一个固定高度容器里（高度不随状态变）', () => {
    const view = render(
      <LibraryTagBar
        tags={[]}
        selected={[]}
        onChange={vi.fn()}
        onClear={vi.fn()}
        error={new Error('标签 503')}
      />,
    );
    const errorBox = screen.getByTestId('tag-bar-scroll');
    expect(within(errorBox).getByText('标签加载失败')).toBeInTheDocument();
    view.unmount();

    render(
      <LibraryTagBar tags={ZERO_TAGS} selected={[]} onChange={vi.fn()} onClear={vi.fn()} />,
    );
    const emptyBox = screen.getByTestId('tag-bar-scroll');
    expect(within(emptyBox).getByText('暂无可筛选标签')).toBeInTheDocument();
  });

  it('收起态不渲染固定高度容器（保持收起后的原高度）', () => {
    render(
      <LibraryTagBar
        tags={TAGS}
        selected={[]}
        onChange={vi.fn()}
        onClear={vi.fn()}
        defaultOpen={false}
      />,
    );

    expect(screen.queryByTestId('tag-bar-scroll')).not.toBeInTheDocument();
  });

  it('错误态显示原因与重试，不伪装成空词表', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <LibraryTagBar
        tags={[]}
        selected={[]}
        onChange={vi.fn()}
        onClear={vi.fn()}
        error={new Error('标签 503')}
        onRetry={onRetry}
      />,
    );

    expect(screen.getByText('标签加载失败')).toBeInTheDocument();
    expect(screen.getByText('标签 503')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/还没有标签/)).not.toBeInTheDocument();
  });
});
