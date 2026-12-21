import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ComponentProps } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import { MixcutTagBar } from './MixcutTagBar';

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'c1', name: '有素材类别', sortOrder: 1, assetCount: 2 },
  { id: 'c2', name: '空类别', sortOrder: 2, assetCount: 0 },
];

const TAGS: MixcutTagOut[] = [
  { id: 't1', categoryId: 'c1', name: '有素材', sortOrder: 1, assetCount: 2 },
  { id: 't2', categoryId: 'c1', name: '空标签', sortOrder: 2, assetCount: 0 },
];

function renderBar(overrides: Partial<ComponentProps<typeof MixcutTagBar>> = {}) {
  return render(
    <MixcutTagBar
      categories={CATEGORIES}
      tags={TAGS}
      categoryId="all"
      unclassifiedId="unclassified"
      selectedTagId={null}
      unclassifiedCount={0}
      scopeCategoryTotal={2}
      onCategoryChange={vi.fn()}
      onTagChange={vi.fn()}
      {...overrides}
    />,
  );
}

function tagGroup() {
  return screen.getByRole('group', { name: '标签筛选' });
}

describe('标签筛选 · 零计数折叠与弱化', () => {
  it('零计数标签默认收起，展开后弱化显示，可再收起', async () => {
    const user = userEvent.setup();
    renderBar();

    expect(within(tagGroup()).queryByRole('button', { name: /^空标签/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /显示 1 个 0 条标签/ }));

    expect(within(tagGroup()).getByRole('button', { name: /^空标签/ })).toHaveClass('opacity-60');
    expect(within(tagGroup()).getByRole('button', { name: /^有素材/ })).not.toHaveClass(
      'opacity-60',
    );

    await user.click(screen.getByRole('button', { name: '收起 0 条标签' }));
    expect(within(tagGroup()).queryByRole('button', { name: /^空标签/ })).not.toBeInTheDocument();
  });

  it('当前范围全是 0 条标签时只给说明，不铺一墙空标签', () => {
    renderBar({
      tags: TAGS.map((tag) => ({ ...tag, assetCount: 0 })),
      categories: CATEGORIES.map((category) => ({ ...category, assetCount: 0 })),
      scopeCategoryTotal: 0,
    });

    expect(within(tagGroup()).getByText('当前范围还没有打过标签的素材')).toBeInTheDocument();
    expect(within(tagGroup()).queryByRole('button', { name: /^有素材/ })).not.toBeInTheDocument();
    expect(within(tagGroup()).queryByRole('button', { name: /^空标签/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /显示 .* 0 条标签/ })).not.toBeInTheDocument();
  });

  it('换类别后 0 条标签重新收起', async () => {
    const user = userEvent.setup();
    const view = renderBar();
    await user.click(screen.getByRole('button', { name: /显示 1 个 0 条标签/ }));
    expect(within(tagGroup()).getByRole('button', { name: /^空标签/ })).toBeInTheDocument();

    view.rerender(
      <MixcutTagBar
        categories={CATEGORIES}
        tags={TAGS}
        categoryId="c1"
        unclassifiedId="unclassified"
        selectedTagId={null}
        unclassifiedCount={0}
        scopeCategoryTotal={2}
        onCategoryChange={vi.fn()}
        onTagChange={vi.fn()}
      />,
    );

    expect(within(tagGroup()).queryByRole('button', { name: /^空标签/ })).not.toBeInTheDocument();
  });

  it('选中的零计数标签不会因为折叠消失', () => {
    renderBar({ selectedTagId: 't2' });

    expect(within(tagGroup()).getByRole('button', { name: /^空标签/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('零计数类别只弱化，不隐藏', () => {
    renderBar();

    const categoryGroup = screen.getByRole('group', { name: '类别筛选' });
    expect(within(categoryGroup).getByRole('button', { name: /^空类别/ })).toHaveClass(
      'opacity-60',
    );
    expect(within(categoryGroup).getByRole('button', { name: /^有素材类别/ })).not.toHaveClass(
      'opacity-60',
    );
  });
});

describe('标签筛选 · 清除入口', () => {
  it('有类别或标签筛选时给出清除入口，先清标签再清类别', async () => {
    const user = userEvent.setup();
    const onCategoryChange = vi.fn();
    const onTagChange = vi.fn();
    renderBar({ categoryId: 'c1', selectedTagId: 't1', onCategoryChange, onTagChange });

    await user.click(screen.getByRole('button', { name: '清除筛选' }));

    expect(onTagChange).toHaveBeenCalledWith(null);
    expect(onCategoryChange).toHaveBeenCalledWith('');
    expect(onTagChange.mock.invocationCallOrder[0]).toBeLessThan(
      onCategoryChange.mock.invocationCallOrder[0]!,
    );
  });

  it('没有筛选时不出现清除入口', () => {
    renderBar();

    expect(screen.queryByRole('button', { name: '清除筛选' })).not.toBeInTheDocument();
  });
});