import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { FolderManagerModal } from './FolderManagerModal';

const { removeMutate, toastMock } = vi.hoisted(() => ({
  removeMutate: vi.fn(),
  toastMock: vi.fn(),
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useFolderMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: vi.fn(), isPending: false },
    remove: { mutate: removeMutate, isPending: false },
  }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

const FOLDERS: MixcutFolderOut[] = [
  { id: 'f_root', productId: 'prod_1', parentId: '', name: '外套', sortOrder: 1, assetCount: 3 },
];

describe('目录管理 · 非空目录删除的占用明细', () => {
  it('被拒时把子目录与素材数拼进提示，而不是只弹一句通用文案', async () => {
    const user = userEvent.setup();
    removeMutate.mockImplementationOnce(
      (_id: string, options: { onError: (error: unknown) => void; onSettled?: () => void }) => {
        options.onError(
          new ApiError('仍有内容在使用，不能删除', 40993, {
            kind: 'folder',
            childFolders: ['内衬', '纽扣'],
            assetCount: 3,
          }),
        );
        options.onSettled?.();
      },
    );
    render(
      <FolderManagerModal open productId="prod_1" folders={FOLDERS} onClose={vi.fn()} />,
    );

    await user.click(screen.getByRole('button', { name: '删除' }));
    const confirm = screen.getAllByRole('dialog').at(-1);
    expect(confirm).toBeDefined();
    await user.click(within(confirm as HTMLElement).getByRole('button', { name: '删除' }));

    expect(removeMutate).toHaveBeenCalledWith('f_root', expect.anything());
    expect(toastMock).toHaveBeenCalledWith(
      '仍有内容在使用，不能删除（子目录：内衬、纽扣；素材：3 条）',
    );
  });
});