import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { FolderManagerModal } from './FolderManagerModal';

const { removeMutate, updateMutate, toastMock } = vi.hoisted(() => ({
  removeMutate: vi.fn(),
  updateMutate: vi.fn(),
  toastMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useFolderMutations: () => ({
    create: { mutate: vi.fn(), isPending: false },
    update: { mutate: updateMutate, isPending: false },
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

describe('目录管理 · 排序提交时机', () => {
  /**
   * 弹窗打开时用 0ms 定时器把焦点移到 dialog；先等它跑完，
   * 否则测试里的操作会被这次抢焦点打断，测的就不是排序提交了。
   */
  async function renderAndFocusSortInput() {
    render(
      <FolderManagerModal open productId="prod_1" folders={FOLDERS} onClose={vi.fn()} />,
    );
    await new Promise((resolve) => setTimeout(resolve, 0));
    return screen.getByRole('spinbutton', { name: '外套 排序' }) as HTMLInputElement;
  }

  it('排序输入不在每次按键就发请求，失焦后只提交一次', async () => {
    const user = userEvent.setup();
    const input = await renderAndFocusSortInput();

    await user.clear(input);
    await user.type(input, '12');
    expect(updateMutate).not.toHaveBeenCalled();

    await user.tab();
    expect(updateMutate).toHaveBeenCalledTimes(1);
    expect(updateMutate).toHaveBeenCalledWith(
      { id: 'f_root', body: { sortOrder: 12 } },
      expect.anything(),
    );
  });

  it('回车提交一次，值没有变化时不发请求', async () => {
    const user = userEvent.setup();
    const input = await renderAndFocusSortInput();

    await user.clear(input);
    await user.type(input, '1{Enter}');
    expect(updateMutate).not.toHaveBeenCalled();

    await user.clear(input);
    await user.type(input, '8{Enter}');
    expect(updateMutate).toHaveBeenCalledTimes(1);
    expect(updateMutate).toHaveBeenCalledWith(
      { id: 'f_root', body: { sortOrder: 8 } },
      expect.anything(),
    );
  });

  it('清空后失焦不把空值写成 0，恢复原来的排序值', async () => {
    const user = userEvent.setup();
    const input = await renderAndFocusSortInput();

    await user.clear(input);
    await user.tab();

    expect(updateMutate).not.toHaveBeenCalled();
    expect(input).toHaveValue(1);
  });
});

describe('目录管理 · 读取中与读取失败', () => {
  it('读取中且列表为空时铺三行骨架，不说「这个产品还没有目录」', () => {
    render(
      <FolderManagerModal open productId="prod_1" folders={[]} loading onClose={vi.fn()} />,
    );

    const placeholder = screen.getByLabelText('正在读取目录');
    expect(placeholder).toHaveAttribute('aria-busy', 'true');
    expect(placeholder.children).toHaveLength(3);
    expect(screen.queryByText('这个产品还没有目录')).not.toBeInTheDocument();
  });

  it('骨架、空态与单行列表保持同一最小高度', () => {
    const view = render(
      <FolderManagerModal open productId="prod_1" folders={[]} loading onClose={vi.fn()} />,
    );
    expect(screen.getByLabelText('正在读取目录')).toHaveClass('min-h-[88px]');

    view.rerender(
      <FolderManagerModal open productId="prod_1" folders={[]} onClose={vi.fn()} />,
    );
    expect(screen.getByText('这个产品还没有目录')).toHaveClass('min-h-[88px]');

    view.rerender(
      <FolderManagerModal open productId="prod_1" folders={FOLDERS} onClose={vi.fn()} />,
    );
    expect(screen.getByRole('list')).toHaveClass('min-h-[88px]');
  });

  it('读取失败时只显示接口错误，不说「这个产品还没有目录」', () => {
    render(
      <FolderManagerModal
        open
        productId="prod_1"
        folders={[]}
        error="读取目录失败：网关超时"
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('读取目录失败：网关超时');
    expect(screen.queryByText('这个产品还没有目录')).not.toBeInTheDocument();
  });

  it('刷新中保留已有目录，不清空也不铺骨架', () => {
    render(
      <FolderManagerModal
        open
        productId="prod_1"
        folders={FOLDERS}
        loading
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByRole('spinbutton', { name: '外套 排序' })).toBeInTheDocument();
    expect(screen.queryByLabelText('正在读取目录')).not.toBeInTheDocument();
  });
});