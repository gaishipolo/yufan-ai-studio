import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutCategoryOut, MixcutTagOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { TaxonomyManagerModal } from './TaxonomyManagerModal';

const { removeMutate, updateMutate, tagUpdateMutate, toastMock } = vi.hoisted(() => ({
  removeMutate: vi.fn(),
  updateMutate: vi.fn(),
  tagUpdateMutate: vi.fn(),
  toastMock: vi.fn(),
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useCategoryMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: updateMutate, isPending: false },
    remove: { mutate: removeMutate, isPending: false },
  }),
  useTagMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: tagUpdateMutate, isPending: false },
    remove: { mutate: vi.fn(), isPending: false },
  }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_activity', name: '活动', sortOrder: 1, assetCount: 0, frameworkCount: 0 },
  { id: 'cat_front', name: '前段', sortOrder: 2, assetCount: 6, frameworkCount: 0 },
];

const TAGS: MixcutTagOut[] = [
  { id: 'tag_2', categoryId: 'cat_activity', name: 'test2', sortOrder: 1, assetCount: 0 },
  { id: 'tag_3', categoryId: 'cat_activity', name: 'test3', sortOrder: 2, assetCount: 0 },
];

describe('类别与标签管理', () => {
  beforeEach(() => {
    removeMutate.mockReset();
    updateMutate.mockReset();
    tagUpdateMutate.mockReset();
    toastMock.mockReset();
  });

  it('类别行显示标签数，删除时说明是标签在占用', async () => {
    const user = userEvent.setup();
    removeMutate.mockImplementation((_id: string, options?: { onError?: (error: unknown) => void; onSettled?: () => void }) => {
      options?.onError?.(
        new ApiError('仍有内容在使用，不能删除', 409, {
          assetCount: 0,
          frameworkCount: 0,
          tagCount: 2,
        }),
      );
      options?.onSettled?.();
    });

    render(
      <TaxonomyManagerModal
        open
        categories={CATEGORIES}
        tags={TAGS}
        onClose={vi.fn()}
      />,
    );

    const activityRow = screen.getAllByText('活动')[0].closest('li') as HTMLElement;
    expect(within(activityRow).getByText('0 素材 · 0 框架 · 2 标签')).toBeInTheDocument();

    await user.click(within(activityRow).getByRole('button', { name: '删除' }));
    const dialog = screen.getAllByRole('dialog').at(-1)!;
    expect(within(dialog).getByText('标签')).toBeInTheDocument();
    expect(within(dialog).getByText('2 个')).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: '删除' }));
    expect(toastMock).toHaveBeenCalledWith('仍有 2 个标签，不能删除；请先清空后再删');
  });

  it('默认不展开标签，点击类别后才显示该类别标签', async () => {
    const user = userEvent.setup();
    render(
      <TaxonomyManagerModal
        open
        categories={CATEGORIES}
        tags={TAGS}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText('点击左侧类别，查看和配置该类别的标签')).toBeInTheDocument();
    expect(screen.queryByText('test2')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^活动/ }));
    expect(screen.getByText('test2')).toBeInTheDocument();
    expect(screen.getByText('test3')).toBeInTheDocument();
    expect(screen.getByLabelText('在 活动 下新增标签')).toBeInTheDocument();
  });

  it('拖动类别到另一行会按新顺序提交排序值', () => {
    render(
      <TaxonomyManagerModal
        open
        categories={CATEGORIES}
        tags={TAGS}
        onClose={vi.fn()}
      />,
    );

    const handle = screen.getByLabelText('拖动 活动 排序');
    const targetRow = screen.getByText('前段').closest('li') as HTMLElement;
    const transfer = { effectAllowed: '', setData: vi.fn() };
    fireEvent.dragStart(handle, { dataTransfer: transfer });
    fireEvent.dragOver(targetRow, { dataTransfer: transfer });
    fireEvent.drop(targetRow, { dataTransfer: transfer });

    expect(updateMutate).toHaveBeenCalledWith(
      { id: 'cat_front', body: { sortOrder: 1 } },
      expect.any(Object),
    );
    expect(updateMutate).toHaveBeenCalledWith(
      { id: 'cat_activity', body: { sortOrder: 2 } },
      expect.any(Object),
    );
  });

  it('拖动标签会按新顺序提交标签排序值', async () => {
    const user = userEvent.setup();
    render(
      <TaxonomyManagerModal
        open
        categories={CATEGORIES}
        tags={TAGS}
        onClose={vi.fn()}
      />,
    );

    await user.click(screen.getByRole('button', { name: /^活动/ }));
    const handle = screen.getByLabelText('拖动 test2 排序');
    const targetRow = screen.getByText('test3').closest('li') as HTMLElement;
    const transfer = { effectAllowed: '', setData: vi.fn() };
    fireEvent.dragStart(handle, { dataTransfer: transfer });
    fireEvent.dragOver(targetRow, { dataTransfer: transfer });
    fireEvent.drop(targetRow, { dataTransfer: transfer });

    expect(tagUpdateMutate).toHaveBeenCalledWith(
      { id: 'tag_3', body: { sortOrder: 1 } },
      expect.any(Object),
    );
    expect(tagUpdateMutate).toHaveBeenCalledWith(
      { id: 'tag_2', body: { sortOrder: 2 } },
      expect.any(Object),
    );
  });
});